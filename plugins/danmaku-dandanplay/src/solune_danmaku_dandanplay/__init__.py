"""Dandanplay danmaku provider: episode matching, signed API requests and comment normalization."""

from __future__ import annotations

import base64
import hashlib
import math
import time
from pathlib import Path
from typing import Any

from solune_plugin_sdk import Plugin, PluginContext

USER_AGENT = "Solune/0.1.5 (https://github.com/ThzxxArt/Solune)"


def build_auth_headers(app_id: str, app_secret: str, *, timestamp_ms: int | None = None) -> dict[str, str]:
    """Build dandanplay OpenAPI headers (X-AppId / X-Timestamp / X-Signature)."""

    if not app_id or not app_secret:
        return {}
    stamp = str(int(timestamp_ms if timestamp_ms is not None else time.time() * 1000))
    raw = f"{app_id}{stamp}{app_secret}".encode()
    signature = base64.b64encode(hashlib.sha256(raw).digest()).decode("ascii")
    return {"X-AppId": app_id, "X-Timestamp": stamp, "X-Signature": signature}


def pick_episode(payload: Any, context: dict[str, Any]) -> str | None:
    """Choose the best matching ``episodeId`` from a search/episodes response."""

    if not isinstance(payload, dict):
        return None
    animes = payload.get("animes")
    if not isinstance(animes, list):
        return None
    wanted_titles = {
        str(context.get("title") or "").strip().lower(),
        str(context.get("originalTitle") or "").strip().lower(),
    } - {""}
    groups: list[tuple[int, list[dict[str, Any]]]] = []
    for order, anime in enumerate(animes):
        if not isinstance(anime, dict):
            continue
        episodes = anime.get("episodes")
        if not isinstance(episodes, list):
            continue
        anime_title = str(anime.get("animeTitle") or anime.get("title") or "").strip().lower()
        preferred = (
            0
            if anime_title
            and any(
                anime_title == wanted or wanted in anime_title or anime_title in wanted
                for wanted in wanted_titles
            )
            else 1
        )
        rows = [episode for episode in episodes if isinstance(episode, dict) and episode.get("episodeId")]
        if rows:
            groups.append((preferred, rows))
        _ = order
    if not groups:
        return None
    groups.sort(key=lambda item: item[0])
    candidates = [episode for _rank, rows in groups for episode in rows]
    episode_title = str(context.get("episodeTitle") or "").strip()
    number = context.get("episodeNumber")
    if episode_title:
        for episode in candidates:
            if str(episode.get("episodeTitle") or "").strip() == episode_title:
                return str(episode["episodeId"])
    if isinstance(number, int) and number > 0:
        markers = (
            f"第{number}集",
            f"第 {number} 集",
            f"第{number}话",
            f"第 {number} 话",
            f"E{number:02d}",
            f"EP{number:02d}",
            f"Episode {number}",
            f"[{number:02d}]",
        )
        for episode in candidates:
            title = str(episode.get("episodeTitle") or "")
            if any(marker.lower() in title.lower() for marker in markers):
                return str(episode["episodeId"])
        if number <= len(candidates):
            return str(candidates[number - 1]["episodeId"])
    return str(candidates[0]["episodeId"])


def parse_comments(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    rows = payload.get("comments")
    if not isinstance(rows, list):
        return []
    out: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            when = float(row.get("t") if row.get("t") is not None else row.get("time") or 0)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(when) or when < 0 or when > 24 * 3600:
            continue
        raw_text = row.get("content")
        if not isinstance(raw_text, str):
            raw_text = row.get("text") if isinstance(row.get("text"), str) else ""
        text = raw_text.strip()
        if not text:
            continue
        try:
            color = int(row.get("c") or row.get("color") or 0xFFFFFF)
        except (TypeError, ValueError):
            color = 0xFFFFFF
        color = max(0, min(0xFFFFFF, color))
        try:
            mode = int(row.get("m") if isinstance(row.get("m"), (int, float)) else row.get("mode") or 1)
        except (TypeError, ValueError):
            mode = 1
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
        return str(self.ctx.config.get("base_url") or "https://api.dandanplay.net").rstrip("/")

    def _enabled(self) -> bool:
        return bool(self.ctx.config.get("enabled"))

    def _headers(self) -> dict[str, str]:
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        headers.update(
            build_auth_headers(
                str(self.ctx.config.get("app_id") or ""), str(self.ctx.config.get("app_secret") or "")
            )
        )
        return headers

    async def _find_episode(self, title: str, episode_hint: str, context: dict[str, Any]) -> str | None:
        params = {"anime": title}
        if episode_hint:
            params["episode"] = episode_hint
        response = await self.ctx.http.get(
            f"{self.base_url}/api/v2/search/episodes", params=params, headers=self._headers()
        )
        if response.status_code >= 400:
            self.ctx.logger.warning("dandanplay search rejected", status=response.status_code, anime=title)
            return None
        return pick_episode(response.json(), context)

    async def fetch_comments(self, context: dict[str, Any]) -> list[dict[str, Any]]:
        if not self._enabled():
            return []
        title = str(context.get("title") or "").strip()
        original = str(context.get("originalTitle") or "").strip()
        if not title and not original:
            return []
        episode_title = str(context.get("episodeTitle") or "").strip()
        hint = episode_title
        if not hint:
            number = context.get("episodeNumber")
            if isinstance(number, int) and number > 0:
                hint = str(number)
            elif isinstance(number, str) and number.strip().isdigit():
                hint = number.strip()
        try:
            episode_id = await self._find_episode(title or original, hint, context)
            if episode_id is None and original and original != title:
                episode_id = await self._find_episode(original, hint, context)
            if episode_id is None:
                return []
            response = await self.ctx.http.get(
                f"{self.base_url}/api/v2/comment/{episode_id}",
                params={"withRelated": "true", "chConvert": 1},
                headers=self._headers(),
            )
            if response.status_code >= 400:
                self.ctx.logger.warning(
                    "dandanplay comments rejected",
                    status=response.status_code,
                    episode_id=episode_id,
                )
                return []
            return parse_comments(response.json())
        except Exception as exc:
            self.ctx.logger.warning("dandanplay fetch failed", error=str(exc))
            return []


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
