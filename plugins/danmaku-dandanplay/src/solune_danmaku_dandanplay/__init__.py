"""Dandanplay danmaku provider: authenticated episode matching and comment normalization."""

from __future__ import annotations

import base64
import hashlib
import math
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from solune_plugin_sdk import Plugin, PluginContext

USER_AGENT = "Solune/0.1.18 (https://github.com/ThzxxArt/Solune)"
_API_BASE = "/api/v2"


def build_auth_headers(
    app_id: str, app_secret: str, *, path: str = "/", timestamp_s: int | None = None
) -> dict[str, str]:
    """Build dandanplay OpenAPI headers (X-AppId / X-Timestamp / X-Signature).

    ``X-Timestamp`` is Unix **seconds** and the signature covers the request path (without query):
    ``base64(sha256(AppId + Timestamp + Path + AppSecret))``.
    """

    if not app_id or not app_secret:
        return {}
    stamp = str(int(timestamp_s if timestamp_s is not None else time.time()))
    normalized_path = path if path.startswith("/") else "/" + path
    raw = f"{app_id}{stamp}{normalized_path}{app_secret}".encode()
    signature = base64.b64encode(hashlib.sha256(raw).digest()).decode("ascii")
    return {"X-AppId": app_id, "X-Timestamp": stamp, "X-Signature": signature}


def _normalized_title(value: Any) -> str:
    text = str(value or "").strip().lower()
    return re.sub(r"[\s\W_]+", "", text, flags=re.UNICODE)


def _episode_number(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        number = int(value.strip())
        return number if number > 0 else None
    return None


def _episode_markers(number: int) -> tuple[re.Pattern[str], ...]:
    return (
        re.compile(rf"第\s*0*{number}\s*[集话期]", re.IGNORECASE),
        re.compile(rf"(?<![A-Za-z0-9])E(?:P)?\s*0*{number}(?![0-9])", re.IGNORECASE),
        re.compile(rf"Episode\s*0*{number}(?![0-9])", re.IGNORECASE),
        re.compile(rf"\[0*{number}(?:v\d+)?\]", re.IGNORECASE),
    )


def pick_episode(payload: Any, context: dict[str, Any]) -> str | None:
    """Choose the best matching ``episodeId`` from a search/episodes response."""

    if not isinstance(payload, dict):
        return None
    animes = payload.get("animes")
    if not isinstance(animes, list):
        return None
    wanted_titles = {
        _normalized_title(value)
        for value in (context.get("title"), context.get("originalTitle"))
        if _normalized_title(value)
    }
    groups: list[tuple[int, list[dict[str, Any]]]] = []
    for anime in animes:
        if not isinstance(anime, dict):
            continue
        episodes = anime.get("episodes")
        if not isinstance(episodes, list):
            continue
        anime_title = _normalized_title(anime.get("animeTitle") or anime.get("title"))
        if anime_title and wanted_titles:
            matched = any(
                anime_title == wanted or wanted in anime_title or anime_title in wanted
                for wanted in wanted_titles
            )
            if not matched:
                continue
            preferred = 0
        else:
            preferred = 1 if not anime_title else 0
        rows = [episode for episode in episodes if isinstance(episode, dict) and episode.get("episodeId")]
        if rows:
            groups.append((preferred, rows))
    if not groups:
        return None
    groups.sort(key=lambda item: item[0])
    candidates = [episode for _rank, rows in groups for episode in rows]
    episode_title = _normalized_title(context.get("episodeTitle"))
    if episode_title:
        for episode in candidates:
            if _normalized_title(episode.get("episodeTitle")) == episode_title:
                return str(episode["episodeId"])
    number = _episode_number(context.get("episodeNumber"))
    if number is not None:
        markers = _episode_markers(number)
        for episode in candidates:
            title = str(episode.get("episodeTitle") or "")
            if any(marker.search(title) for marker in markers):
                return str(episode["episodeId"])
        for episode in candidates:
            explicit = _episode_number(episode.get("episodeNumber"))
            if explicit == number:
                return str(episode["episodeId"])
        if 1 <= number <= len(candidates):
            # Prefer the best-priority anime group so an ambiguous cross-title result can never
            # silently return an episode from another work by positional index.
            best_rows = groups[0][1]
            if 1 <= number <= len(best_rows) and best_rows[number - 1].get("episodeId"):
                return str(best_rows[number - 1]["episodeId"])
            return None
        return None
    if len(candidates) == 1:
        return str(candidates[0]["episodeId"])
    return None


def _parse_color(value: Any) -> int:
    if isinstance(value, bool):
        return 0xFFFFFF
    if isinstance(value, str):
        try:
            raw = value.strip()
            prefixed = raw.startswith("#")
            text = raw.lstrip("#")
            if prefixed and len(text) == 3 and all(c in "0123456789abcdefABCDEF" for c in text):
                text = "".join(c * 2 for c in text)
            hex_mode = prefixed or text.lower().startswith("0x") or any(c.isalpha() for c in text)
            number = int(text, 16) if hex_mode else int(text)
        except (ValueError, OverflowError):
            number = 0xFFFFFF
    else:
        try:
            if isinstance(value, float) and not math.isfinite(value):
                return 0xFFFFFF
            number = int(value or 0)
        except (TypeError, ValueError, OverflowError):
            number = 0xFFFFFF
    return max(0, min(0xFFFFFF, number))


def parse_comments(payload: Any) -> list[dict[str, Any]]:
    """Normalize Dandanplay comments.

    Current API rows use ``{"p": "time,mode,color,userId", "m": "text"}``; legacy/test
    rows with explicit ``t/time``, ``c/color`` and ``content/text`` are still accepted.
    """

    if not isinstance(payload, dict):
        return []
    rows = payload.get("comments")
    if not isinstance(rows, list):
        return []
    out: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        when: float | None = None
        mode = 1
        color = 0xFFFFFF
        raw_text: Any = None
        packed = row.get("p")
        had_packed = isinstance(packed, str) and bool(packed.strip())
        if had_packed:
            parts = packed.split(",")
            if len(parts) >= 3:
                try:
                    when = float(parts[0])
                except (TypeError, ValueError, OverflowError):
                    when = None
                try:
                    mode_value = float(parts[1])
                    mode = int(mode_value) if math.isfinite(mode_value) else 1
                except (TypeError, ValueError, OverflowError):
                    mode = 1
                color = _parse_color(parts[2])
                raw_text = row.get("m") if isinstance(row.get("m"), str) else None
        if when is None:
            if had_packed:
                # A malformed current-format ``p`` row must be dropped, never treated as time 0.
                continue
            try:
                when = float(row.get("t") if row.get("t") is not None else row.get("time") or 0)
            except (TypeError, ValueError, OverflowError):
                continue
            raw_mode = row.get("m") if isinstance(row.get("m"), (int, float)) else row.get("mode")
            try:
                if isinstance(raw_mode, float) and not math.isfinite(raw_mode):
                    raise ValueError("non-finite mode")
                mode = int(raw_mode if raw_mode is not None else 1)
            except (TypeError, ValueError, OverflowError):
                mode = 1
            color = _parse_color(row.get("c") if row.get("c") is not None else row.get("color", 0xFFFFFF))
            if isinstance(row.get("content"), str):
                raw_text = row.get("content")
            elif isinstance(row.get("text"), str):
                raw_text = row.get("text")
            elif isinstance(row.get("m"), str):
                raw_text = row.get("m")
        if when is None or not math.isfinite(when) or when < 0 or when > 24 * 3600:
            continue
        text = str(raw_text or "").strip()
        if not text:
            continue
        if mode < 1 or mode > 6:
            mode = 1
        out.append({"time": when, "mode": mode, "color": color, "text": text[:300]})
    return out


class DandanplayProvider:
    name = "dandanplay"

    def __init__(self, ctx: PluginContext) -> None:
        self.ctx = ctx

    @property
    def base_url(self) -> str:
        return (
            str(self.ctx.config.get("base_url") or "https://api.dandanplay.net").strip().rstrip("/")
            or "https://api.dandanplay.net"
        )

    def _enabled(self) -> bool:
        return bool(self.ctx.config.get("enabled"))

    def _app_id(self) -> str:
        return str(self.ctx.config.get("app_id") or "").strip()

    def _app_secret(self) -> str:
        return str(self.ctx.config.get("app_secret") or "").strip()

    def _ready(self) -> bool:
        return self._enabled() and bool(self._app_id() and self._app_secret())

    def _headers(self, url: str) -> dict[str, str]:
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        path = urlparse(url).path or "/"
        headers.update(build_auth_headers(self._app_id(), self._app_secret(), path=path))
        return headers

    async def _find_episode(self, title: str, episode_hint: str, context: dict[str, Any]) -> str | None:
        url = f"{self.base_url}{_API_BASE}/search/episodes"
        params = {"anime": title}
        if episode_hint:
            params["episode"] = episode_hint
        response = await self.ctx.http.get(url, params=params, headers=self._headers(url))
        if response.status_code >= 400:
            self.ctx.logger.warning("dandanplay search rejected", status=response.status_code, anime=title)
            if response.status_code in {401, 403, 429} or response.status_code >= 500:
                raise RuntimeError(f"dandanplay 搜索失败（HTTP {response.status_code}）")
            return None
        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError("dandanplay 搜索返回了无效 JSON") from exc
        return pick_episode(payload, context)

    async def fetch_comments(self, context: dict[str, Any]) -> list[dict[str, Any]]:
        if not self._enabled():
            return []
        if not self._ready():
            self.ctx.logger.warning("dandanplay is enabled but AppId/AppSecret is missing")
            return []
        title = str(context.get("title") or "").strip()
        original = str(context.get("originalTitle") or "").strip()
        if not title and not original:
            return []
        hint = ""
        number = _episode_number(context.get("episodeNumber"))
        if number is not None:
            hint = str(number)
        try:
            episode_id = await self._find_episode(title or original, hint, context)
            if episode_id is None and title and original and original != title:
                episode_id = await self._find_episode(original, hint, context)
            if episode_id is None:
                return []
            url = f"{self.base_url}{_API_BASE}/comment/{episode_id}"
            response = await self.ctx.http.get(
                url,
                params={"withRelated": "true", "chConvert": 1},
                headers=self._headers(url),
            )
            if response.status_code >= 400:
                self.ctx.logger.warning(
                    "dandanplay comments rejected",
                    status=response.status_code,
                    episode_id=episode_id,
                )
                if response.status_code in {401, 403, 429} or response.status_code >= 500:
                    raise RuntimeError(f"dandanplay 弹幕获取失败（HTTP {response.status_code}）")
                return []
            try:
                payload = response.json()
            except ValueError as exc:
                raise RuntimeError("dandanplay 弹幕返回了无效 JSON") from exc
            return parse_comments(payload)
        except RuntimeError as exc:
            self.ctx.logger.warning("dandanplay fetch failed", error=str(exc))
            raise
        except Exception as exc:
            # Propagate transient failures so the kernel preserves its last-known-good snapshot
            # instead of caching an empty comment list as a successful response.
            self.ctx.logger.warning("dandanplay fetch failed", error=str(exc))
            raise RuntimeError(f"dandanplay 请求失败：{exc}") from exc


class DandanplayPlugin(Plugin):
    manifest_path = Path(__file__).parent / "solune-plugin.toml"

    async def setup(self, ctx: PluginContext) -> None:
        ctx.register(
            "danmaku.provider",
            "dandanplay",
            DandanplayProvider(ctx),
            priority=60,
            label="弹弹play",
            description="匹配弹弹play 弹幕库并拉取弹幕",
        )


plugin = DandanplayPlugin()
