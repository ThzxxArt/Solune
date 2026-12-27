"""SMB / CIFS remote storage backend built on smbprotocol (smbclient)."""

from __future__ import annotations

import contextlib
import importlib
from pathlib import Path
from typing import Any

from solune_plugin_sdk import Plugin, PluginContext
from solune_plugin_sdk.storage import (
    RemoteCacheBackend,
    RemoteFile,
    remote_download_limit,
    write_limited_chunks,
)


def unc_join(base: str, *parts: str) -> str:
    """Join UNC path components while normalising separators and rejecting traversal."""

    segments = [part for part in base.replace("/", "\\").split("\\") if part]
    for raw in parts:
        for part in str(raw).replace("/", "\\").split("\\"):
            if not part or part == ".":
                continue
            if part == "..":
                raise ValueError("SMB 路径不允许包含 ..")
            segments.append(part)
    return "\\\\" + "\\".join(segments)


class SmbBackend(RemoteCacheBackend):
    plugin_id = "storage.smb"

    def __init__(
        self,
        config: dict | None,
        *,
        cache_root: Path,
        storage_id: str = "remote",
        fs: Any | None = None,
    ) -> None:
        super().__init__(config, cache_root=cache_root, storage_id=storage_id)
        server = str(self.config.get("server") or "").strip().strip("\\/")
        share = str(self.config.get("share") or "").strip().strip("\\/")
        if not server or not share:
            raise ValueError("SMB 存储需要 server 与 share 配置")
        if any(ch in server for ch in "\\/:") or any(ch in share for ch in "\\/"):
            raise ValueError("SMB 存储的 server / share 配置不合法")
        try:
            port = int(self.config.get("port") or 445)
        except (TypeError, ValueError):
            raise ValueError("SMB 存储的端口必须是整数") from None
        if not 1 <= port <= 65535:
            raise ValueError("SMB 存储的端口必须在 1–65535 之间")
        self.server = server
        self.share = share
        self.port = port
        self.share_root = f"\\\\{server}\\{share}"
        if fs is None:
            try:
                fs = importlib.import_module("smbclient")
            except Exception as exc:  # pragma: no cover - optional dependency missing
                raise RuntimeError("未安装 smbprotocol，无法使用 SMB 存储") from exc
            username = str(self.config.get("username") or "")
            password = str(self.config.get("password") or "")
            fs.register_session(server, username=username, password=password, port=port)
        self.fs = fs

    def _unc(self, root_path: str, rel: str = "") -> str:
        root = str(root_path or "/").replace("\\", "/").strip("/")
        return unc_join(self.share_root, root, rel) if rel else unc_join(self.share_root, root)

    def remote_exists(self, root_path: str) -> bool:
        entries = None
        try:
            entries = self.fs.scandir(self._unc(root_path), port=self.port)
            next(iter(entries), None)
            return True
        except Exception:
            return False
        finally:
            close = getattr(entries, "close", None)
            if callable(close):
                with contextlib.suppress(Exception):
                    close()

    def list_remote(self, root_path: str) -> list[RemoteFile]:
        collected: list[RemoteFile] = []
        stack: list[tuple[str, str]] = [(self._unc(root_path), "")]
        visited: set[str] = set()
        while stack:
            directory, prefix = stack.pop(0)
            if directory in visited:
                continue
            if len(visited) >= 2000:
                raise RuntimeError("SMB 目录数量超过 2000 上限，已中止遍历以免误标缺失")
            visited.add(directory)
            entries = self.fs.scandir(directory, port=self.port)
            try:
                for entry in entries:
                    name = str(entry.name)
                    if name in (".", ".."):
                        continue
                    rel = f"{prefix}/{name}" if prefix else name
                    try:
                        is_dir = bool(entry.is_dir())
                    except Exception:
                        is_dir = False
                    if is_dir:
                        stack.append((unc_join(directory, name), rel))
                        continue
                    try:
                        stat = entry.stat()
                        size = int(getattr(stat, "st_size", 0) or 0)
                        mtime = float(getattr(stat, "st_mtime", 0) or 0)
                    except Exception:
                        size, mtime = 0, 0.0
                    collected.append(
                        RemoteFile(rel_path=rel, remote_id=unc_join(directory, name), size=size, mtime=mtime)
                    )
            finally:
                close = getattr(entries, "close", None)
                if callable(close):
                    with contextlib.suppress(Exception):
                        close()
        return collected

    def download_remote(
        self,
        remote_id: str,
        root_path: str,
        rel_path: str,
        local_path: Path,
        *,
        max_bytes: int | None = None,
    ) -> None:
        normalized = str(remote_id or "").replace("/", "\\")
        if not normalized.startswith("\\\\"):
            raise RuntimeError("SMB 下载地址不合法")
        if any(part == ".." for part in normalized.split("\\")):
            raise RuntimeError("SMB 下载地址不允许包含 ..")
        base = self._unc(root_path).replace("/", "\\").rstrip("\\")
        if not normalized.casefold().startswith(base.casefold() + "\\"):
            raise RuntimeError("SMB 下载地址不在配置的共享路径内")
        try:
            limit = int(max_bytes or 0)
        except (TypeError, ValueError, OverflowError):
            limit = 0
        if limit <= 0:
            limit = remote_download_limit(0)
        with self.fs.open_file(normalized, mode="rb", port=self.port) as source:

            def chunks():
                while True:
                    chunk = source.read(65536)
                    if not chunk:
                        break
                    yield chunk

            write_limited_chunks(chunks(), Path(local_path), max_bytes=limit)


class StorageSmbPlugin(Plugin):
    manifest_path = Path(__file__).parent / "solune-plugin.toml"

    async def setup(self, ctx: PluginContext) -> None:
        ctx.register(
            "storage.backend",
            "storage.smb",
            SmbBackend,
            priority=50,
            label="SMB / CIFS 存储",
            description="通过 smbprotocol 读取 SMB 共享并缓存到本地",
            configFields=["server", "share", "username", "password", "port"],
        )


plugin = StorageSmbPlugin()
