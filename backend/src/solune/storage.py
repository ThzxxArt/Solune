"""Storage abstraction and the built-in local filesystem backend."""

from __future__ import annotations

import fnmatch
import hashlib
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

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


@dataclass(slots=True)
class FoundFile:
    rel_path: str
    abs_path: str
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
            if pattern.search(rel_path):
                return True
    return False


def compile_excludes(excludes: list[str] | None) -> list[re.Pattern[str]]:
    compiled: list[re.Pattern[str]] = []
    for raw in excludes or []:
        item = raw.strip()
        if not item:
            continue
        try:
            # Treat entries without regex metacharacters as glob patterns.
            if not any(ch in item for ch in "[]()^$|\\+?{}"):
                item = fnmatch.translate(item)
            compiled.append(re.compile(item, re.IGNORECASE))
        except re.error:
            compiled.append(re.compile(re.escape(item), re.IGNORECASE))
    return compiled


class LocalStorageBackend:
    """Reads media files from local disk (or any mounted filesystem / SMB / WebDAV mount)."""

    plugin_id = "local"

    def resolve(self, root_path: str, rel_path: str = "") -> Path:
        root = Path(root_path).expanduser()
        if not rel_path:
            return root.resolve()
        return safe_join(root, rel_path)

    def exists(self, root_path: str) -> bool:
        try:
            return Path(root_path).expanduser().is_dir()
        except OSError:
            return False

    def walk(
        self,
        root_path: str,
        extensions: set[str],
        excludes: list[str] | None = None,
        *,
        should_cancel: object = None,
    ) -> Iterator[FoundFile]:
        """Yield media files under ``root_path`` matching ``extensions``."""

        root = Path(root_path).expanduser().resolve()
        if not root.is_dir():
            return
        patterns = compile_excludes(excludes)
        base_depth = len(root.parts)
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            current = Path(dirpath)
            rel_dir = current.relative_to(root)
            rel_dir_str = "" if str(rel_dir) == "." else rel_dir.as_posix()
            # Prune excluded directories in place.
            pruned: list[str] = []
            for dirname in sorted(dirnames):
                rel = f"{rel_dir_str}/{dirname}" if rel_dir_str else dirname
                if not is_excluded(rel, dirname, patterns):
                    pruned.append(dirname)
            dirnames[:] = pruned
            for filename in sorted(filenames):
                if filename.startswith(".") or filename.startswith("._"):
                    continue
                rel = f"{rel_dir_str}/{filename}" if rel_dir_str else filename
                if patterns and any(p.search(rel) for p in patterns):
                    continue
                ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
                if ext not in extensions:
                    continue
                full = current / filename
                try:
                    stat = full.stat()
                except OSError:
                    continue
                if not stat.st_size:
                    continue
                yield FoundFile(rel_path=rel, abs_path=str(full), size=stat.st_size, mtime=stat.st_mtime)
        _ = base_depth

    @staticmethod
    def quick_fingerprint(path: str | Path) -> str:
        """Fast content fingerprint: size + first/last 64 KiB SHA-1."""

        target = Path(path)
        size = target.stat().st_size
        digest = hashlib.sha1()
        digest.update(str(size).encode("ascii"))
        with target.open("rb") as fh:
            digest.update(fh.read(65536))
            if size > 131072:
                fh.seek(-65536, os.SEEK_END)
                digest.update(fh.read(65536))
            elif size > 65536:
                fh.seek(65536)
                digest.update(fh.read(65536))
        return digest.hexdigest()


class StorageManager:
    """Resolves storage backends; v1 ships local storage, plugins may register more later."""

    def __init__(self) -> None:
        self._backends: dict[str, object] = {"local": LocalStorageBackend()}

    def get(self, plugin_id: str = "local") -> LocalStorageBackend:
        backend = self._backends.get(plugin_id or "local") or self._backends["local"]
        return backend  # type: ignore[return-value]
