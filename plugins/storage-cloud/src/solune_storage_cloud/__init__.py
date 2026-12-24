"""Cloud drive storage backend: Aliyun Drive, 115 and Quark (user-owned credentials).

Each provider adapter lists folders recursively and downloads files to the local cache.
Credentials come from the per-storage config in the admin console and never leave the server.
"""

from __future__ import annotations

import datetime as dt
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from solune_plugin_sdk import Plugin, PluginContext
from solune_plugin_sdk.storage import RemoteCacheBackend, RemoteFile


def _segments(root_path: str) -> list[str]:
    raw = str(root_path or "/").strip()
    if raw.startswith("http://") or raw.startswith("https://"):
        raw = urlparse(raw).path
    return [part for part in raw.split("/") if part]


def _parse_time(value: Any) -> float:
    if value is None or value == "":
        return 0.0
    if isinstance(value, (int, float)):
        number = float(value)
        return number / 1000.0 if number > 10_000_000_000 else number
    text = str(value)
    try:
        if text.isdigit():
            number = float(text)
            return number / 1000.0 if number > 10_000_000_000 else number
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.UTC)
        return parsed.timestamp()
    except Exception:
        return 0.0


class CloudAdapter:
    provider = ""

    def __init__(self, config: dict[str, Any], client: Any | None = None) -> None:
        self.config = dict(config or {})
        self.client = client or httpx.Client(
            timeout=httpx.Timeout(float(self.config.get("timeout_seconds") or 30.0)), follow_redirects=True
        )

    def close(self) -> None:
        close = getattr(self.client, "close", None)
        if callable(close):
            close()

    def download_to(self, url: str, local_path: Path, headers: dict[str, str] | None = None) -> None:
        with self.client.stream("GET", url, headers=headers or {}) as response:
            if response.status_code != 200:
                raise RuntimeError(f"云盘下载失败（HTTP {response.status_code}）")
            with Path(local_path).open("wb") as output:
                for chunk in response.iter_bytes(65536):
                    output.write(chunk)

    def list_tree(self, root_path: str) -> list[RemoteFile]:
        raise NotImplementedError

    def remote_exists(self, root_path: str) -> bool:
        try:
            resolver = getattr(self, "_resolve_folder", None)
            if callable(resolver):
                resolver(_segments(root_path))
                return True
            return self.list_tree(root_path) is not None
        except Exception:
            return False

    def download(self, remote_id: str, local_path: Path) -> None:
        raise NotImplementedError


class AliyunAdapter(CloudAdapter):
    """Aliyun Drive (阿里云盘 / 阿里云盘开放平台) adapter using refresh_token."""

    provider = "aliyun"

    def __init__(self, config: dict[str, Any], client: Any | None = None) -> None:
        super().__init__(config, client)
        self.base_url = str(self.config.get("base_url") or "https://api.aliyundrive.com").rstrip("/")
        self.auth_url = str(self.config.get("auth_url") or "https://auth.aliyuncs.com/v2/oauth/token").rstrip(
            "/"
        )
        self.drive_id = str(self.config.get("drive_id") or "")
        self._access_token = str(self.config.get("access_token") or "")
        self._refresh_token = str(self.config.get("refresh_token") or "")
        self._token_time = time.monotonic() if self._access_token else 0.0

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": "application/json",
            "x-canary": "client=web,app=adrive,version=v4.7.0",
        }

    def _ensure_token(self, *, force: bool = False) -> None:
        if not force and self._access_token and time.monotonic() - self._token_time < 1800:
            return
        refresh = self._refresh_token.strip()
        if not refresh:
            raise RuntimeError("阿里云盘存储缺少 refresh_token")
        response = self.client.post(
            self.auth_url,
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh,
                "client_id": str(self.config.get("client_id") or "solune"),
            },
        )
        if response.status_code >= 400:
            raise RuntimeError(f"阿里云盘刷新令牌失败（HTTP {response.status_code}）")
        data = response.json()
        token = data.get("access_token")
        if not token:
            raise RuntimeError("阿里云盘未返回 access_token")
        self._access_token = str(token)
        rotated = data.get("refresh_token")
        if rotated:
            self._refresh_token = str(rotated)
        self._token_time = time.monotonic()

    def _post_api(self, url: str, body: dict[str, Any]) -> Any:
        self._ensure_token()
        response = self.client.post(url, json=body, headers=self._headers())
        if response.status_code in (401, 403) and self._refresh_token.strip():
            self._ensure_token(force=True)
            response = self.client.post(url, json=body, headers=self._headers())
        return response

    def _children(self, parent_id: str) -> list[dict[str, Any]]:
        if not self.drive_id:
            self._ensure_token()
            raise RuntimeError("阿里云盘存储缺少 drive_id")
        items: list[dict[str, Any]] = []
        marker = ""
        for _ in range(50):
            body: dict[str, Any] = {
                "drive_id": self.drive_id,
                "parent_file_id": parent_id,
                "limit": 100,
                "order_by": "name",
                "order_direction": "ASC",
            }
            if marker:
                body["marker"] = marker
            response = self._post_api(f"{self.base_url}/adrive/v3/file/list", body)
            if response.status_code >= 400:
                raise RuntimeError(f"阿里云盘列目录失败（HTTP {response.status_code}）")
            data = response.json()
            batch = data.get("items") or []
            items.extend(item for item in batch if isinstance(item, dict))
            marker = str(data.get("next_marker") or "")
            if not marker or not batch:
                break
        return items

    def _resolve_folder(self, segments: list[str]) -> str:
        folder = "root"
        for segment in segments:
            match = next(
                (
                    item
                    for item in self._children(folder)
                    if item.get("type") == "folder" and str(item.get("name")) == segment
                ),
                None,
            )
            if match is None:
                raise FileNotFoundError(f"阿里云盘目录不存在：{segment}")
            folder = str(match.get("file_id"))
        return folder

    def list_tree(self, root_path: str) -> list[RemoteFile]:
        start = self._resolve_folder(_segments(root_path))
        out: list[RemoteFile] = []
        stack: list[tuple[str, str]] = [(start, "")]
        visited: set[str] = set()
        while stack:
            folder_id, prefix = stack.pop(0)
            if folder_id in visited or len(visited) > 200:
                continue
            visited.add(folder_id)
            for item in self._children(folder_id):
                name = str(item.get("name") or "")
                if not name:
                    continue
                rel = f"{prefix}/{name}" if prefix else name
                if item.get("type") == "folder":
                    stack.append((str(item.get("file_id")), rel))
                    continue
                out.append(
                    RemoteFile(
                        rel_path=rel,
                        remote_id=f"{item.get('file_id')}|{name}",
                        size=int(item.get("size") or 0),
                        mtime=_parse_time(item.get("updated_at")),
                    )
                )
        return out

    def download(self, remote_id: str, local_path: Path) -> None:
        file_id, _, filename = remote_id.partition("|")
        response = self._post_api(
            f"{self.base_url}/v2/file/get_download_url",
            {"drive_id": self.drive_id, "file_id": file_id, "expire_sec": 900},
        )
        if response.status_code >= 400:
            raise RuntimeError(f"阿里云盘获取下载地址失败（HTTP {response.status_code}）")
        data = response.json()
        url = data.get("url") or data.get("download_url")
        if not url:
            raise RuntimeError("阿里云盘未返回下载地址")
        _ = filename
        self.download_to(str(url), local_path)


class Cloud115Adapter(CloudAdapter):
    """115 网盘 adapter using a user-provided cookie."""

    provider = "115"

    def __init__(self, config: dict[str, Any], client: Any | None = None) -> None:
        super().__init__(config, client)
        self.base_url = str(self.config.get("base_url") or "https://webapi.115.com").rstrip("/")
        self.cookie = str(self.config.get("cookie") or "").strip()
        if not self.cookie:
            raise RuntimeError("115 存储缺少 cookie")

    def _headers(self) -> dict[str, str]:
        return {"Cookie": self.cookie, "User-Agent": "Solune/0.1.2"}

    def _list_folder(self, cid: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        offset = 0
        page_size = 1000
        for _page in range(50):
            response = self.client.get(
                f"{self.base_url}/files",
                params={
                    "aid": 1,
                    "cid": cid,
                    "show_dir": 1,
                    "limit": page_size,
                    "offset": offset,
                    "o": "user_ptime",
                    "asc": 0,
                },
                headers=self._headers(),
            )
            if response.status_code >= 400:
                raise RuntimeError(f"115 列目录失败（HTTP {response.status_code}）")
            data = response.json()
            if isinstance(data, dict) and data.get("state") is False:
                raise RuntimeError(
                    f"115 接口返回错误：{data.get('error') or data.get('message') or 'unknown'}"
                )
            page = data.get("data") if isinstance(data, dict) else data
            batch = [item for item in (page or []) if isinstance(item, dict)]
            rows.extend(batch)
            if len(batch) < page_size:
                break
            offset += len(batch)
        return rows

    @staticmethod
    def _is_folder(item: dict[str, Any]) -> bool:
        if item.get("is_dir") is not None:
            return bool(item.get("is_dir"))
        return not item.get("fid")

    def _resolve_folder(self, segments: list[str]) -> str:
        folder = "0"
        for segment in segments:
            match = next(
                (
                    item
                    for item in self._list_folder(folder)
                    if self._is_folder(item) and str(item.get("n") or item.get("name")) == segment
                ),
                None,
            )
            if match is None:
                raise FileNotFoundError(f"115 目录不存在：{segment}")
            folder = str(match.get("cid") or match.get("fid"))
        return folder

    def list_tree(self, root_path: str) -> list[RemoteFile]:
        start = self._resolve_folder(_segments(root_path))
        out: list[RemoteFile] = []
        stack: list[tuple[str, str]] = [(start, "")]
        visited: set[str] = set()
        while stack:
            folder_id, prefix = stack.pop(0)
            if folder_id in visited or len(visited) > 200:
                continue
            visited.add(folder_id)
            for item in self._list_folder(folder_id):
                name = str(item.get("n") or item.get("name") or "")
                if not name:
                    continue
                rel = f"{prefix}/{name}" if prefix else name
                if self._is_folder(item):
                    stack.append((str(item.get("cid") or item.get("fid")), rel))
                    continue
                pick = str(item.get("pick_code") or item.get("pickcode") or item.get("fid") or "")
                out.append(
                    RemoteFile(
                        rel_path=rel,
                        remote_id=pick,
                        size=int(item.get("s") or item.get("size") or 0),
                        mtime=_parse_time(item.get("te") or item.get("t")),
                    )
                )
        return out

    def download(self, remote_id: str, local_path: Path) -> None:
        self.download_to(
            f"{self.base_url}/files/download",
            local_path,
            headers={**self._headers(), "X-Pick-Code": remote_id},
        )


class QuarkAdapter(CloudAdapter):
    """夸克网盘 adapter using a user-provided cookie."""

    provider = "quark"

    def __init__(self, config: dict[str, Any], client: Any | None = None) -> None:
        super().__init__(config, client)
        self.base_url = str(self.config.get("base_url") or "https://drive-pc.quark.cn").rstrip("/")
        self.cookie = str(self.config.get("cookie") or "").strip()
        if not self.cookie:
            raise RuntimeError("夸克网盘存储缺少 cookie")

    def _headers(self) -> dict[str, str]:
        return {"Cookie": self.cookie, "User-Agent": "Solune/0.1.2"}

    def _list_folder(self, fid: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        page_size = 100
        for page in range(1, 51):
            response = self.client.get(
                f"{self.base_url}/1/clouddrive/file/sort",
                params={
                    "pr": "ucpro",
                    "fr": "pc",
                    "pdir_fid": fid or "0",
                    "_page": page,
                    "_size": page_size,
                    "_fetch_total": 1,
                    "_fetch_sub_dirs": 0,
                    "_sort": "file_type:asc,updated_at:desc",
                },
                headers=self._headers(),
            )
            if response.status_code >= 400:
                raise RuntimeError(f"夸克网盘列目录失败（HTTP {response.status_code}）")
            data = response.json()
            if isinstance(data, dict) and data.get("code") not in (None, 0):
                raise RuntimeError(f"夸克网盘接口返回错误：{data.get('message') or data.get('code')}")
            payload = data.get("data") if isinstance(data, dict) else {}
            raw_rows = payload.get("list") if isinstance(payload, dict) else []
            batch = [item for item in (raw_rows or []) if isinstance(item, dict)]
            rows.extend(batch)
            if len(batch) < page_size:
                break
        return rows

    @staticmethod
    def _is_folder(item: dict[str, Any]) -> bool:
        return bool(item.get("dir")) or item.get("file_type") == 0

    def _resolve_folder(self, segments: list[str]) -> str:
        folder = "0"
        for segment in segments:
            match = next(
                (
                    item
                    for item in self._list_folder(folder)
                    if self._is_folder(item) and str(item.get("file_name") or item.get("name")) == segment
                ),
                None,
            )
            if match is None:
                raise FileNotFoundError(f"夸克网盘目录不存在：{segment}")
            folder = str(match.get("fid"))
        return folder

    def list_tree(self, root_path: str) -> list[RemoteFile]:
        start = self._resolve_folder(_segments(root_path))
        out: list[RemoteFile] = []
        stack: list[tuple[str, str]] = [(start, "")]
        visited: set[str] = set()
        while stack:
            folder_id, prefix = stack.pop(0)
            if folder_id in visited or len(visited) > 200:
                continue
            visited.add(folder_id)
            for item in self._list_folder(folder_id):
                name = str(item.get("file_name") or item.get("name") or "")
                if not name:
                    continue
                rel = f"{prefix}/{name}" if prefix else name
                if self._is_folder(item):
                    stack.append((str(item.get("fid")), rel))
                    continue
                out.append(
                    RemoteFile(
                        rel_path=rel,
                        remote_id=str(item.get("fid")),
                        size=int(item.get("size") or 0),
                        mtime=_parse_time(item.get("updated_at") or item.get("last_update_at")),
                    )
                )
        return out

    def download(self, remote_id: str, local_path: Path) -> None:
        response = self.client.post(
            f"{self.base_url}/1/clouddrive/file/download",
            params={"pr": "ucpro", "fr": "pc"},
            json={"fids": [remote_id]},
            headers=self._headers(),
        )
        if response.status_code >= 400:
            raise RuntimeError(f"夸克网盘获取下载地址失败（HTTP {response.status_code}）")
        data = response.json()
        rows = data.get("data") if isinstance(data, dict) else None
        url = ""
        if isinstance(rows, list) and rows and isinstance(rows[0], dict):
            url = str(rows[0].get("download_url") or "")
        elif isinstance(data, dict):
            url = str(data.get("download_url") or "")
        if not url:
            raise RuntimeError("夸克网盘未返回下载地址")
        self.download_to(url, local_path)


ADAPTERS: dict[str, type[CloudAdapter]] = {
    "aliyun": AliyunAdapter,
    "115": Cloud115Adapter,
    "quark": QuarkAdapter,
}


class CloudBackend(RemoteCacheBackend):
    plugin_id = "storage.cloud"

    def __init__(
        self,
        config: dict | None,
        *,
        cache_root: Path,
        storage_id: str = "remote",
        adapter: CloudAdapter | None = None,
    ) -> None:
        super().__init__(config, cache_root=cache_root, storage_id=storage_id)
        provider = str(self.config.get("provider") or "").strip().lower()
        if adapter is None:
            if provider not in ADAPTERS:
                raise ValueError("云盘存储 provider 必须是 aliyun / 115 / quark")
            adapter = ADAPTERS[provider](self.config)
        self.adapter = adapter
        self.provider = provider or getattr(adapter, "provider", "")

    def remote_exists(self, root_path: str) -> bool:
        return self.adapter.remote_exists(root_path)

    def list_remote(self, root_path: str) -> list[RemoteFile]:
        return self.adapter.list_tree(root_path)

    def download_remote(self, remote_id: str, root_path: str, rel_path: str, local_path: Path) -> None:
        self.adapter.download(remote_id, local_path)

    def close(self) -> None:
        self.adapter.close()


class StorageCloudPlugin(Plugin):
    manifest_path = Path(__file__).parent / "solune-plugin.toml"

    async def setup(self, ctx: PluginContext) -> None:
        ctx.register(
            "storage.backend",
            "storage.cloud",
            CloudBackend,
            priority=50,
            label="云盘存储（阿里云盘 / 115 / 夸克）",
            description="使用用户自有凭据读取云盘并缓存到本地",
            configFields=["provider", "refresh_token", "drive_id", "cookie", "base_url"],
        )


plugin = StorageCloudPlugin()
