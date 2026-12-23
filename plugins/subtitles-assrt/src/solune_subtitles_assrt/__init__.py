"""Assrt (伪射手) subtitle provider."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from solune_plugin_sdk import Plugin, PluginContext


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
            language = str(lang.get("desc") or lang.get("langlist") or "")
        else:
            language = str(lang or "")
        file_list = row.get("filelist") if isinstance(row.get("filelist"), list) else []
        first_file = file_list[0] if file_list and isinstance(file_list[0], dict) else {}
        filename = str(first_file.get("f_name") or row.get("videoname") or row.get("native_name") or "")
        out.append(
            {
                "id": str(row["id"]),
                "title": str(row.get("videoname") or row.get("native_name") or context.get("title") or ""),
                "language": language,
                "release": str(row.get("videoname") or filename),
                "format": filename.rsplit(".", 1)[-1].lower() if "." in filename else "",
                "downloads": int(row.get("vote_score") or 0),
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
            "Authorization": f"Bearer {self.ctx.config.get('token') or ''}",
            "Accept": "application/json",
            "User-Agent": "Solune/0.1.0",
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
                params={"q": query, "no_muxer": 1, "cnt": 20},
                headers=self._headers(),
            )
            if response.status_code >= 400:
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
        if response.status_code >= 400:
            raise RuntimeError(f"Assrt 详情请求失败（HTTP {response.status_code}）")
        data = response.json()
        subs = (data.get("sub") or {}).get("subs") if isinstance(data, dict) else None
        files: list[dict[str, Any]] = []
        for entry in subs or []:
            if isinstance(entry, dict) and isinstance(entry.get("filelist"), list):
                files.extend(item for item in entry["filelist"] if isinstance(item, dict))
            if isinstance(entry, dict) and entry.get("url"):
                files.append({"url": entry.get("url"), "f_name": entry.get("filename") or ""})
        if not files:
            raise RuntimeError("Assrt 未返回可下载的字幕文件")
        target = files[0]
        url = str(target.get("url") or "")
        if not url:
            raise RuntimeError("Assrt 字幕地址为空")
        file_response = await self.ctx.http.get(
            urljoin(self.base_url + "/", url), headers={"User-Agent": "Solune/0.1.0"}
        )
        if file_response.status_code >= 400:
            raise RuntimeError("Assrt 字幕文件下载失败")
        content = file_response.content
        if isinstance(content, bytes):
            content = content.decode("utf-8-sig", errors="replace")
        return {
            "content": str(content),
            "filename": str(target.get("f_name") or f"assrt_{sub_id}.srt"),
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
