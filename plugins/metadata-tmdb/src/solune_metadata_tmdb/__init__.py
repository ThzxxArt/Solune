"""TMDB metadata provider (movies & TV, Chinese metadata by default)."""

from __future__ import annotations

import re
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

API_BASE = "https://api.themoviedb.org/3"
IMAGE_BASE = "https://image.tmdb.org/t/p"
_CACHE_TTL = 7 * 86400
_SUPPORTED_KINDS = {"movie", "series", "variety", "short_drama"}


def _year_of(date_text: str | None) -> int | None:
    if date_text and len(date_text) >= 4 and date_text[:4].isdigit():
        return int(date_text[:4])
    return None


class TmdbProvider:
    name = "tmdb"

    def __init__(self, ctx: PluginContext) -> None:
        self.ctx = ctx

    # -- configuration ---------------------------------------------------------

    @property
    def language(self) -> str:
        return str(self.ctx.config.get("language") or "zh-CN")

    def _auth(self) -> tuple[dict[str, str], dict[str, str]]:
        params: dict[str, str] = {}
        headers: dict[str, str] = {"Accept": "application/json"}
        api_key = str(self.ctx.config.get("api_key") or "").strip()
        token = str(self.ctx.config.get("access_token") or "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        elif api_key:
            params["api_key"] = api_key
        return params, headers

    def _enabled(self) -> bool:
        params, headers = self._auth()
        return bool(params.get("api_key") or headers.get("Authorization"))

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any | None:
        if not self._enabled():
            return None
        auth_params, headers = self._auth()
        query = {**auth_params, **(params or {})}
        try:
            response = await self.ctx.http.get(f"{API_BASE}{path}", params=query, headers=headers)
        except Exception as exc:
            self.ctx.logger.warning("tmdb request failed", path=path, error=str(exc))
            return None
        if response.status_code != 200:
            self.ctx.logger.warning("tmdb request rejected", path=path, status=response.status_code)
            return None
        try:
            return response.json()
        except ValueError:
            return None

    @staticmethod
    def _image(path: str | None, size: str) -> str | None:
        if not path:
            return None
        if path.startswith("http"):
            return path
        return f"{IMAGE_BASE}/{size}{path}"

    # -- provider interface --------------------------------------------------------

    async def search(self, query: MetadataQuery) -> list[MetadataCandidate]:
        if not self._enabled() or query.kind not in _SUPPORTED_KINDS or not query.title:
            return []
        is_tv = query.kind != "movie"
        media = "tv" if is_tv else "movie"
        cache_key = f"tmdb:s:{media}:{self.language}:{query.title}:{query.year or ''}"
        data = await self.ctx.kv.get(cache_key)
        if data is None:
            params: dict[str, Any] = {
                "query": query.title,
                "language": self.language,
                "include_adult": "false",
            }
            if query.year:
                params["first_air_date_year" if is_tv else "year"] = query.year
            data = await self._get(f"/search/{media}", params)
            if data is None:
                return []
            await self.ctx.kv.set(cache_key, data, ttl_seconds=_CACHE_TTL)
        candidates: list[MetadataCandidate] = []
        for result in (data.get("results") or [])[:8]:
            date = result.get("release_date") or result.get("first_air_date") or ""
            candidates.append(
                MetadataCandidate(
                    provider="tmdb",
                    external_id=str(result.get("id") or ""),
                    title=result.get("title") or result.get("name") or "",
                    original_title=result.get("original_title") or result.get("original_name"),
                    year=_year_of(date),
                    overview=result.get("overview") or "",
                    poster_url=self._image(result.get("poster_path"), "w780"),
                    backdrop_url=self._image(result.get("backdrop_path"), "w1280"),
                    score=min(1.0, float(result.get("popularity") or 0) / 100.0),
                    payload={"media_type": media},
                )
            )
        return candidates

    async def fetch(self, candidate: MetadataCandidate) -> MetadataResult | None:
        if not self._enabled() or not candidate.external_id:
            return None
        media = str(candidate.payload.get("media_type") or "movie")
        data = await self._get(
            f"/{media}/{candidate.external_id}",
            {"language": self.language, "append_to_response": "credits,external_ids"},
        )
        if not data:
            return None

        title = data.get("title") or data.get("name") or candidate.title
        original = data.get("original_title") or data.get("original_name")
        date = data.get("release_date") or data.get("first_air_date") or ""
        genres = [g.get("name") for g in (data.get("genres") or []) if g.get("name")]
        countries: list[str] = []
        for country in data.get("production_countries") or []:
            name = country.get("name") or country.get("iso_3166_1")
            if name:
                countries.append(str(name))
        if not countries:
            countries = [str(code) for code in (data.get("origin_country") or []) if code]

        cast: list[dict[str, str]] = []
        credits = data.get("credits") or {}
        for member in (credits.get("cast") or [])[:15]:
            if member.get("name"):
                cast.append(
                    {
                        "name": str(member["name"]),
                        "role": "actor",
                        "character": str(member.get("character") or ""),
                    }
                )
        for member in credits.get("crew") or []:
            job = member.get("job")
            if job in {"Director", "Writer", "Screenplay"} and member.get("name"):
                role = "director" if job == "Director" else "writer"
                if not any(c["name"] == member["name"] and c["role"] == role for c in cast):
                    cast.append({"name": str(member["name"]), "role": role, "character": ""})

        episodes: list[EpisodeInfo] = []
        if media == "tv":
            seasons = data.get("seasons") or []
            if 0 < len(seasons) <= 12:
                for season in seasons:
                    season_number = season.get("season_number")
                    if season_number is None:
                        continue
                    season_data = await self._get(
                        f"/tv/{candidate.external_id}/season/{season_number}", {"language": self.language}
                    )
                    for episode in (season_data or {}).get("episodes") or []:
                        number = episode.get("episode_number")
                        if number is None:
                            continue
                        episodes.append(
                            EpisodeInfo(
                                season_number=int(season_number),
                                episode_number=int(number),
                                title=str(episode.get("name") or ""),
                                overview=str(episode.get("overview") or ""),
                                air_date=episode.get("air_date") or None,
                                still_url=self._image(episode.get("still_path"), "w780"),
                            )
                        )

        external_ids = {
            key: str(value)
            for key, value in (data.get("external_ids") or {}).items()
            if value and key in {"imdb_id", "tvdb_id"}
        }
        ratings: dict[str, float] = {}
        if data.get("vote_average"):
            ratings["tmdb"] = round(float(data["vote_average"]), 1)
        runtime: int | None = None
        if media == "movie":
            runtime = data.get("runtime")
        else:
            run_times = data.get("episode_run_time") or []
            runtime = run_times[0] if run_times else None

        return MetadataResult(
            provider="tmdb",
            external_id=str(candidate.external_id),
            title=str(title),
            original_title=original,
            year=_year_of(date),
            overview=str(data.get("overview") or ""),
            poster_url=self._image(data.get("poster_path"), "w780"),
            backdrop_url=self._image(data.get("backdrop_path"), "w1280"),
            ratings=ratings,
            genres=genres,
            countries=countries,
            premiere_date=date or None,
            runtime_ms=int(runtime) * 60_000 if runtime else None,
            cast=cast,
            episodes=episodes,
            extra={"external_ids": external_ids} if external_ids else {},
        )


class TmdbPlugin(Plugin):
    manifest_path = Path(__file__).parent / "solune-plugin.toml"

    async def setup(self, ctx: PluginContext) -> None:
        ctx.register(
            "metadata.provider",
            "tmdb",
            TmdbProvider(ctx),
            priority=80,
            kinds=["movie", "series", "variety", "short_drama"],
            languages=["zh-CN", "zh-TW", "en-US", "*"],
        )


plugin = TmdbPlugin()

_ = re
