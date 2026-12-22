"""WebDAV remote storage backend (PROPFIND traversal + GET cache download)."""

from __future__ import annotations

import email.utils
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

import httpx

from solune_plugin_sdk import Plugin, PluginContext
from solune_plugin_sdk.storage import RemoteCacheBackend, RemoteFile

PROPFIND_BODY = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<d:propfind xmlns:d="DAV:"><d:prop>'
    "<d:resourcetype/><d:getcontentlength/><d:getlastmodified/>"
    "</d:prop></d:propfind>"
)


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


def parse_multistatus(
    xml_text: str, base_url: str, root_path: str
) -> list[tuple[str, str, bool, int, float]]:
    """Parse a WebDAV multistatus response into ``(href_url, rel_path, is_collection, size, mtime)``."""

    root = ET.fromstring(xml_text)
    root_prefix = root_path.rstrip("/")
    out: list[tuple[str, str, bool, int, float]] = []
    for response in root.iter():
        if _local(response.tag) != "response":
            continue
        href_el = next((child for child in response if _local(child.tag) == "href"), None)
        if href_el is None or not (href_el.text or "").strip():
            continue
        href = (href_el.text or "").strip()
        absolute = urljoin(base_url, href)
        parsed_path = unquote(urlparse(absolute).path)
        if parsed_path.rstrip("/") == root_prefix.rstrip("/"):
            continue
        if root_prefix and not parsed_path.startswith(root_prefix.rstrip("/") + "/"):
            continue
        rel = parsed_path[len(root_prefix.rstrip("/")) :].lstrip("/")
        if not rel:
            continue
        is_collection = False
        size = 0
        mtime = 0.0
        for element in response.iter():
            name = _local(element.tag)
            if name == "resourcetype":
                is_collection = any(_local(child.tag) == "collection" for child in element)
            elif name == "getcontentlength":
                try:
                    size = int((element.text or "0").strip() or 0)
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
        self.url = url
        self.base_url = url + "/"
        if client is not None:
            self.client = client
        else:
            username = str(self.config.get("username") or "")
            password = str(self.config.get("password") or "")
            verify = bool(self.config.get("verify_tls", True))
            self.client = httpx.Client(
                auth=(username, password) if username else None,
                timeout=httpx.Timeout(float(self.config.get("timeout_seconds") or 30.0)),
                follow_redirects=True,
                verify=verify,
            )

    def _root_url(self, root_path: str) -> str:
        raw = root_path.strip()
        if raw.startswith("http://") or raw.startswith("https://"):
            return raw.rstrip("/") + "/"
        return f"{self.url}/{raw.lstrip('/')}" if raw.strip("/") else f"{self.url}/"

    def _propfind(self, url: str, *, depth: str = "1") -> Any:
        return self.client.request(
            "PROPFIND",
            url,
            content=PROPFIND_BODY.encode("utf-8"),
            headers={"Depth": depth, "Content-Type": "application/xml; charset=utf-8"},
        )

    def remote_exists(self, root_path: str) -> bool:
        try:
            response = self._propfind(self._root_url(root_path), depth="0")
        except Exception:
            return False
        return response.status_code in (200, 207)

    def list_remote(self, root_path: str) -> list[RemoteFile]:
        root_url = self._root_url(root_path)
        root_path_part = unquote(urlparse(root_url).path)
        collected: list[RemoteFile] = []
        visited: set[str] = set()
        queue = [root_url]
        while queue:
            current = queue.pop(0)
            if current in visited or len(visited) > 200:
                continue
            visited.add(current)
            response = self._propfind(current, depth="1")
            if response.status_code not in (200, 207):
                raise RuntimeError(f"WebDAV PROPFIND 失败（HTTP {response.status_code}）")
            for absolute, rel, is_collection, size, mtime in parse_multistatus(
                response.text, current, root_path_part
            ):
                if is_collection:
                    directory_url = absolute if absolute.endswith("/") else absolute + "/"
                    queue.append(directory_url)
                else:
                    collected.append(RemoteFile(rel_path=rel, remote_id=absolute, size=size, mtime=mtime))
        return collected

    def download_remote(self, remote_id: str, root_path: str, rel_path: str, local_path: Path) -> None:
        with self.client.stream("GET", remote_id) as response:
            if response.status_code != 200:
                raise RuntimeError(f"WebDAV 下载失败（HTTP {response.status_code}）")
            with Path(local_path).open("wb") as output:
                for chunk in response.iter_bytes(65536):
                    output.write(chunk)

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
