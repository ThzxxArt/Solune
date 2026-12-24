"""OpenSubtitles.com subtitle provider (search + download)."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from solune_plugin_sdk import Plugin, PluginContext

USER_AGENT = "Solune v0.1.1"


def normalize_search(payload: Any, context: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    rows = payload.get("data")
    if not isinstance(rows, list):
        return []
    out: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        attributes = row.get("attributes") or {}
        if not isinstance(attributes, dict):
            continue
        files = attributes.get("files") or []
        file_row = files[0] if isinstance(files, list) and files and isinstance(files[0], dict) else {}
        file_id = file_row.get("file_id")
        if not file_id:
            continue
        file_name = str(file_row.get("file_name") or "")
        features = attributes.get("feature_details") or {}
        title = ""
        if isinstance(features, dict):
            title = str(features.get("title") or features.get("movie_name") or "")
        language = str(attributes.get("language") or "")
        out.append(
            {
                "id": str(file_id),
                "title": title or str(context.get("title") or ""),
                "language": language,
                "release": str(attributes.get("release") or file_name),
                "format": file_name.rsplit(".", 1)[-1].lower() if "." in file_name else "",
                "downloads": int(attributes.get("download_count") or 0),
                "payload": {"file_id": file_id, "file_name": file_name, "language": language},
            }
        )
    return out


class OpenSubtitlesProvider:
    name = "opensubtitles"

    def __init__(self, ctx: PluginContext) -> None:
        self.ctx = ctx

    @property
    def base_url(self) -> str:
        return str(self.ctx.config.get("base_url") or "https://api.opensubtitles.com/api/v1").rstrip("/")

    def _headers(self) -> dict[str, str]:
        return {
            "Api-Key": str(self.ctx.config.get("api_key") or ""),
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        }

    def _ready(self) -> bool:
        return bool(self.ctx.config.get("enabled")) and bool(
            str(self.ctx.config.get("api_key") or "").strip()
        )

    async def search(self, context: dict[str, Any]) -> list[dict[str, Any]]:
        if not self._ready():
            return []
        query = str(context.get("query") or context.get("title") or "").strip()
        if not query:
            return []
        params: dict[str, Any] = {
            "query": query,
            "languages": str(context.get("language") or self.ctx.config.get("languages") or "zh-cn,en"),
        }
        episode = context.get("episodeNumber")
        if isinstance(episode, int) and episode > 0:
            params["type"] = "episode"
            params["episode_number"] = episode
            if context.get("seasonNumber"):
                params["season_number"] = int(context["seasonNumber"])
        elif context.get("year"):
            params["year"] = int(context["year"])
        try:
            response = await self.ctx.http.get(
                f"{self.base_url}/subtitles", params=params, headers=self._headers()
            )
            if response.status_code >= 400:
                return []
            return normalize_search(response.json(), context)
        except Exception as exc:
            self.ctx.logger.warning("opensubtitles search failed", error=str(exc))
            return []

    async def download(self, result_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self._ready():
            raise RuntimeError("OpenSubtitles 未启用或未配置 API Key")
        file_id = payload.get("file_id") or result_id
        try:
            file_id = int(file_id)
        except (TypeError, ValueError):
            raise RuntimeError("无效的 OpenSubtitles 文件 ID") from None
        response = await self.ctx.http.post(
            f"{self.base_url}/download",
            headers={**self._headers(), "Content-Type": "application/json"},
            json={"file_id": file_id},
        )
        if response.status_code >= 400:
            raise RuntimeError(f"OpenSubtitles 下载被拒绝（HTTP {response.status_code}）")
        data = response.json()
        link = data.get("link") if isinstance(data, dict) else None
        if not link:
            raise RuntimeError("OpenSubtitles 未返回下载地址")
        download_url = urljoin(self.base_url + "/", str(link))
        file_response = await self.ctx.http.get(download_url, headers={"User-Agent": USER_AGENT})
        if file_response.status_code >= 400:
            raise RuntimeError("OpenSubtitles 字幕文件下载失败")
        content = file_response.content
        if isinstance(content, bytes):
            content = content.decode("utf-8-sig", errors="replace")
        return {
            "content": str(content),
            "filename": str(
                data.get("file_name") or payload.get("file_name") or f"opensubtitles_{file_id}.srt"
            ),
            "language": str(payload.get("language") or ""),
            "title": str(payload.get("release") or ""),
        }


class OpenSubtitlesPlugin(Plugin):
    manifest_path = Path(__file__).parent / "solune-plugin.toml"

    async def setup(self, ctx: PluginContext) -> None:
        ctx.register(
            "subtitle.provider",
            "opensubtitles",
            OpenSubtitlesProvider(ctx),
            priority=60,
            label="OpenSubtitles",
            description="搜索并下载 OpenSubtitles 字幕",
        )


plugin = OpenSubtitlesPlugin()
