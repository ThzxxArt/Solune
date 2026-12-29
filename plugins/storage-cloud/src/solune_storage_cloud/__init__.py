"""Cloud drive storage backend: Aliyun Drive, 115 and Quark (user-owned credentials).

Each provider adapter lists folders recursively and downloads files to the local cache.
Credentials come from the per-storage config in the admin console and never leave the server.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import inspect
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from solune_plugin_sdk import Plugin, PluginContext
from solune_plugin_sdk.storage import (
    RemoteCacheBackend,
    RemoteFile,
    remote_download_limit,
    write_limited_chunks,
)

USER_AGENT = "Solune/0.1.25"
MAX_JSON_RESPONSE_BYTES = 4 * 1024 * 1024


def _checked_json(response: Any, label: str) -> Any:
    body = getattr(response, "content", None)
    if isinstance(body, (bytes, bytearray)) and len(body) > MAX_JSON_RESPONSE_BYTES:
        raise RuntimeError(f"{label}响应超过 4 MiB 大小限制")
    return response.json()


def _header_int(response: Any, name: str) -> int:
    headers = getattr(response, "headers", None) or {}
    try:
        items = headers.items()
    except AttributeError:
        return 0
    for key, value in items:
        if str(key).lower() == name:
            try:
                return max(0, int(value))
            except (TypeError, ValueError, OverflowError):
                return 0
    return 0


def _read_limited_json_stream(response: Any, limit: int) -> bytes:
    chunks: list[bytes] = []
    size = 0
    for chunk in response.iter_bytes(65536):
        size += len(chunk)
        if size > limit:
            raise RuntimeError("115 下载接口响应超过大小限制")
        chunks.append(chunk)
    return b"".join(chunks)


def _download_limit(max_bytes: int | None) -> int:
    if max_bytes is not None:
        try:
            value = int(max_bytes)
        except (TypeError, ValueError, OverflowError):
            value = 0
        if value > 0:
            return value
    return remote_download_limit(0)


def _timeout_seconds(config: dict[str, Any]) -> float:
    try:
        value = float(config.get("timeout_seconds") or 30.0)
    except (TypeError, ValueError):
        value = 30.0
    return max(1.0, min(300.0, value))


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
            timeout=httpx.Timeout(_timeout_seconds(self.config)), follow_redirects=True
        )

    def close(self) -> None:
        close = getattr(self.client, "close", None)
        if callable(close):
            close()

    def download_to(
        self,
        url: str,
        local_path: Path,
        headers: dict[str, str] | None = None,
        *,
        max_bytes: int | None = None,
    ) -> None:
        parsed = urlparse(str(url))
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise RuntimeError("云盘返回的下载地址无效")
        limit = int(max_bytes) if max_bytes and int(max_bytes) > 0 else remote_download_limit(0)
        with self.client.stream("GET", url, headers=headers or {}) as response:
            if response.status_code != 200:
                raise RuntimeError(f"云盘下载失败（HTTP {response.status_code}）")
            declared = _header_int(response, "content-length")
            write_limited_chunks(
                response.iter_bytes(65536),
                Path(local_path),
                max_bytes=limit,
                declared_size=declared,
            )

    def list_tree(self, root_path: str) -> list[RemoteFile]:
        raise NotImplementedError

    def _root_children(self) -> Any:
        """Make a lightweight authenticated call to verify the root is reachable."""

        return None

    def remote_exists(self, root_path: str) -> bool:
        try:
            segments = _segments(root_path)
            if not segments:
                self._root_children()
                return True
            resolver = getattr(self, "_resolve_folder", None)
            if callable(resolver):
                resolver(segments)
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
        self.base_url = str(self.config.get("base_url") or "https://api.aliyundrive.com").strip().rstrip("/")
        self.auth_url = (
            str(self.config.get("auth_url") or "https://auth.aliyuncs.com/v2/oauth/token").strip().rstrip("/")
        )
        self.drive_id = str(self.config.get("drive_id") or "")
        self._access_token = str(self.config.get("access_token") or "")
        self._seed_refresh_token = str(self.config.get("refresh_token") or "").strip()
        self._refresh_token = self._seed_refresh_token
        self._token_time = time.monotonic() if self._access_token else 0.0
        self._token_lock = threading.Lock()
        self._token_store_path: Path | None = None
        cache_root = str(self.config.get("_cache_root") or "").strip()
        if cache_root:
            storage_id = re.sub(r"[^a-zA-Z0-9._-]", "_", str(self.config.get("_storage_id") or "default"))
            self._token_store_path = Path(cache_root) / f".aliyun-token-{storage_id[:48]}.json"
            self._load_persisted_refresh_token()

    def _seed_digest(self) -> str:
        return hashlib.sha256(self._seed_refresh_token.encode("utf-8")).hexdigest()

    def _load_persisted_refresh_token(self) -> None:
        path = self._token_store_path
        if path is None or not self._seed_refresh_token or not path.is_file():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        saved = data.get("refresh_token")
        if isinstance(saved, str) and saved.strip() and data.get("seed_hash") == self._seed_digest():
            self._refresh_token = saved.strip()

    def _save_persisted_refresh_token(self) -> None:
        path = self._token_store_path
        if path is None or not self._seed_refresh_token:
            return
        payload = {"seed_hash": self._seed_digest(), "refresh_token": self._refresh_token}
        tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            with contextlib.suppress(OSError):
                tmp.chmod(0o600)
            tmp.replace(path)
        except OSError:
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": "application/json",
            "x-canary": "client=web,app=adrive,version=v4.7.0",
        }

    def _ensure_token(self, *, force: bool = False) -> None:
        with self._token_lock:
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
            data = _checked_json(response, "云盘接口")
            token = data.get("access_token")
            if not token:
                raise RuntimeError("阿里云盘未返回 access_token")
            self._access_token = str(token)
            rotated = data.get("refresh_token")
            if rotated and str(rotated).strip() != self._refresh_token:
                self._refresh_token = str(rotated).strip()
                self._save_persisted_refresh_token()
            self._token_time = time.monotonic()

    def _post_api(self, url: str, body: dict[str, Any]) -> Any:
        self._ensure_token()
        token_snapshot = self._access_token
        response = self.client.post(url, json=body, headers=self._headers())
        if response.status_code in (401, 403) and self._refresh_token.strip():
            # Only force a refresh when another thread has not already rotated the access token.
            self._ensure_token(force=self._access_token == token_snapshot)
            response = self.client.post(url, json=body, headers=self._headers())
        return response

    def _root_children(self) -> list[dict[str, Any]]:
        return self._children("root")

    def _children(self, parent_id: str) -> list[dict[str, Any]]:
        if not self.drive_id:
            self._ensure_token()
            raise RuntimeError("阿里云盘存储缺少 drive_id")
        items: list[dict[str, Any]] = []
        marker = ""
        seen_markers: set[str] = set()
        completed = False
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
            data = _checked_json(response, "云盘接口")
            if not isinstance(data, dict):
                raise RuntimeError("阿里云盘返回了无效的目录数据")
            batch = data.get("items")
            batch = [item for item in batch if isinstance(item, dict)] if isinstance(batch, list) else []
            items.extend(batch)
            marker = str(data.get("next_marker") or "")
            if not marker or not batch:
                completed = True
                break
            if marker in seen_markers:
                raise RuntimeError("阿里云盘分页游标重复，已中止遍历以免误标缺失")
            seen_markers.add(marker)
        if not completed:
            raise RuntimeError("阿里云盘目录分页超过 50 页上限，已中止遍历以免误标缺失")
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
            if folder_id in visited:
                continue
            if len(visited) >= 2000:
                raise RuntimeError("云盘目录数量超过 2000 上限，已中止遍历以免误标缺失")
            visited.add(folder_id)
            for item in self._children(folder_id):
                name = str(item.get("name") or "")
                if not name:
                    continue
                rel = f"{prefix}/{name}" if prefix else name
                if item.get("type") == "folder":
                    child_id = str(item.get("file_id") or "")
                    if child_id:
                        stack.append((child_id, rel))
                    continue
                file_id = str(item.get("file_id") or "")
                if not file_id:
                    continue
                out.append(
                    RemoteFile(
                        rel_path=rel,
                        remote_id=f"{file_id}|{name}",
                        size=int(item.get("size") or 0),
                        mtime=_parse_time(item.get("updated_at")),
                    )
                )
        return out

    def download(self, remote_id: str, local_path: Path, *, max_bytes: int | None = None) -> None:
        file_id, _, _filename = remote_id.partition("|")
        if not file_id:
            raise RuntimeError("阿里云盘文件标识为空")
        response = self._post_api(
            f"{self.base_url}/v2/file/get_download_url",
            {"drive_id": self.drive_id, "file_id": file_id, "expire_sec": 900},
        )
        if response.status_code >= 400:
            raise RuntimeError(f"阿里云盘获取下载地址失败（HTTP {response.status_code}）")
        data = _checked_json(response, "云盘接口")
        url = (data.get("url") or data.get("download_url")) if isinstance(data, dict) else None
        if not url:
            raise RuntimeError("阿里云盘未返回下载地址")
        self.download_to(str(url), local_path, max_bytes=max_bytes)


class Cloud115Adapter(CloudAdapter):
    """115 网盘 adapter using a user-provided cookie."""

    provider = "115"

    def __init__(self, config: dict[str, Any], client: Any | None = None) -> None:
        super().__init__(config, client)
        self.base_url = str(self.config.get("base_url") or "https://webapi.115.com").strip().rstrip("/")
        self.cookie = str(self.config.get("cookie") or "").strip()
        if not self.cookie:
            raise RuntimeError("115 存储缺少 cookie")

    def _headers(self) -> dict[str, str]:
        return {"Cookie": self.cookie, "User-Agent": USER_AGENT, "Referer": "https://115.com/"}

    def _root_children(self) -> list[dict[str, Any]]:
        return self._list_folder("0")

    def _list_folder(self, cid: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        offset = 0
        page_size = 1000
        completed = False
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
            data = _checked_json(response, "云盘接口")
            if isinstance(data, dict) and data.get("state") is False:
                raise RuntimeError(
                    f"115 接口返回错误：{data.get('error') or data.get('message') or 'unknown'}"
                )
            page = data.get("data") if isinstance(data, dict) else data
            if isinstance(page, dict):
                page = page.get("list") or page.get("data") or []
            batch = (
                [item for item in (page or []) if isinstance(item, dict)] if isinstance(page, list) else []
            )
            if not batch:
                completed = True
                break
            fresh: list[dict[str, Any]] = []
            for item in batch:
                key = str(
                    item.get("fid")
                    or item.get("cid")
                    or item.get("pick_code")
                    or item.get("pickcode")
                    or item.get("n")
                    or item.get("name")
                    or ""
                )
                if key and key in seen_keys:
                    continue
                if key:
                    seen_keys.add(key)
                fresh.append(item)
            if not fresh:
                if len(batch) >= page_size:
                    # A full page made entirely of already-seen keys means the endpoint ignored
                    # paging and repeated a full page: fail closed instead of returning a truncated
                    # listing that the scanner would then mark as missing.
                    raise RuntimeError("115 目录分页重复，已中止遍历以免误标缺失")
                # Small folders whose final partial page is repeated by endpoints ignoring offset
                # are complete already; preserve that compatibility.
                completed = True
                break
            rows.extend(fresh)
            offset += len(batch)
        if not completed:
            raise RuntimeError("115 目录分页超过 50 页上限，已中止遍历以免误标缺失")
        return rows

    @staticmethod
    def _as_bool(value: Any) -> bool:
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "y"}
        return bool(value)

    @staticmethod
    def _is_folder(item: dict[str, Any]) -> bool:
        if item.get("is_dir") is not None:
            return Cloud115Adapter._as_bool(item.get("is_dir"))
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
            if folder_id in visited:
                continue
            if len(visited) >= 2000:
                raise RuntimeError("115 目录数量超过 2000 上限，已中止遍历以免误标缺失")
            visited.add(folder_id)
            for item in self._list_folder(folder_id):
                name = str(item.get("n") or item.get("name") or "")
                if not name:
                    continue
                rel = f"{prefix}/{name}" if prefix else name
                if self._is_folder(item):
                    folder_id = str(item.get("cid") or item.get("fid") or "")
                    if folder_id:
                        stack.append((folder_id, rel))
                    continue
                pick = str(item.get("pick_code") or item.get("pickcode") or item.get("fid") or "")
                if not pick:
                    continue
                out.append(
                    RemoteFile(
                        rel_path=rel,
                        remote_id=pick,
                        size=int(item.get("s") or item.get("size") or 0),
                        mtime=_parse_time(item.get("te") or item.get("t")),
                    )
                )
        return out

    def download(self, remote_id: str, local_path: Path, *, max_bytes: int | None = None) -> None:
        pickcode = str(remote_id or "").strip()
        if not pickcode:
            raise RuntimeError("115 文件 pickcode 为空")
        limit = _download_limit(max_bytes)
        with self.client.stream(
            "GET",
            f"{self.base_url}/files/download",
            params={"pickcode": pickcode},
            headers=self._headers(),
        ) as response:
            if response.status_code != 200:
                raise RuntimeError(f"115 获取下载地址失败（HTTP {response.status_code}）")
            headers = getattr(response, "headers", None) or {}
            content_type = next(
                (str(value) for key, value in headers.items() if str(key).lower() == "content-type"),
                "",
            ).lower()
            if "json" in content_type:
                raw = _read_limited_json_stream(response, MAX_JSON_RESPONSE_BYTES)
                try:
                    data = json.loads(raw.decode("utf-8", errors="replace"))
                except ValueError as exc:
                    raise RuntimeError("115 下载接口返回了无效 JSON") from exc
                if not isinstance(data, dict) or data.get("state") is False:
                    message = (
                        (data.get("error") or data.get("message")) if isinstance(data, dict) else "未知错误"
                    )
                    raise RuntimeError(f"115 获取下载地址失败：{message or '未知错误'}")
                payload = data.get("data") if isinstance(data.get("data"), dict) else data
                url = str(payload.get("file_url") or payload.get("url") or "")
                if not url:
                    raise RuntimeError("115 未返回文件下载地址")
                self.download_to(
                    url,
                    local_path,
                    headers={"User-Agent": USER_AGENT, "Referer": "https://115.com/"},
                    max_bytes=limit,
                )
                return
            if any(token in content_type for token in ("text/html", "text/plain", "application/xml")):
                raise RuntimeError("115 下载返回了错误页面而非媒体文件")
            write_limited_chunks(
                response.iter_bytes(65536),
                Path(local_path),
                max_bytes=limit,
                declared_size=_header_int(response, "content-length"),
            )


class QuarkAdapter(CloudAdapter):
    """夸克网盘 adapter using a user-provided cookie."""

    provider = "quark"

    def __init__(self, config: dict[str, Any], client: Any | None = None) -> None:
        super().__init__(config, client)
        self.base_url = str(self.config.get("base_url") or "https://drive-pc.quark.cn").strip().rstrip("/")
        self.cookie = str(self.config.get("cookie") or "").strip()
        if not self.cookie:
            raise RuntimeError("夸克网盘存储缺少 cookie")

    def _headers(self) -> dict[str, str]:
        return {"Cookie": self.cookie, "User-Agent": USER_AGENT, "Referer": "https://pan.quark.cn/"}

    def _root_children(self) -> list[dict[str, Any]]:
        return self._list_folder("0")

    def _list_folder(self, fid: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        page_size = 100
        completed = False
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
            data = _checked_json(response, "云盘接口")
            if not isinstance(data, dict):
                raise RuntimeError("夸克网盘返回了无效的目录数据")
            if data.get("code") not in (None, 0):
                raise RuntimeError(f"夸克网盘接口返回错误：{data.get('message') or data.get('code')}")
            payload = data.get("data")
            raw_rows = payload.get("list") if isinstance(payload, dict) else []
            batch = [item for item in (raw_rows or []) if isinstance(item, dict)]
            rows.extend(batch)
            if len(batch) < page_size:
                completed = True
                break
        if not completed:
            raise RuntimeError("夸克网盘目录分页超过 50 页上限，已中止遍历以免误标缺失")
        return rows

    @staticmethod
    def _is_folder(item: dict[str, Any]) -> bool:
        directory = item.get("dir")
        if directory is not None:
            if isinstance(directory, str):
                return directory.strip().lower() in {"1", "true", "yes", "y"}
            return bool(directory)
        return item.get("file_type") in {0, "0"}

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
            if folder_id in visited:
                continue
            if len(visited) >= 2000:
                raise RuntimeError("夸克网盘目录数量超过 2000 上限，已中止遍历以免误标缺失")
            visited.add(folder_id)
            for item in self._list_folder(folder_id):
                name = str(item.get("file_name") or item.get("name") or "")
                if not name:
                    continue
                rel = f"{prefix}/{name}" if prefix else name
                if self._is_folder(item):
                    folder_id = str(item.get("fid") or "")
                    if folder_id:
                        stack.append((folder_id, rel))
                    continue
                file_id = str(item.get("fid") or "")
                if not file_id:
                    continue
                out.append(
                    RemoteFile(
                        rel_path=rel,
                        remote_id=file_id,
                        size=int(item.get("size") or 0),
                        mtime=_parse_time(item.get("updated_at") or item.get("last_update_at")),
                    )
                )
        return out

    def download(self, remote_id: str, local_path: Path, *, max_bytes: int | None = None) -> None:
        file_id = str(remote_id or "").strip()
        if not file_id:
            raise RuntimeError("夸克网盘文件标识为空")
        response = self.client.post(
            f"{self.base_url}/1/clouddrive/file/download",
            params={"pr": "ucpro", "fr": "pc"},
            json={"fids": [file_id]},
            headers=self._headers(),
        )
        if response.status_code >= 400:
            raise RuntimeError(f"夸克网盘获取下载地址失败（HTTP {response.status_code}）")
        data = _checked_json(response, "云盘接口")
        if not isinstance(data, dict) or data.get("code") not in (None, 0):
            message = data.get("message") if isinstance(data, dict) else None
            raise RuntimeError(f"夸克网盘下载接口返回错误：{message or '未知错误'}")
        rows = data.get("data")
        url = ""
        if isinstance(rows, list) and rows and isinstance(rows[0], dict):
            url = str(rows[0].get("download_url") or "")
        elif isinstance(data, dict):
            url = str(data.get("download_url") or "")
        if not url:
            raise RuntimeError("夸克网盘未返回下载地址")
        self.download_to(
            url,
            local_path,
            headers={"User-Agent": USER_AGENT, "Referer": "https://pan.quark.cn/"},
            max_bytes=max_bytes,
        )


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
            adapter_config = {
                **self.config,
                "_cache_root": str(cache_root),
                "_storage_id": storage_id,
            }
            adapter = ADAPTERS[provider](adapter_config)
        self.adapter = adapter
        self.provider = provider or getattr(adapter, "provider", "")

    def remote_exists(self, root_path: str) -> bool:
        return self.adapter.remote_exists(root_path)

    def list_remote(self, root_path: str) -> list[RemoteFile]:
        return self.adapter.list_tree(root_path)

    def download_remote(
        self,
        remote_id: str,
        root_path: str,
        rel_path: str,
        local_path: Path,
        *,
        max_bytes: int | None = None,
    ) -> None:
        method = self.adapter.download
        try:
            params = inspect.signature(method).parameters
            accepts_limit = "max_bytes" in params or any(
                parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in params.values()
            )
        except (TypeError, ValueError):
            accepts_limit = False
        if accepts_limit:
            method(remote_id, local_path, max_bytes=max_bytes)
        else:
            method(remote_id, local_path)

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
