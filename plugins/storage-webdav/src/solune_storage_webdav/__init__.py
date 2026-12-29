"""WebDAV remote storage backend (PROPFIND traversal + GET cache download)."""

from __future__ import annotations

import email.utils
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

import httpx

from solune_plugin_sdk import Plugin, PluginContext
from solune_plugin_sdk.storage import (
    RemoteCacheBackend,
    RemoteFile,
    remote_download_limit,
    write_limited_chunks,
)

PROPFIND_BODY = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<d:propfind xmlns:d="DAV:"><d:prop>'
    "<d:resourcetype/><d:getcontentlength/><d:getlastmodified/>"
    "</d:prop></d:propfind>"
)
MAX_PROPFIND_BYTES = 8 * 1024 * 1024


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def parse_http_date(value: str | None) -> float:
    if not value:
        return 0.0
    try:
        parsed = email.utils.parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=__import__("datetime").timezone.utc).timestamp()
        return parsed.timestamp()
    except Exception:
        return 0.0


def _origin(parsed: Any) -> tuple[str, str, int | None]:
    scheme = str(parsed.scheme or "").lower()
    host = str(parsed.hostname or "").lower().rstrip(".")
    port = parsed.port
    if port is None:
        port = 443 if scheme == "https" else 80 if scheme == "http" else None
    return scheme, host, port


def _normalized_url_path(path: str) -> str:
    """Decode and collapse a URL path while rejecting traversal segments."""

    raw = str(path or "")
    if any(ch in raw for ch in "\x00\r\n\\"):
        raise ValueError("WebDAV 路径包含非法字符")
    decoded = raw
    for _ in range(3):
        next_decoded = unquote(decoded)
        if next_decoded == decoded:
            break
        decoded = next_decoded
    if any(ch in decoded for ch in "\x00\r\n\\"):
        raise ValueError("WebDAV 路径包含非法字符")
    parts: list[str] = []
    for part in decoded.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise ValueError("WebDAV 路径不允许包含 ..")
        parts.append(part)
    return "/" + "/".join(parts)


def _safe_rel_path(value: str) -> str | None:
    if not value or "\x00" in value or "\r" in value or "\n" in value:
        return None
    text = value.replace("\\", "/")
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if not parts or any(part == ".." or part.startswith(".") for part in parts):
        return None
    return "/".join(parts)


def parse_multistatus(
    xml_text: str, base_url: str, root_path: str
) -> list[tuple[str, str, bool, int, float]]:
    """Parse a WebDAV multistatus response into ``(href_url, rel_path, is_collection, size, mtime)``."""

    upper = xml_text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise ValueError("WebDAV XML 不允许 DOCTYPE/ENTITY 声明")
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"WebDAV 返回了无效的 XML：{exc}") from exc
    base_parsed = urlparse(base_url)
    base_origin = _origin(base_parsed)
    if "://" in root_path:
        root_prefix = _normalized_url_path(urlparse(root_path).path)
    else:
        root_prefix = _normalized_url_path("/" + root_path.lstrip("/"))
    if root_prefix == "/":
        root_prefix = ""
    out: list[tuple[str, str, bool, int, float]] = []
    seen_rels: set[str] = set()
    for response in root.iter():
        if _local(response.tag) != "response":
            continue
        status_el = next((child for child in response if _local(child.tag) == "status"), None)
        if status_el is not None:
            status_match = re.match(r"HTTP/\d(?:\.\d)?\s+(\d{3})", (status_el.text or "").strip())
            if status_match and not 200 <= int(status_match.group(1)) < 300:
                continue
        href_el = next((child for child in response if _local(child.tag) == "href"), None)
        if href_el is None or not (href_el.text or "").strip():
            continue
        href = (href_el.text or "").strip()
        absolute = urljoin(base_url, href)
        parsed_url = urlparse(absolute)
        if _origin(parsed_url) != base_origin:
            continue
        parsed_path = unquote(parsed_url.path)
        if "\\" in parsed_path or "\x00" in parsed_path:
            continue
        if parsed_path.rstrip("/") == root_prefix.rstrip("/"):
            continue
        if root_prefix and not parsed_path.startswith(root_prefix.rstrip("/") + "/"):
            continue
        rel_raw = parsed_path[len(root_prefix.rstrip("/")) :].lstrip("/")
        rel = _safe_rel_path(rel_raw)
        if not rel or rel in seen_rels:
            continue
        seen_rels.add(rel)
        is_collection = False
        size = 0
        mtime = 0.0
        for element in response.iter():
            name = _local(element.tag)
            if name == "resourcetype":
                is_collection = any(_local(child.tag) == "collection" for child in element)
            elif name == "getcontentlength":
                try:
                    size = max(0, int((element.text or "0").strip() or 0))
                except ValueError:
                    size = 0
            elif name == "getlastmodified":
                mtime = parse_http_date(element.text)
        out.append((absolute, rel, is_collection, size, mtime))
    return out


class WebdavBackend(RemoteCacheBackend):
    plugin_id = "storage.webdav"

    def __init__(
        self,
        config: dict | None,
        *,
        cache_root: Path,
        storage_id: str = "remote",
        client: Any | None = None,
    ) -> None:
        super().__init__(config, cache_root=cache_root, storage_id=storage_id)
        url = str(self.config.get("url") or "").strip().rstrip("/")
        if not url:
            raise ValueError("WebDAV 存储缺少 url 配置")
        parsed_url = urlparse(url)
        if parsed_url.scheme not in {"http", "https"} or not parsed_url.hostname:
            raise ValueError("WebDAV 存储 url 必须是有效的 http(s) 地址")
        if parsed_url.query or parsed_url.fragment:
            raise ValueError("WebDAV 存储 url 不能包含查询或片段")
        self.url = url
        self.base_url = url + "/"
        self._origin = _origin(parsed_url)
        self.base_path = _normalized_url_path(parsed_url.path)
        if client is not None:
            self.client = client
        else:
            username = str(self.config.get("username") or "")
            password = str(self.config.get("password") or "")
            raw_verify = self.config.get("verify_tls", True)
            if isinstance(raw_verify, str):
                verify = raw_verify.strip().lower() not in {"0", "false", "no", "off"}
            else:
                verify = bool(raw_verify)
            try:
                timeout_seconds = float(self.config.get("timeout_seconds") or 30.0)
            except (TypeError, ValueError):
                timeout_seconds = 30.0
            timeout_seconds = max(1.0, min(300.0, timeout_seconds))
            self.client = httpx.Client(
                auth=(username, password) if username else None,
                timeout=httpx.Timeout(timeout_seconds),
                follow_redirects=False,
                verify=verify,
            )

    def _root_url(self, root_path: str) -> str:
        raw = root_path.strip()
        if any(ch in raw for ch in "?#\x00\r\n\\"):
            raise ValueError("WebDAV 路径包含非法字符")
        base_path = self.base_path.rstrip("/")
        if raw.startswith("http://") or raw.startswith("https://"):
            parsed = urlparse(raw)
            if _origin(parsed) != self._origin:
                raise ValueError("WebDAV 路径不能指向其它主机")
            if parsed.query or parsed.fragment:
                raise ValueError("WebDAV 路径不能包含查询或片段")
            parsed_path = _normalized_url_path(parsed.path)
            if base_path and parsed_path != base_path and not parsed_path.startswith(base_path + "/"):
                raise ValueError("WebDAV 路径必须位于配置的根目录内")
            return raw.rstrip("/") + "/"
        normalized = _normalized_url_path("/" + raw.lstrip("/"))
        relative = normalized.lstrip("/")
        # Collection URLs must end with "/" so PROPFIND treats them as the directory itself and
        # relative hrefs in the multistatus body resolve inside it instead of its parent.
        return f"{self.url}/{relative}/" if relative else f"{self.url}/"

    def _propfind(self, url: str, *, depth: str = "1") -> tuple[int, str]:
        headers = {"Depth": depth, "Content-Type": "application/xml; charset=utf-8"}
        body = PROPFIND_BODY.encode("utf-8")
        # Real httpx clients stream the response so an oversized multistatus body is rejected
        # before the whole payload is buffered in memory. Lightweight test doubles that only expose
        # ``request`` keep the bounded fallback path below.
        if isinstance(self.client, httpx.Client):
            with self.client.stream("PROPFIND", url, content=body, headers=headers) as response:
                status = int(response.status_code)
                if status not in (200, 207):
                    return status, ""
                try:
                    declared = int(response.headers.get("content-length") or 0)
                except (TypeError, ValueError, OverflowError):
                    declared = 0
                if declared > MAX_PROPFIND_BYTES:
                    raise RuntimeError("WebDAV 目录响应超过 8 MiB 大小限制")
                chunks: list[bytes] = []
                total = 0
                for chunk in response.iter_bytes(65536):
                    total += len(chunk)
                    if total > MAX_PROPFIND_BYTES:
                        raise RuntimeError("WebDAV 目录响应超过 8 MiB 大小限制")
                    chunks.append(chunk)
                return status, b"".join(chunks).decode("utf-8", errors="replace")
        response = self.client.request("PROPFIND", url, content=body, headers=headers)
        status = int(getattr(response, "status_code", 0) or 0)
        if status not in (200, 207):
            return status, ""
        body = getattr(response, "content", None)
        if isinstance(body, (bytes, bytearray)):
            if len(body) > MAX_PROPFIND_BYTES:
                raise RuntimeError("WebDAV 目录响应超过 8 MiB 大小限制")
            return status, body.decode("utf-8", errors="replace")
        text = str(getattr(response, "text", "") or "")
        if len(text.encode("utf-8", errors="replace")) > MAX_PROPFIND_BYTES:
            raise RuntimeError("WebDAV 目录响应超过 8 MiB 大小限制")
        return status, text

    def remote_exists(self, root_path: str) -> bool:
        try:
            status, _text = self._propfind(self._root_url(root_path), depth="0")
        except Exception:
            return False
        return status in (200, 207)

    def list_remote(self, root_path: str) -> list[RemoteFile]:
        root_url = self._root_url(root_path)
        root_path_part = unquote(urlparse(root_url).path)
        collected: list[RemoteFile] = []
        visited: set[str] = set()
        seen_files: set[str] = set()
        queue = [root_url]
        while queue:
            current = queue.pop(0)
            if current in visited:
                continue
            if len(visited) >= 2000:
                raise RuntimeError("WebDAV 目录数量超过 2000 上限，已中止遍历以免误标缺失")
            visited.add(current)
            status, text = self._propfind(current, depth="1")
            if status not in (200, 207):
                raise RuntimeError(f"WebDAV PROPFIND 失败（HTTP {status}）")
            try:
                entries = parse_multistatus(text, current, root_path_part)
            except ValueError as exc:
                raise RuntimeError(str(exc)) from exc
            for absolute, rel, is_collection, size, mtime in entries:
                if is_collection:
                    directory_url = absolute if absolute.endswith("/") else absolute + "/"
                    if directory_url not in visited:
                        queue.append(directory_url)
                elif rel not in seen_files:
                    seen_files.add(rel)
                    collected.append(RemoteFile(rel_path=rel, remote_id=absolute, size=size, mtime=mtime))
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
        parsed = urlparse(remote_id)
        if parsed.scheme not in {"http", "https"} or _origin(parsed) != self._origin:
            raise RuntimeError("WebDAV 下载地址不在当前服务器范围内")
        if parsed.query or parsed.fragment:
            raise RuntimeError("WebDAV 下载地址包含非法查询或片段")
        base_path = self.base_path.rstrip("/")
        try:
            remote_path = _normalized_url_path(parsed.path)
        except ValueError as exc:
            raise RuntimeError(f"WebDAV 下载地址不合法：{exc}") from exc
        if base_path and remote_path != base_path and not remote_path.startswith(base_path + "/"):
            raise RuntimeError("WebDAV 下载地址不在配置的根目录内")
        if remote_path == base_path:
            raise RuntimeError("WebDAV 下载地址不能指向根目录")
        try:
            limit = int(max_bytes or 0)
        except (TypeError, ValueError, OverflowError):
            limit = 0
        if limit <= 0:
            limit = remote_download_limit(0)
        with self.client.stream("GET", remote_id) as response:
            if response.status_code != 200:
                raise RuntimeError(f"WebDAV 下载失败（HTTP {response.status_code}）")
            declared = 0
            try:
                for key, value in response.headers.items():
                    if str(key).lower() == "content-length":
                        declared = max(0, int(value))
                        break
            except (AttributeError, TypeError, ValueError, OverflowError):
                declared = 0
            write_limited_chunks(
                response.iter_bytes(65536),
                Path(local_path),
                max_bytes=limit,
                declared_size=declared,
            )

    def close(self) -> None:
        close = getattr(self.client, "close", None)
        if callable(close):
            close()


class StorageWebdavPlugin(Plugin):
    manifest_path = Path(__file__).parent / "solune-plugin.toml"

    async def setup(self, ctx: PluginContext) -> None:
        ctx.register(
            "storage.backend",
            "storage.webdav",
            WebdavBackend,
            priority=50,
            label="WebDAV 远程存储",
            description="PROPFIND / GET 读取远程 WebDAV 目录并缓存到本地",
            configFields=["url", "username", "password", "verify_tls"],
        )


plugin = StorageWebdavPlugin()
