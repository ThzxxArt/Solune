"""Assrt (伪射手) subtitle provider."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from solune_plugin_sdk import Plugin, PluginContext

USER_AGENT = "Solune/0.1.4"
MAX_SUBTITLE_BYTES = 2 * 1024 * 1024


def normalize_search(payload: Any, context: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    sub = payload.get("sub")
    rows = sub.get("subs") if isinstance(sub, dict) else None
    if not isinstance(rows, list):
        return []
    out: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        lang = row.get("lang")
        language = ""
        if isinstance(lang, dict):
            language = str(lang.get("desc") or lang.get("lang") or lang.get("langlist") or "")
        else:
            language = str(lang or "")
        file_list = row.get("filelist") if isinstance(row.get("filelist"), list) else []
        first_file = file_list[0] if file_list and isinstance(file_list[0], dict) else {}
        filename = str(
            first_file.get("f_name")
            or first_file.get("f")
            or first_file.get("filename")
            or row.get("filename")
            or row.get("f_name")
            or row.get("videoname")
            or row.get("native_name")
            or ""
        )
        try:
            downloads = int(row.get("vote_score") or 0)
        except (TypeError, ValueError):
            downloads = 0
        out.append(
            {
                "id": str(row["id"]),
                "title": str(row.get("videoname") or row.get("native_name") or context.get("title") or ""),
                "language": language,
                "release": str(row.get("videoname") or row.get("native_name") or filename),
                "format": filename.rsplit(".", 1)[-1].lower() if "." in filename else "",
                "downloads": downloads,
                "payload": {"id": row["id"]},
            }
        )
    return out


class AssrtProvider:
    name = "assrt"

    def __init__(self, ctx: PluginContext) -> None:
        self.ctx = ctx

    @property
    def base_url(self) -> str:
        return str(self.ctx.config.get("base_url") or "https://api.assrt.net/v1").rstrip("/")

    def _ready(self) -> bool:
        return bool(self.ctx.config.get("enabled")) and bool(str(self.ctx.config.get("token") or "").strip())

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {str(self.ctx.config.get('token') or '').strip()}",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }

    async def search(self, context: dict[str, Any]) -> list[dict[str, Any]]:
        if not self._ready():
            return []
        query = str(context.get("query") or context.get("title") or "").strip()
        if not query:
            return []
        try:
            response = await self.ctx.http.get(
                f"{self.base_url}/sub/search",
                params={"q": query, "no_muxer": 1, "filelist": 1, "cnt": 15},
                headers=self._headers(),
            )
            if response.status_code != 200:
                return []
            return normalize_search(response.json(), context)
        except Exception as exc:
            self.ctx.logger.warning("assrt search failed", error=str(exc))
            return []

    async def download(self, result_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self._ready():
            raise RuntimeError("Assrt 未启用或未配置 Token")
        sub_id = payload.get("id") or result_id
        try:
            sub_id = int(sub_id)
        except (TypeError, ValueError):
            raise RuntimeError("无效的 Assrt 字幕 ID") from None
        response = await self.ctx.http.get(
            f"{self.base_url}/sub/detail", params={"id": sub_id}, headers=self._headers()
        )
        if response.status_code != 200:
            raise RuntimeError(f"Assrt 详情请求失败（HTTP {response.status_code}）")
        data = response.json()
        sub = data.get("sub") if isinstance(data, dict) else None
        subs = sub.get("subs") if isinstance(sub, dict) else None
        files: list[dict[str, Any]] = []
        for entry in subs or []:
            if not isinstance(entry, dict):
                continue
            if isinstance(entry.get("filelist"), list):
                files.extend(item for item in entry["filelist"] if isinstance(item, dict) and item.get("url"))
            if entry.get("url"):
                files.append(
                    {
                        "url": entry.get("url"),
                        "f_name": entry.get("f_name") or entry.get("f") or entry.get("filename") or "",
                    }
                )
        if not files:
            raise RuntimeError("Assrt 未返回可下载的字幕文件")
        target = files[0]
        url = str(target.get("url") or "")
        if not url:
            raise RuntimeError("Assrt 字幕地址为空")
        file_response = await self.ctx.http.get(
            urljoin(self.base_url + "/", url), headers={"User-Agent": USER_AGENT}
        )
        if file_response.status_code != 200:
            raise RuntimeError("Assrt 字幕文件下载失败")
        content = file_response.content
        size = len(content) if isinstance(content, bytes) else len(str(content).encode("utf-8"))
        if size > MAX_SUBTITLE_BYTES:
            raise RuntimeError("Assrt 字幕文件超过 2 MiB 大小限制")
        filename = str(
            target.get("f_name")
            or target.get("f")
            or target.get("filename")
            or target.get("file_name")
            or f"assrt_{sub_id}.srt"
        )
        return {
            "content": content,
            "filename": filename,
            "language": str(payload.get("language") or ""),
            "title": str(payload.get("release") or ""),
        }


class AssrtPlugin(Plugin):
    manifest_path = Path(__file__).parent / "solune-plugin.toml"

    async def setup(self, ctx: PluginContext) -> None:
        ctx.register(
            "subtitle.provider",
            "assrt",
            AssrtProvider(ctx),
            priority=55,
            label="伪射手",
            description="搜索并下载 Assrt 中文字幕",
        )


plugin = AssrtPlugin()
