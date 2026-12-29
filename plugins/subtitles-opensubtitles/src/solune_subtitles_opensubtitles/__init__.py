"""OpenSubtitles.com subtitle provider (search + download)."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from solune_plugin_sdk import Plugin, PluginContext

USER_AGENT = "Solune v0.1.25"
MAX_SUBTITLE_BYTES = 2 * 1024 * 1024
_LANGUAGE_ALIASES = {
    "zh": "zh-cn",
    "zh-hans": "zh-cn",
    "zh-cn": "zh-cn",
    "zh_cn": "zh-cn",
    "chs": "zh-cn",
    "zh-hant": "zh-tw",
    "zh-tw": "zh-tw",
    "zh_tw": "zh-tw",
    "cht": "zh-tw",
}


def _normalize_language(value: Any, fallback: str = "zh-cn,en") -> str:
    raw = str(value or "").strip() or fallback
    languages: list[str] = []
    for part in raw.split(","):
        code = part.strip().lower()
        if not code:
            continue
        code = _LANGUAGE_ALIASES.get(code, code)
        if code not in languages:
            languages.append(code)
    return ",".join(languages) or "zh-cn,en"


def _numeric_id(value: Any) -> str:
    digits = re.sub(r"\D", "", str(value or ""))
    return digits.lstrip("0")


def _positive_int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def normalize_search(payload: Any, context: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    rows = payload.get("data")
    if not isinstance(rows, list):
        return []
    context_title = str(context.get("title") or "")
    out: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        attributes = row.get("attributes") or {}
        if not isinstance(attributes, dict):
            continue
        files = attributes.get("files") or []
        if not isinstance(files, list):
            continue
        features = attributes.get("feature_details") or {}
        title = ""
        if isinstance(features, dict):
            title = str(features.get("title") or features.get("movie_name") or "")
        language = str(attributes.get("language") or "")
        release = str(attributes.get("release") or "")
        try:
            downloads = int(attributes.get("download_count") or 0)
        except (TypeError, ValueError, OverflowError):
            downloads = 0
        for file_row in files:
            if not isinstance(file_row, dict):
                continue
            file_id = file_row.get("file_id")
            if not file_id:
                continue
            file_name = str(file_row.get("file_name") or "")
            out.append(
                {
                    "id": str(file_id),
                    "title": title or context_title,
                    "language": language,
                    "release": release or file_name,
                    "format": file_name.rsplit(".", 1)[-1].lower() if "." in file_name else "",
                    "downloads": downloads,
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
        return (
            str(self.ctx.config.get("base_url") or "https://api.opensubtitles.com/api/v1").strip().rstrip("/")
            or "https://api.opensubtitles.com/api/v1"
        )

    def _headers(self) -> dict[str, str]:
        return {
            "Api-Key": str(self.ctx.config.get("api_key") or "").strip(),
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
        languages = _normalize_language(
            context.get("language") or self.ctx.config.get("languages"), "zh-cn,en"
        )
        params: dict[str, Any] = {"languages": languages}
        episode = _positive_int(context.get("episodeNumber"))
        season = (
            _positive_int(context.get("seasonNumber")) if context.get("seasonNumber") is not None else None
        )
        imdb_id = _numeric_id(context.get("imdbId"))
        tmdb_id = _numeric_id(context.get("tmdbId"))
        used_id = False
        if episode is not None:
            params["type"] = "episode"
            params["episode_number"] = episode
            if season is not None:
                params["season_number"] = season
            if imdb_id:
                params["parent_imdb_id"] = imdb_id
                used_id = True
            elif tmdb_id:
                params["parent_tmdb_id"] = tmdb_id
                used_id = True
        else:
            if imdb_id:
                params["imdb_id"] = imdb_id
                used_id = True
            elif tmdb_id:
                params["tmdb_id"] = tmdb_id
                used_id = True
            year = _positive_int(context.get("year"))
            if year is not None:
                params["year"] = year
        if not used_id:
            params["query"] = query
        try:
            response = await self.ctx.http.get(
                f"{self.base_url}/subtitles", params=params, headers=self._headers()
            )
            if response.status_code != 200:
                return []
            return normalize_search(response.json(), context)
        except Exception as exc:
            self.ctx.logger.warning("opensubtitles search failed", error=str(exc))
            return []

    def _download_headers(self, jwt: str = "") -> dict[str, str]:
        headers = {**self._headers(), "Content-Type": "application/json"}
        if jwt:
            headers["Authorization"] = f"Bearer {jwt}"
        return headers

    def _jwt_cache_key(self, username: str, password: str) -> str:
        scope = "\x00".join(
            [
                self.base_url,
                str(self.ctx.config.get("api_key") or "").strip(),
                username,
                password,
            ]
        )
        digest = hashlib.sha256(scope.encode("utf-8")).hexdigest()[:24]
        return f"opensubtitles:jwt:{digest}"

    async def _login_jwt(self, *, force: bool = False) -> str:
        username = str(self.ctx.config.get("username") or "").strip()
        password = str(self.ctx.config.get("password") or "").strip()
        if not username or not password:
            return ""
        cache_key = self._jwt_cache_key(username, password)
        if not force:
            cached = await self.ctx.kv.get(cache_key)
            if isinstance(cached, str) and cached:
                return cached
        response = await self.ctx.http.post(
            f"{self.base_url}/login",
            headers={**self._headers(), "Content-Type": "application/json"},
            json={"username": username, "password": password},
        )
        if response.status_code != 200:
            raise RuntimeError(f"OpenSubtitles 登录失败（HTTP {response.status_code}）")
        try:
            data = response.json()
        except ValueError as exc:
            raise RuntimeError("OpenSubtitles 登录返回了无效 JSON") from exc
        token = str(data.get("token") or "").strip() if isinstance(data, dict) else ""
        if not token:
            raise RuntimeError("OpenSubtitles 登录未返回令牌")
        await self.ctx.kv.set(cache_key, token, ttl_seconds=12 * 3600)
        return token

    async def download(self, result_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self._ready():
            raise RuntimeError("OpenSubtitles 未启用或未配置 API Key")
        file_id_raw = payload.get("file_id") or result_id
        try:
            file_id = int(file_id_raw)
        except (TypeError, ValueError, OverflowError):
            raise RuntimeError("无效的 OpenSubtitles 文件 ID") from None
        jwt = await self._login_jwt()
        response = await self.ctx.http.post(
            f"{self.base_url}/download",
            headers=self._download_headers(jwt),
            json={"file_id": file_id},
        )
        if response.status_code == 401 and jwt:
            # Cached user JWT expired/revoked: log in again once and replay the download.
            jwt = await self._login_jwt(force=True)
            response = await self.ctx.http.post(
                f"{self.base_url}/download",
                headers=self._download_headers(jwt),
                json={"file_id": file_id},
            )
        if response.status_code != 200:
            raise RuntimeError(f"OpenSubtitles 下载被拒绝（HTTP {response.status_code}）")
        data = response.json()
        link = data.get("link") if isinstance(data, dict) else None
        if not link:
            raise RuntimeError("OpenSubtitles 未返回下载地址")
        download_url = urljoin(self.base_url + "/", str(link))
        file_response = await self.ctx.http.get(download_url, headers={"User-Agent": USER_AGENT})
        if file_response.status_code != 200:
            raise RuntimeError("OpenSubtitles 字幕文件下载失败")
        content = file_response.content
        size = len(content) if isinstance(content, bytes) else len(str(content).encode("utf-8"))
        if size > MAX_SUBTITLE_BYTES:
            raise RuntimeError("OpenSubtitles 字幕文件超过 2 MiB 大小限制")
        return {
            "content": content,
            "filename": str(
                (data.get("file_name") if isinstance(data, dict) else None)
                or payload.get("file_name")
                or f"opensubtitles_{file_id}.srt"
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
