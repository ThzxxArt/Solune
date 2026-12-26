"""Bangumi (bgm.tv) metadata provider built on the public v0 API."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from solune_plugin_sdk import (
    EpisodeInfo,
    MetadataCandidate,
    MetadataQuery,
    MetadataResult,
    Plugin,
    PluginContext,
)

USER_AGENT = "Solune/0.1.19 (https://github.com/ThzxxArt/Solune)"
SUBJECT_TYPE_ANIME = 2
SUBJECT_TYPE_LIVE_ACTION = 6
SUBJECT_TYPES_BY_KIND = {
    "movie": [SUBJECT_TYPE_ANIME, SUBJECT_TYPE_LIVE_ACTION],
    "series": [SUBJECT_TYPE_ANIME, SUBJECT_TYPE_LIVE_ACTION],
    "variety": [SUBJECT_TYPE_ANIME, SUBJECT_TYPE_LIVE_ACTION],
    "short_drama": [SUBJECT_TYPE_ANIME, SUBJECT_TYPE_LIVE_ACTION],
}
EPISODE_PAGE_SIZE = 100
MAX_EPISODE_PAGES = 20
SEARCH_CACHE_TTL = 7 * 86400
SUBJECT_CACHE_TTL = 7 * 86400


def _year(value: Any) -> int | None:
    text = str(value or "").strip()[:4]
    if not text.isdigit():
        return None
    year = int(text)
    return year if 1800 <= year <= 2200 else None


def parse_search_payload(payload: Any) -> list[dict[str, Any]]:
    """Return normalized search hits from a ``/v0/search/subjects`` response."""

    if not isinstance(payload, dict):
        return []
    raw_items = payload.get("data")
    if not isinstance(raw_items, list):
        raw_items = payload.get("list") if isinstance(payload.get("list"), list) else []
    hits: list[dict[str, Any]] = []
    for item in raw_items:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        images = item.get("images") or {}
        name = str(item.get("name_cn") or item.get("name") or "").strip()
        if not name:
            continue
        hits.append(
            {
                "id": str(item.get("id")),
                "title": name,
                "name": str(item.get("name") or ""),
                "date": str(item.get("date") or item.get("air_date") or ""),
                "summary": str(item.get("summary") or ""),
                "images": images if isinstance(images, dict) else {},
            }
        )
    return hits


def parse_subject(payload: Any, *, external_id: str) -> MetadataResult | None:
    if not isinstance(payload, dict) or not payload.get("id"):
        return None
    images = payload.get("images") or {}
    if not isinstance(images, dict):
        images = {}
    rating = payload.get("rating") or {}
    name_cn = str(payload.get("name_cn") or "").strip()
    name = str(payload.get("name") or "").strip()
    title = name_cn or name
    if not title:
        return None
    raw_tags = payload.get("tags")
    tags = [
        str(tag.get("name")).strip()
        for tag in (raw_tags if isinstance(raw_tags, list) else [])
        if isinstance(tag, dict) and tag.get("name")
    ]
    rating_score = rating.get("score") if isinstance(rating, dict) else None
    try:
        score = float(rating_score) if rating_score else 0.0
    except (TypeError, ValueError, OverflowError):
        score = 0.0
    if not math.isfinite(score) or score <= 0:
        score = 0.0
    score = min(10.0, score)
    date = str(payload.get("date") or "").strip()
    extra: dict[str, Any] = {
        "bangumi_id": str(payload.get("id") or external_id),
        "bangumi_url": f"https://bgm.tv/subject/{payload.get('id') or external_id}",
    }
    for raw_key in ("eps", "total_episodes"):
        try:
            episode_count = int(payload.get(raw_key) or 0)
        except (TypeError, ValueError):
            episode_count = 0
        if episode_count > 0:
            extra["episodeCount"] = episode_count
            break
    return MetadataResult(
        provider="bangumi",
        external_id=str(payload.get("id") or external_id),
        title=title,
        original_title=name if name and name != title else None,
        year=_year(date),
        overview=str(payload.get("summary") or ""),
        poster_url=images.get("large") or images.get("common") or images.get("medium"),
        backdrop_url=images.get("common") or images.get("large"),
        ratings={"bangumi": score} if score > 0 else {},
        tags=tags[:12],
        cast=[],
        premiere_date=date[:10] if len(date) >= 10 and date[:4].isdigit() else None,
        extra=extra,
    )


def parse_episodes(payload: Any, *, season_number: int = 1) -> list[EpisodeInfo]:
    if not isinstance(payload, dict):
        return []
    rows = payload.get("data")
    if not isinstance(rows, list):
        return []
    episodes: list[EpisodeInfo] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            number = int(row.get("ep") or row.get("sort") or 0)
            kind = int(row.get("type") if row.get("type") is not None else 0)
        except (TypeError, ValueError):
            continue
        if number <= 0 or kind != 0:
            continue
        episodes.append(
            EpisodeInfo(
                season_number=season_number,
                episode_number=number,
                title=str(row.get("name_cn") or row.get("name") or f"第 {number} 集"),
                overview=str(row.get("desc") or ""),
                air_date=(str(row.get("airdate") or "")[:10] or None),
            )
        )
    episodes.sort(key=lambda item: item.episode_number)
    return episodes


class BangumiProvider:
    name = "bangumi"

    def __init__(self, ctx: PluginContext) -> None:
        self.ctx = ctx

    @property
    def base_url(self) -> str:
        return str(self.ctx.config.get("base_url") or "https://api.bgm.tv").strip().rstrip("/") or (
            "https://api.bgm.tv"
        )

    def _enabled(self) -> bool:
        return bool(self.ctx.config.get("enabled"))

    def _headers(self) -> dict[str, str]:
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        token = str(self.ctx.config.get("access_token") or "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    async def search(self, query: MetadataQuery) -> list[MetadataCandidate]:
        if not self._enabled() or not query.title.strip():
            return []
        title = query.title.strip()
        subject_type = SUBJECT_TYPES_BY_KIND.get(query.kind, SUBJECT_TYPE_ANIME)
        cache_key = f"bangumi:search:{self.base_url}:{query.kind}:{title}"
        raw_hits = await self.ctx.kv.get(cache_key)
        if not isinstance(raw_hits, list):
            try:
                response = await self.ctx.http.post(
                    f"{self.base_url}/v0/search/subjects",
                    params={"limit": 10, "offset": 0},
                    headers=self._headers(),
                    json={"keyword": title, "filter": {"type": subject_type}},
                )
                if response.status_code >= 400:
                    return []
                raw_hits = parse_search_payload(response.json())
            except Exception as exc:
                self.ctx.logger.warning("bangumi search failed", error=str(exc))
                return []
            await self.ctx.kv.set(cache_key, raw_hits, ttl_seconds=SEARCH_CACHE_TTL)
        out: list[MetadataCandidate] = []
        for hit in raw_hits:
            if not isinstance(hit, dict) or not hit.get("id"):
                continue
            images = hit.get("images") if isinstance(hit.get("images"), dict) else {}
            title_text = str(hit.get("title") or "")
            original = str(hit.get("name") or "")
            out.append(
                MetadataCandidate(
                    provider="bangumi",
                    external_id=str(hit["id"]),
                    title=title_text,
                    original_title=original if original and original != title_text else None,
                    year=_year(hit.get("date")),
                    overview=str(hit.get("summary") or ""),
                    poster_url=images.get("large") or images.get("common") or images.get("medium"),
                    backdrop_url=images.get("common") or images.get("large"),
                    payload={"type": SUBJECT_TYPE_ANIME},
                )
            )
        return out

    async def _fetch_episodes(self, external_id: str) -> list[EpisodeInfo]:
        episodes: list[EpisodeInfo] = []
        seen: set[tuple[int, int]] = set()
        for page in range(MAX_EPISODE_PAGES):
            try:
                response = await self.ctx.http.get(
                    f"{self.base_url}/v0/episodes",
                    params={
                        "subject_id": external_id,
                        "type": 0,
                        "limit": EPISODE_PAGE_SIZE,
                        "offset": page * EPISODE_PAGE_SIZE,
                    },
                    headers=self._headers(),
                )
                if response.status_code >= 400:
                    break
                payload = response.json()
            except Exception as exc:
                # Keep episodes fetched from earlier pages when a later page fails/times out.
                self.ctx.logger.warning(
                    "bangumi episodes page failed", id=external_id, page=page, error=str(exc)
                )
                break
            rows = payload.get("data") if isinstance(payload, dict) else None
            batch = [row for row in (rows if isinstance(rows, list) else []) if isinstance(row, dict)]
            for episode in parse_episodes({"data": batch}):
                key = (episode.season_number, episode.episode_number)
                if key not in seen:
                    seen.add(key)
                    episodes.append(episode)
            if len(batch) < EPISODE_PAGE_SIZE:
                break
        episodes.sort(key=lambda item: (item.season_number, item.episode_number))
        return episodes

    async def fetch(self, candidate: MetadataCandidate) -> MetadataResult | None:
        if not self._enabled() or not candidate.external_id:
            return None
        cache_key = f"bangumi:subject:{self.base_url}:{candidate.external_id}"
        cached = await self.ctx.kv.get(cache_key)
        payload: Any = cached if isinstance(cached, dict) else None
        result = parse_subject(payload, external_id=candidate.external_id) if payload is not None else None
        if result is None:
            try:
                response = await self.ctx.http.get(
                    f"{self.base_url}/v0/subjects/{candidate.external_id}", headers=self._headers()
                )
                if response.status_code >= 400:
                    return None
                payload = response.json()
                result = parse_subject(payload, external_id=candidate.external_id)
            except Exception as exc:
                self.ctx.logger.warning("bangumi fetch failed", error=str(exc))
                return None
            if result is None:
                return None
            await self.ctx.kv.set(cache_key, payload, ttl_seconds=SUBJECT_CACHE_TTL)
        try:
            result.episodes = await self._fetch_episodes(candidate.external_id)
        except Exception as exc:
            self.ctx.logger.warning("bangumi episodes failed", id=candidate.external_id, error=str(exc))
            result.episodes = []
        return result


class BangumiPlugin(Plugin):
    manifest_path = Path(__file__).parent / "solune-plugin.toml"

    async def setup(self, ctx: PluginContext) -> None:
        ctx.register(
            "metadata.provider",
            "bangumi",
            BangumiProvider(ctx),
            priority=75,
            kinds=["movie", "series", "variety", "short_drama"],
            languages=["*"],
        )


plugin = BangumiPlugin()
