"""Kernel storage manager: local filesystem backend plus plugin-provided remote backends."""

from __future__ import annotations

import asyncio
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
        if not root.is_dir():
            return
        patterns = compile_excludes(excludes)
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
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
                try:
                    stat = full.stat()
                except OSError:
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

    def bind(self, registry: object) -> None:
        self.registry = registry

    @property
    def cache_root(self) -> Path:
        base = getattr(self.settings, "cache_dir", None) or (Path(tempfile.gettempdir()) / "solune-cache")
        return Path(base) / "storage"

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
        impl = record.impl
        cache_root = self.cache_root / (storage_id or "default")
        if hasattr(impl, "for_config"):
            return impl.for_config(config or {}, cache_root=cache_root, storage_id=storage_id)
        if callable(impl):
            return impl(config or {}, cache_root=cache_root, storage_id=storage_id)
        return impl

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
        fallback = Path(root_path).expanduser() / rel_path
        if storage_id == "local":
            return fallback
        try:
            from .models import Storage

            storage = await db.get(Storage, storage_id)  # type: ignore[attr-defined]
        except Exception:
            storage = None
        if storage is None:
            return self._unavailable_path(rel_path)
        if getattr(storage, "plugin_id", "local") in ("", "local"):
            return fallback
        backend = self.backend_for(
            str(storage.plugin_id), dict(getattr(storage, "config", {}) or {}), storage_id=storage_id
        )
        if backend is None or not hasattr(backend, "resolve"):
            return self._unavailable_path(rel_path)
        try:
            return await asyncio.to_thread(backend.resolve, root_path, rel_path)  # type: ignore[attr-defined]
        except Exception:
            return self._unavailable_path(rel_path)
