"""Kernel storage manager: local filesystem backend plus plugin-provided remote backends."""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

from solune_plugin_sdk.storage import (
    DEFAULT_EXCLUDES,
    FoundFile,
    RemoteCacheBackend,
    RemoteFile,
    compile_excludes,
    is_excluded,
    safe_join,
)

__all__ = [
    "DEFAULT_EXCLUDES",
    "FoundFile",
    "LocalStorageBackend",
    "RemoteCacheBackend",
    "RemoteFile",
    "StorageManager",
    "compile_excludes",
    "is_excluded",
    "safe_join",
]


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
        self.last_walk_failures = set()
        if not root.is_dir():
            return
        patterns = compile_excludes(excludes)
        errors: set[str] = self.last_walk_failures

        def _record_error(exc: OSError) -> None:
            errors.add(str(getattr(exc, "filename", "") or exc))

        for dirpath, dirnames, filenames in os.walk(root, followlinks=False, onerror=_record_error):
            if should_cancel is not None and callable(should_cancel) and should_cancel():
                return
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
                if full.is_symlink():
                    # Symlinked media may point at another library file, but never outside this root.
                    try:
                        resolved_target = full.resolve(strict=True)
                    except (OSError, RuntimeError):
                        errors.add(rel)
                        continue
                    if root not in resolved_target.parents:
                        errors.add(rel)
                        continue
                try:
                    stat = full.stat()
                except OSError:
                    # A file we could not stat may still exist; protect the path from
                    # being marked missing instead of silently treating it as deleted.
                    errors.add(rel)
                    continue
                if not stat.st_size:
                    continue
                yield FoundFile(rel_path=rel, abs_path=str(full), size=stat.st_size, mtime=stat.st_mtime)

    @staticmethod
    def quick_fingerprint(path: str | Path) -> str:
        """Fast content fingerprint: size + first/last 64 KiB SHA-1."""

        import hashlib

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
    """Resolves storage backends: built-in local disk plus plugin-provided remote backends."""

    def __init__(self, settings: object | None = None) -> None:
        self.settings = settings
        self.registry: object | None = None
        self._backends: dict[str, object] = {"local": LocalStorageBackend()}
        self._cache: dict[tuple[str, str, str], object] = {}
        self._max_cached = 64

    def bind(self, registry: object) -> None:
        self.registry = registry

    @property
    def cache_root(self) -> Path:
        base = getattr(self.settings, "cache_dir", None) or (Path(tempfile.gettempdir()) / "solune-cache")
        return Path(base) / "storage"

    @staticmethod
    def _config_digest(config: dict | None) -> str:
        payload = json.dumps(config or {}, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _close_backend(backend: object) -> None:
        close = getattr(backend, "close", None)
        if not callable(close):
            return
        try:
            result = close()
            if inspect.isawaitable(result):
                try:
                    asyncio.get_running_loop().create_task(result)
                except RuntimeError:
                    asyncio.run(result)
        except Exception:
            pass

    def _drop_key(self, key: tuple[str, str, str]) -> None:
        backend = self._cache.pop(key, None)
        if backend is not None:
            self._close_backend(backend)

    def invalidate(self, storage_id: str) -> None:
        """Close and forget cached backends for one storage instance (config change / delete)."""

        for key in [k for k in self._cache if k[0] == storage_id]:
            self._drop_key(key)

    def invalidate_plugin(self, plugin_id: str) -> None:
        """Close and forget cached backends created by a plugin (disable / reload / uninstall)."""

        for key in [k for k in self._cache if k[1] == str(plugin_id)]:
            self._drop_key(key)

    def close_all(self) -> None:
        for key in list(self._cache):
            self._drop_key(key)

    def backend_for(
        self, plugin_id: str, config: dict | None = None, *, storage_id: str = "local"
    ) -> object | None:
        if not plugin_id or plugin_id == "local":
            return self._backends["local"]
        if self.registry is None or not hasattr(self.registry, "one"):
            return None
        try:
            record = self.registry.one("storage.backend", name=plugin_id)  # type: ignore[attr-defined]
        except Exception:
            record = None
        if record is None:
            return None
        key = (str(storage_id or "default"), str(plugin_id), self._config_digest(config))
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.pop(key)
            self._cache[key] = cached
            return cached
        for stale in [k for k in self._cache if k[0] == key[0] and k[1] == key[1]]:
            self._drop_key(stale)
        try:
            impl = record.impl
        except Exception:
            return None
        if impl is None or isinstance(impl, dict):
            return None
        cache_root = self.cache_root / (storage_id or "default")
        if hasattr(impl, "for_config"):
            backend = impl.for_config(config or {}, cache_root=cache_root, storage_id=storage_id)
        elif callable(impl):
            backend = impl(config or {}, cache_root=cache_root, storage_id=storage_id)
        else:
            backend = impl
        if backend is None:
            return None
        while len(self._cache) >= self._max_cached:
            oldest = next(iter(self._cache))
            self._drop_key(oldest)
        self._cache[key] = backend
        return backend

    def get(self, plugin_id: str = "local") -> LocalStorageBackend:
        """Backwards-compatible lookup: unknown ids fall back to local disk."""

        if plugin_id in ("", "local"):
            return self._backends["local"]  # type: ignore[return-value]
        backend = self.backend_for(plugin_id, {})
        return backend if backend is not None else self._backends["local"]  # type: ignore[return-value]

    def _unavailable_path(self, rel_path: str) -> Path:
        base = self.cache_root / ".unavailable"
        try:
            return safe_join(base, rel_path)
        except ValueError:
            return base / "__invalid__"

    async def path_for(self, db: object, file: object) -> Path:
        """Resolve the local filesystem path for a MediaFile (direct or via remote cache)."""

        root_path = str(getattr(file, "root_path", ""))
        rel_path = str(getattr(file, "rel_path", ""))
        storage_id = str(getattr(file, "storage_id", "local") or "local")
        if storage_id in ("", "local"):
            try:
                from .models import Storage

                local_storage = await db.get(Storage, "local")  # type: ignore[attr-defined]
                if local_storage is not None and not getattr(local_storage, "enabled", True):
                    return self._unavailable_path(rel_path)
            except Exception:
                pass
            try:
                return safe_join(Path(root_path).expanduser(), rel_path)
            except ValueError:
                return self._unavailable_path(rel_path)
        try:
            from .models import Storage

            storage = await db.get(Storage, storage_id)  # type: ignore[attr-defined]
        except Exception:
            storage = None
        if storage is None:
            return self._unavailable_path(rel_path)
        if not getattr(storage, "enabled", True):
            return self._unavailable_path(rel_path)
        if getattr(storage, "plugin_id", "local") in ("", "local"):
            try:
                return safe_join(Path(root_path).expanduser(), rel_path)
            except ValueError:
                return self._unavailable_path(rel_path)
        try:
            backend = self.backend_for(
                str(storage.plugin_id), dict(getattr(storage, "config", {}) or {}), storage_id=storage_id
            )
            if backend is None or not hasattr(backend, "resolve"):
                return self._unavailable_path(rel_path)
            return await asyncio.to_thread(backend.resolve, root_path, rel_path)  # type: ignore[attr-defined]
        except Exception:
            return self._unavailable_path(rel_path)
