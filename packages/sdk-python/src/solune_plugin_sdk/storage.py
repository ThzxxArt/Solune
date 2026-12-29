"""Storage backend contract shared by the kernel and storage plugins (SDK).

Storage plugins subclass :class:`RemoteCacheBackend` and register it for the
``storage.backend`` extension point. Kernel methods only rely on ``walk``/``exists``/``resolve``.
"""

from __future__ import annotations

import contextlib
import fnmatch
import hashlib
import inspect
import json
import logging
import os
import re
import secrets
import threading
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

logger = logging.getLogger("solune.storage")

MAX_REMOTE_DOWNLOAD_BYTES = 64 * 1024 * 1024 * 1024


def remote_download_limit(expected_size: int = 0) -> int:
    """Return the byte ceiling for one remote download (declared size or global cap)."""

    cap = int(MAX_REMOTE_DOWNLOAD_BYTES)
    try:
        expected = int(expected_size or 0)
    except (TypeError, ValueError, OverflowError):
        expected = 0
    if expected < 0:
        expected = 0
    if cap <= 0:
        cap = 64 * 1024 * 1024 * 1024
    if expected > cap:
        raise RuntimeError(f"远程文件大小 {expected} 超过单文件下载上限 {cap} 字节")
    return expected if expected > 0 else cap


def write_limited_chunks(
    chunks: Iterable[bytes],
    local_path: Path,
    *,
    max_bytes: int,
    declared_size: int = 0,
) -> int:
    """Write streamed chunks to ``local_path`` while refusing to exceed ``max_bytes``."""

    if declared_size and declared_size > max_bytes:
        raise RuntimeError(f"远程文件声明大小 {declared_size} 超过下载上限 {max_bytes} 字节")
    total = 0
    with Path(local_path).open("wb") as output:
        for chunk in chunks:
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                raise RuntimeError(f"远程文件下载超过大小上限（{max_bytes} 字节）")
            output.write(chunk)
    return total


DEFAULT_EXCLUDES = (
    "@eaDir",
    "#recycle",
    ".Trash",
    ".Trashes",
    "$RECYCLE.BIN",
    "System Volume Information",
    "node_modules",
    ".git",
    "lost+found",
    ".thumbnails",
)
SIDECAR_EXTS = {"srt", "ass", "ssa", "vtt", "nfo", "jpg", "jpeg", "png", "webp"}


@dataclass(slots=True)
class FoundFile:
    rel_path: str
    abs_path: str
    size: int
    mtime: float


@dataclass(slots=True)
class RemoteFile:
    """One remote file discovered by a storage plugin (``rel_path`` relative to the scanned root)."""

    rel_path: str
    remote_id: str
    size: int
    mtime: float


def safe_join(root: Path, rel: str) -> Path:
    """Resolve ``rel`` under ``root`` and refuse path traversal."""

    root_resolved = root.resolve()
    target = (root_resolved / rel).resolve()
    if target != root_resolved and root_resolved not in target.parents:
        raise ValueError(f"path escapes root: {rel!r}")
    return target


def is_excluded(rel_path: str, name: str, patterns: list[re.Pattern[str]] | None = None) -> bool:
    if name in DEFAULT_EXCLUDES or name.startswith(".") or name.startswith("._"):
        return True
    if patterns:
        for pattern in patterns:
            if pattern.search(rel_path) or pattern.search(name):
                return True
    return False


def _segment_glob_regex(item: str) -> re.Pattern[str]:
    """Compile a no-slash glob/literal so it excludes matching path segments at any depth."""

    translated = fnmatch.translate(item)
    inner = translated
    if inner.startswith("(?s:") and inner.endswith(r")\Z"):
        inner = inner[4:-3]
    try:
        return re.compile(rf"(?:^|.*/)(?:{inner})(?:/.*)?\Z", re.IGNORECASE)
    except re.error:
        return re.compile(re.escape(item), re.IGNORECASE)


def compile_excludes(excludes: list[str] | None) -> list[re.Pattern[str]]:
    compiled: list[re.Pattern[str]] = []
    for raw in excludes or []:
        item = raw.strip()
        if not item:
            continue
        try:
            # Treat entries without regex metacharacters as glob patterns.
            if not any(ch in item for ch in "[]()^$|\\+?{}"):
                if "/" in item:
                    translated = fnmatch.translate(item)
                    inner = (
                        translated[4:-3]
                        if translated.startswith("(?s:") and translated.endswith(r")\Z")
                        else translated
                    )
                    # A path rule also excludes everything below that directory in flat remote walks.
                    compiled.append(re.compile(rf"{inner}(?:/.*)?\Z", re.IGNORECASE))
                else:
                    compiled.append(_segment_glob_regex(item))
            else:
                compiled.append(re.compile(item, re.IGNORECASE))
        except re.error:
            compiled.append(re.compile(re.escape(item), re.IGNORECASE))
    return compiled


class RemoteCacheBackend:
    """Base class for remote storage plugins: read-only remote tree mirrored into a local cache.

    Subclasses implement :meth:`list_remote`, :meth:`remote_exists` and :meth:`download_remote`.
    ``walk`` downloads media files (plus sidecar subtitles/NFO/artwork) on demand and yields
    local cached paths so probing, thumbnails, transcoding and streaming work unchanged.
    """

    plugin_id = "remote"

    def __init__(self, config: dict | None, *, cache_root: Path, storage_id: str = "remote") -> None:
        self.config = dict(config or {})
        self.cache_root = Path(cache_root)
        self.storage_id = storage_id
        self.cache_root.mkdir(parents=True, exist_ok=True)
        self._manifest_path = self.cache_root / "manifest.json"
        self._manifest_lock = threading.RLock()
        self._manifest: dict[str, dict] = self._load_manifest()
        # Per-cache-path locks keep concurrent ``resolve`` / ``walk`` calls from downloading and
        # replacing the same cached file twice. Entries are reference-counted so large remote
        # libraries do not retain one lock object per file for the backend's whole lifetime.
        self._download_locks_guard = threading.Lock()
        self._download_locks: dict[str, list[Any]] = {}
        # Relative paths whose download failed during the most recent ``walk``; the scanner uses
        # this to avoid marking existing files missing after a transient storage failure.
        self.last_walk_failures: set[str] = set()

    @classmethod
    def for_config(
        cls, config: dict, *, cache_root: Path, storage_id: str = "remote", **_kwargs
    ) -> RemoteCacheBackend:
        return cls(config, cache_root=cache_root, storage_id=storage_id)

    # -- manifest -------------------------------------------------------------

    def _load_manifest(self) -> dict[str, dict]:
        try:
            data = json.loads(self._manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        return {str(key): value for key, value in data.items() if isinstance(value, dict)}

    def _save_manifest(self) -> None:
        try:
            with self._manifest_lock:
                snapshot = json.dumps(self._manifest)
                tmp = self._manifest_path.with_name(
                    f"manifest.{os.getpid()}.{threading.get_ident()}.{secrets.token_hex(3)}.tmp"
                )
                tmp.write_text(snapshot, encoding="utf-8")
                tmp.replace(self._manifest_path)
        except OSError:
            logger.warning("failed to persist storage cache manifest: %s", self._manifest_path)

    def _manifest_get(self, key: str) -> dict | None:
        with self._manifest_lock:
            entry = self._manifest.get(key)
            return dict(entry) if isinstance(entry, dict) else None

    @contextlib.contextmanager
    def _path_lock(self, local: Path) -> Iterator[None]:
        key = str(local)
        with self._download_locks_guard:
            entry = self._download_locks.get(key)
            if entry is None:
                entry = [threading.Lock(), 0]
                self._download_locks[key] = entry
            entry[1] += 1
            lock = entry[0]
        try:
            with lock:
                yield
        finally:
            with self._download_locks_guard:
                entry = self._download_locks.get(key)
                if entry is not None:
                    entry[1] -= 1
                    if entry[1] <= 0:
                        self._download_locks.pop(key, None)

    @staticmethod
    def _part_path(local: Path) -> Path:
        return local.with_name(
            f"{local.name}.{os.getpid()}.{threading.get_ident()}.{secrets.token_hex(3)}.part"
        )

    @staticmethod
    def _root_hash(root_path: str) -> str:
        return hashlib.sha1(root_path.encode("utf-8")).hexdigest()[:10]

    def _cache_path(self, root_path: str, rel_path: str) -> Path:
        base = (self.cache_root / self._root_hash(root_path)).resolve()
        target = (base / rel_path).resolve()
        if target != base and base not in target.parents:
            raise ValueError(f"remote path escapes cache root: {rel_path!r}")
        return target

    # -- subclass hooks ---------------------------------------------------------

    def list_remote(self, root_path: str) -> list[RemoteFile]:
        raise NotImplementedError

    def remote_exists(self, root_path: str) -> bool:
        raise NotImplementedError

    def download_remote(self, remote_id: str, root_path: str, rel_path: str, local_path: Path) -> None:
        raise NotImplementedError

    # -- backend interface ------------------------------------------------------

    def exists(self, root_path: str) -> bool:
        try:
            return self.remote_exists(root_path)
        except Exception as exc:
            logger.warning("storage exists check failed (%s): %s", self.storage_id, exc)
            return False

    @staticmethod
    def _verified_download(local: Path, expected_size: int) -> None:
        """Reject truncated / empty / oversized downloads and error pages before poisoning the cache."""

        actual = local.stat().st_size
        limit = remote_download_limit(expected_size)
        if actual <= 0 or actual > limit or (expected_size > 0 and actual != expected_size):
            raise RuntimeError(
                f"download size mismatch for {local.name}: expected {expected_size}, got {actual}"
            )

    @staticmethod
    def _expected_size(value: object) -> int:
        try:
            return max(0, int(value or 0))
        except (TypeError, ValueError, OverflowError):
            return 0

    def _call_download_remote(
        self,
        remote_id: str,
        root_path: str,
        rel_path: str,
        local_path: Path,
        expected_size: int,
    ) -> None:
        """Invoke a plugin download, passing the size ceiling when the plugin supports it."""

        limit = remote_download_limit(expected_size)
        method = self.download_remote
        try:
            params = inspect.signature(method).parameters
            accepts_limit = "max_bytes" in params or any(
                parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in params.values()
            )
        except (TypeError, ValueError):
            accepts_limit = False
        if accepts_limit:
            method(remote_id, root_path, rel_path, local_path, max_bytes=limit)  # type: ignore[call-arg]
        else:
            method(remote_id, root_path, rel_path, local_path)

    def resolve(self, root_path: str, rel_path: str = "") -> Path:
        if not rel_path:
            return self.cache_root / self._root_hash(root_path)
        local = self._cache_path(root_path, rel_path)
        if local.is_file():
            return local
        entry_key = f"{self._root_hash(root_path)}:{rel_path}"
        entry = self._manifest_get(entry_key)
        if not (entry and entry.get("remote_id")):
            return local
        with self._path_lock(local):
            if local.is_file():
                return local
            entry = self._manifest_get(entry_key)
            if not (entry and entry.get("remote_id")):
                return local
            tmp = self._part_path(local)
            try:
                local.parent.mkdir(parents=True, exist_ok=True)
                expected = self._expected_size(entry.get("size"))
                self._call_download_remote(str(entry["remote_id"]), root_path, rel_path, tmp, expected)
                self._verified_download(tmp, expected)
                tmp.replace(local)
                with self._manifest_lock:
                    self._manifest[entry_key] = {
                        "size": entry.get("size", local.stat().st_size),
                        "mtime": entry.get("mtime", local.stat().st_mtime),
                        "remote_id": entry.get("remote_id"),
                    }
                self._save_manifest()
            except Exception as exc:
                tmp.unlink(missing_ok=True)
                logger.warning("storage resolve download failed (%s): %s", self.storage_id, exc)
                raise RuntimeError(f"无法下载远程文件：{rel_path}") from exc
        return local

    def walk(
        self,
        root_path: str,
        extensions: set[str],
        excludes: list[str] | None = None,
        *,
        should_cancel: object = None,
    ) -> Iterator[FoundFile]:
        patterns = compile_excludes(excludes)
        allowed = set(extensions) | SIDECAR_EXTS
        root_hash = self._root_hash(root_path)
        dirty = False
        seen_rel: set[str] = set()
        self.last_walk_failures = set()
        try:
            for remote in self.list_remote(root_path):
                if should_cancel is not None and callable(should_cancel) and should_cancel():
                    return
                rel = remote.rel_path.strip("/")
                if not rel or rel in seen_rel:
                    continue
                seen_rel.add(rel)
                parts = PurePosixPath(rel).parts
                if any(part.startswith(".") or part in DEFAULT_EXCLUDES for part in parts):
                    continue
                if patterns and any(
                    pattern.search(rel) or any(pattern.search(part) for part in parts) for pattern in patterns
                ):
                    continue
                ext = rel.rsplit(".", 1)[-1].lower() if "." in rel else ""
                if ext not in allowed:
                    continue
                try:
                    local = self._cache_path(root_path, rel)
                except ValueError as exc:
                    if ext in extensions:
                        self.last_walk_failures.add(rel)
                    logger.warning("remote entry has unsafe path (%s): %s", self.storage_id, exc)
                    continue
                entry_key = f"{root_hash}:{rel}"
                cached = self._manifest_get(entry_key)
                try:
                    cached_stat = local.stat() if local.is_file() else None
                except OSError:
                    cached_stat = None
                if (
                    cached_stat is None
                    or cached_stat.st_size <= 0
                    or not cached
                    or cached.get("size") != remote.size
                    or abs(float(cached.get("mtime") or 0) - remote.mtime) >= 0.005
                ):
                    with self._path_lock(local):
                        # Another thread may have finished the same download while we waited.
                        cached = self._manifest_get(entry_key)
                        try:
                            cached_stat = local.stat() if local.is_file() else None
                        except OSError:
                            cached_stat = None
                        needs_download = (
                            cached_stat is None
                            or cached_stat.st_size <= 0
                            or not cached
                            or cached.get("size") != remote.size
                            or abs(float(cached.get("mtime") or 0) - remote.mtime) >= 0.005
                        )
                        if needs_download:
                            tmp: Path | None = None
                            try:
                                local.parent.mkdir(parents=True, exist_ok=True)
                                tmp = self._part_path(local)
                                expected = self._expected_size(remote.size)
                                self._call_download_remote(remote.remote_id, root_path, rel, tmp, expected)
                                self._verified_download(tmp, expected)
                                tmp.replace(local)
                            except Exception as exc:
                                if tmp is not None:
                                    tmp.unlink(missing_ok=True)
                                if ext in extensions:
                                    self.last_walk_failures.add(rel)
                                logger.warning(
                                    "remote file download failed (%s) %s: %s",
                                    self.storage_id,
                                    remote.rel_path,
                                    exc,
                                )
                                continue
                            with self._manifest_lock:
                                self._manifest[entry_key] = {
                                    "size": remote.size,
                                    "mtime": remote.mtime,
                                    "remote_id": remote.remote_id,
                                }
                                dirty = True
                if ext in extensions:
                    yield FoundFile(
                        rel_path=rel,
                        abs_path=str(local),
                        size=remote.size,
                        mtime=remote.mtime,
                    )
        finally:
            if dirty:
                self._save_manifest()
