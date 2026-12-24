"""Bangumi (bgm.tv) metadata provider built on the public v0 API."""

from __future__ import annotations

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

USER_AGENT = "Solune/0.1.1 (https://github.com/ThzxxArt/Solune)"
SUBJECT_TYPE_ANIME = 2


def _year(value: Any) -> int | None:
    text = str(value or "")
    year = text[:4]
    return int(year) if year.isdigit() else None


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
    rating = payload.get("rating") or {}
    name_cn = str(payload.get("name_cn") or "").strip()
    name = str(payload.get("name") or "").strip()
    title = name_cn or name
    if not title:
        return None
    tags = [
        str(tag.get("name")).strip()
        for tag in (payload.get("tags") or [])
        if isinstance(tag, dict) and tag.get("name")
    ]
    rating_score = rating.get("score") if isinstance(rating, dict) else None
    try:
        score = float(rating_score) if rating_score else 0.0
    except (TypeError, ValueError):
        score = 0.0
    return MetadataResult(
        provider="bangumi",
        external_id=str(payload.get("id") or external_id),
        title=title,
        original_title=name if name and name != title else None,
        year=_year(payload.get("date")),
        overview=str(payload.get("summary") or ""),
        poster_url=images.get("large") or images.get("common") or images.get("medium"),
        backdrop_url=images.get("common") or images.get("large"),
        ratings={"bangumi": score} if score > 0 else {},
        tags=tags[:12],
        cast=[],
        extra={
            "bangumi_id": str(payload.get("id") or external_id),
            "bangumi_url": f"https://bgm.tv/subject/{payload.get('id') or external_id}",
        },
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
        except (TypeError, ValueError):
            continue
        if number <= 0 or row.get("type", 0) not in (0, None):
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
        return str(self.ctx.config.get("base_url") or "https://api.bgm.tv").rstrip("/")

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
        try:
            response = await self.ctx.http.post(
                f"{self.base_url}/v0/search/subjects",
                params={"limit": 10, "offset": 0},
                headers=self._headers(),
                json={"keyword": query.title.strip(), "filter": {"type": [SUBJECT_TYPE_ANIME]}},
            )
            if response.status_code >= 400:
                return []
            hits = parse_search_payload(response.json())
        except Exception as exc:
            self.ctx.logger.warning("bangumi search failed", error=str(exc))
            return []
        out: list[MetadataCandidate] = []
        for hit in hits:
            images = hit["images"]
            out.append(
                MetadataCandidate(
                    provider="bangumi",
                    external_id=hit["id"],
                    title=hit["title"],
                    original_title=hit["name"] if hit["name"] != hit["title"] else None,
                    year=_year(hit["date"]),
                    overview=hit["summary"],
                    poster_url=images.get("large") or images.get("common") or images.get("medium"),
                    backdrop_url=images.get("common") or images.get("large"),
                    payload={"type": SUBJECT_TYPE_ANIME},
                )
            )
        return out

    async def fetch(self, candidate: MetadataCandidate) -> MetadataResult | None:
        if not self._enabled() or not candidate.external_id:
            return None
        try:
            response = await self.ctx.http.get(
                f"{self.base_url}/v0/subjects/{candidate.external_id}", headers=self._headers()
            )
            if response.status_code >= 400:
                return None
            result = parse_subject(response.json(), external_id=candidate.external_id)
        except Exception as exc:
            self.ctx.logger.warning("bangumi fetch failed", error=str(exc))
            return None
        if result is None:
            return None
        try:
            episodes_response = await self.ctx.http.get(
                f"{self.base_url}/v0/episodes",
                params={"subject_id": candidate.external_id, "type": 0, "limit": 100, "offset": 0},
                headers=self._headers(),
            )
            if episodes_response.status_code < 400:
                result.episodes = parse_episodes(episodes_response.json())
        except Exception:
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
