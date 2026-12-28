"""TMDB metadata provider (movies & TV, Chinese metadata by default).

Enriches items with cast/crew (including profile avatars), multilingual logos, season
posters/overviews, keywords, networks, production companies, homepage/tagline/status,
TMDB/IMDb/TVDB external IDs and a mapped age rating (content ratings).
"""

from __future__ import annotations

import asyncio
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

API_BASE = "https://api.themoviedb.org/3"
IMAGE_BASE = "https://image.tmdb.org/t/p"
_CACHE_TTL = 7 * 86400
_MAX_EPISODE_SEASONS = 12
_SUPPORTED_KINDS = {"movie", "series", "variety", "short_drama"}

_AGE_RATINGS = {
    "G": 0,
    "TV-G": 0,
    "TV-Y": 0,
    "TV-Y7": 0,
    "PG": 6,
    "TV-PG": 6,
    "PG-13": 12,
    "TV-14": 12,
    "12": 12,
    "12A": 12,
    "15": 16,
    "16": 16,
    "R": 18,
    "TV-MA": 18,
    "NC-17": 18,
    "18": 18,
}
_CREW_ROLES = {
    "Director": "director",
    "Screenplay": "writer",
    "Writer": "writer",
    "Story": "writer",
    "Producer": "producer",
    "Executive Producer": "producer",
    "Original Music Composer": "composer",
    "Director of Photography": "cinematographer",
}


def _year_of(date_text: Any) -> int | None:
    text = str(date_text or "").strip()
    if len(text) >= 4 and text[:4].isdigit():
        year = int(text[:4])
        return year if 1800 <= year <= 2200 else None
    return None


def _to_int(value: Any) -> int | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def map_age_rating(data: dict[str, Any]) -> int | None:
    """Map TMDB content/release ratings to a Chinese-style age hint (0/6/12/16/18)."""

    content = data.get("content_ratings")
    results = content.get("results") if isinstance(content, dict) else None
    ordered = (
        sorted(
            (entry for entry in results if isinstance(entry, dict)),
            key=lambda entry: (
                0
                if str(entry.get("iso_3166_1") or "") in {"CN", "HK", "TW"}
                else 1
                if str(entry.get("iso_3166_1") or "") == "US"
                else 2
            ),
        )
        if isinstance(results, list)
        else []
    )
    for entry in ordered:
        rating = str(entry.get("rating") or "").strip().upper()
        if rating in _AGE_RATINGS:
            return _AGE_RATINGS[rating]
    # Movies expose certification through /release_dates rather than content_ratings.
    release_dates = data.get("release_dates") if isinstance(data.get("release_dates"), dict) else {}
    date_rows = release_dates.get("results")
    if not isinstance(date_rows, list):
        return None
    ranked = sorted(
        (entry for entry in date_rows if isinstance(entry, dict)),
        key=lambda entry: (
            0
            if str(entry.get("iso_3166_1") or "") in {"CN", "HK", "TW"}
            else 1
            if str(entry.get("iso_3166_1") or "") == "US"
            else 2
        ),
    )
    for entry in ranked:
        rows = entry.get("release_dates")
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            rating = str(row.get("certification") or "").strip().upper()
            if rating in _AGE_RATINGS:
                return _AGE_RATINGS[rating]
    return None


class TmdbProvider:
    name = "tmdb"

    def __init__(self, ctx: PluginContext) -> None:
        self.ctx = ctx

    # -- configuration ---------------------------------------------------------

    @property
    def language(self) -> str:
        return str(self.ctx.config.get("language") or "zh-CN").strip() or "zh-CN"

    @property
    def base_url(self) -> str:
        return str(self.ctx.config.get("base_url") or API_BASE).strip().rstrip("/") or API_BASE

    @property
    def image_base_url(self) -> str:
        return str(self.ctx.config.get("image_base_url") or IMAGE_BASE).strip().rstrip("/") or IMAGE_BASE

    @property
    def language_code(self) -> str:
        return self.language.split("-")[0].lower()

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
            response = await self.ctx.http.get(f"{self.base_url}{path}", params=query, headers=headers)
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

    async def _cached_get(self, cache_key: str, path: str, params: dict[str, Any]) -> Any | None:
        cached = await self.ctx.kv.get(cache_key)
        if isinstance(cached, dict):
            return cached
        data = await self._get(path, params)
        if isinstance(data, dict) and data:
            await self.ctx.kv.set(cache_key, data, ttl_seconds=_CACHE_TTL)
        return data

    def _image(self, path: str | None, size: str) -> str | None:
        if not path:
            return None
        if path.startswith("http"):
            return path
        return f"{self.image_base_url}/{size}{path}"

    def _pick_logo(self, logos: list[dict[str, Any]]) -> str | None:
        best: tuple[int, float] | None = None
        best_path: str | None = None
        lang = self.language_code
        for logo in logos:
            if not isinstance(logo, dict) or not logo.get("file_path"):
                continue
            iso = str(logo.get("iso_639_1") or "").lower()
            score = 2 if iso == lang else 1 if iso == "en" else 0
            try:
                vote = float(logo.get("vote_average") or 0)
            except (TypeError, ValueError, OverflowError):
                vote = 0.0
            rank = (score, vote if math.isfinite(vote) else 0.0)
            if best is None or rank > best:
                best = rank
                best_path = str(logo["file_path"])
        return self._image(best_path, "w500")

    # -- provider interface --------------------------------------------------------

    async def search(self, query: MetadataQuery) -> list[MetadataCandidate]:
        title = str(query.title or "").strip()
        if not self._enabled() or query.kind not in _SUPPORTED_KINDS or not title:
            return []
        is_tv = query.kind != "movie"
        media = "tv" if is_tv else "movie"
        cache_key = f"tmdb:s:{media}:{self.base_url}:{self.language}:{title}:{query.year or ''}"
        data = await self.ctx.kv.get(cache_key)
        if data is None:
            params: dict[str, Any] = {
                "query": title,
                "language": self.language,
                "include_adult": "false",
            }
            if query.year:
                params["first_air_date_year" if is_tv else "year"] = query.year
            data = await self._get(f"/search/{media}", params)
            # A slightly wrong local year must not hide an otherwise exact title match; retry once
            # without the year filter when TMDB returns no hits.
            if isinstance(data, dict) and not (data.get("results") or []) and query.year:
                params.pop("first_air_date_year", None)
                params.pop("year", None)
                data = await self._get(f"/search/{media}", params)
            if not isinstance(data, dict):
                return []
            await self.ctx.kv.set(cache_key, data, ttl_seconds=_CACHE_TTL)
        if not isinstance(data, dict):
            return []
        results = data.get("results")
        if not isinstance(results, list):
            return []
        candidates: list[MetadataCandidate] = []
        for result in results[:8]:
            if not isinstance(result, dict) or not result.get("id"):
                continue
            date = str(result.get("release_date") or result.get("first_air_date") or "")
            try:
                popularity = float(result.get("popularity") or 0)
            except (TypeError, ValueError, OverflowError):
                popularity = 0.0
            if not math.isfinite(popularity):
                popularity = 0.0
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
                    score=min(1.0, popularity / 100.0),
                    payload={"media_type": media},
                )
            )
        return candidates

    async def fetch(self, candidate: MetadataCandidate) -> MetadataResult | None:
        if not self._enabled() or not candidate.external_id:
            return None
        media = str(candidate.payload.get("media_type") or "movie")
        if media not in {"movie", "tv"}:
            return None
        detail_key = f"tmdb:d:{self.base_url}:{self.language}:{media}:{candidate.external_id}"
        append = "credits,external_ids,images,keywords,content_ratings"
        if media == "movie":
            append += ",release_dates"
        data = await self._cached_get(
            detail_key,
            f"/{media}/{candidate.external_id}",
            {
                "language": self.language,
                "append_to_response": append,
                "include_image_language": f"{self.language_code},en,null",
            },
        )
        if not isinstance(data, dict) or not data:
            return None

        title = data.get("title") or data.get("name") or candidate.title
        original = data.get("original_title") or data.get("original_name")
        date = str(data.get("release_date") or data.get("first_air_date") or "")
        genres = [str(g["name"]) for g in (data.get("genres") or []) if isinstance(g, dict) and g.get("name")]
        countries: list[str] = []
        for country in data.get("production_countries") or []:
            if not isinstance(country, dict):
                continue
            name = country.get("name") or country.get("iso_3166_1")
            if name:
                countries.append(str(name))
        if not countries:
            countries = [str(code) for code in (data.get("origin_country") or []) if code]

        cast: list[dict[str, str]] = []
        credits = data.get("credits") if isinstance(data.get("credits"), dict) else {}
        raw_cast = credits.get("cast")
        for member in (raw_cast if isinstance(raw_cast, list) else [])[:20]:
            if not isinstance(member, dict) or not member.get("name"):
                continue
            entry = {
                "name": str(member["name"])[:128],
                "role": "actor",
                "character": str(member.get("character") or "")[:255],
            }
            avatar = self._image(member.get("profile_path"), "w185")
            if avatar:
                entry["avatar"] = avatar
            cast.append(entry)
        raw_crew = credits.get("crew")
        for member in raw_crew if isinstance(raw_crew, list) else []:
            if not isinstance(member, dict):
                continue
            role = _CREW_ROLES.get(str(member.get("job") or ""))
            if not role or not member.get("name"):
                continue
            if any(c["name"] == str(member["name"])[:128] and c["role"] == role for c in cast):
                continue
            entry = {"name": str(member["name"])[:128], "role": role, "character": ""}
            avatar = self._image(member.get("profile_path"), "w185")
            if avatar:
                entry["avatar"] = avatar
            cast.append(entry)
            if len(cast) >= 32:
                break

        season_rows = data.get("seasons") if isinstance(data.get("seasons"), list) else []
        seasons: list[dict[str, Any]] = []
        valid_seasons: list[tuple[int, dict[str, Any]]] = []
        if media == "tv":
            for season in season_rows:
                if not isinstance(season, dict):
                    continue
                season_number = season.get("season_number")
                if season_number is None or isinstance(season_number, bool):
                    continue
                try:
                    number = int(season_number)
                except (TypeError, ValueError):
                    continue
                valid_seasons.append((number, season))
            valid_seasons.sort(key=lambda item: item[0])
            for number, season in valid_seasons:
                seasons.append(
                    {
                        "season_number": number,
                        "name": str(season.get("name") or ""),
                        "overview": str(season.get("overview") or ""),
                        "air_date": season.get("air_date") or None,
                        "poster_url": self._image(season.get("poster_path"), "w780"),
                        "backdrop_url": self._image(
                            season.get("backdrop_path") or season.get("poster_path"), "w1280"
                        ),
                        "episode_count": season.get("episode_count"),
                    }
                )

        episodes: list[EpisodeInfo] = []
        if media == "tv" and valid_seasons:
            season_semaphore = asyncio.Semaphore(4)

            async def fetch_season(number: int) -> tuple[int, Any]:
                async with season_semaphore:
                    data_ = await self._cached_get(
                        f"tmdb:sn:{self.base_url}:{self.language}:{candidate.external_id}:{number}",
                        f"/tv/{candidate.external_id}/season/{number}",
                        {"language": self.language},
                    )
                    return number, data_

            # Multi-season shows previously paid one sequential TMDB round-trip per season; fetch
            # a bounded batch concurrently and reassemble in season order below.
            season_results = await asyncio.gather(
                *(fetch_season(number) for number, _season in valid_seasons[:_MAX_EPISODE_SEASONS])
            )
            for number, season_data in season_results:
                if not isinstance(season_data, dict):
                    continue
                raw_episodes = season_data.get("episodes")
                for episode in raw_episodes if isinstance(raw_episodes, list) else []:
                    if not isinstance(episode, dict):
                        continue
                    episode_number = episode.get("episode_number")
                    if episode_number is None or isinstance(episode_number, bool):
                        continue
                    try:
                        episode_num = int(episode_number)
                    except (TypeError, ValueError):
                        continue
                    episodes.append(
                        EpisodeInfo(
                            season_number=number,
                            episode_number=episode_num,
                            title=str(episode.get("name") or ""),
                            overview=str(episode.get("overview") or ""),
                            air_date=episode.get("air_date") or None,
                            still_url=self._image(episode.get("still_path"), "w780"),
                        )
                    )

        raw_external = data.get("external_ids") if isinstance(data.get("external_ids"), dict) else {}
        external_ids = {
            key: str(value) for key, value in raw_external.items() if value and key in {"imdb_id", "tvdb_id"}
        }
        ratings: dict[str, float] = {}
        try:
            vote = float(data.get("vote_average") or 0)
        except (TypeError, ValueError, OverflowError):
            vote = 0.0
        if math.isfinite(vote) and vote > 0:
            ratings["tmdb"] = round(min(10.0, vote), 1)
        runtime: int | None = None
        if media == "movie":
            runtime = _to_int(data.get("runtime"))
        else:
            run_times = data.get("episode_run_time") or []
            runtime = _to_int(run_times[0]) if isinstance(run_times, list) and run_times else None

        images = data.get("images") if isinstance(data.get("images"), dict) else {}
        logos = images.get("logos") if isinstance(images.get("logos"), list) else []
        logo_url = self._pick_logo(logos)

        extra: dict[str, Any] = {}
        if external_ids:
            extra["external_ids"] = external_ids
        tagline = str(data.get("tagline") or "").strip()
        if tagline:
            extra["tagline"] = tagline
        if data.get("homepage"):
            extra["homepage"] = str(data["homepage"])
        if data.get("status"):
            extra["status"] = str(data["status"])
        networks = [
            str(n["name"]) for n in (data.get("networks") or []) if isinstance(n, dict) and n.get("name")
        ]
        if networks:
            extra["networks"] = networks
        companies = [
            str(c["name"])
            for c in (data.get("production_companies") or [])
            if isinstance(c, dict) and c.get("name")
        ]
        if companies:
            extra["productionCompanies"] = companies
        languages = [
            str(lang.get("english_name") or lang.get("name"))
            for lang in (data.get("spoken_languages") or [])
            if isinstance(lang, dict) and (lang.get("english_name") or lang.get("name"))
        ]
        if languages:
            extra["languages"] = languages
        keyword_block = data.get("keywords") if isinstance(data.get("keywords"), dict) else {}
        raw_keywords = keyword_block.get("keywords")
        if not isinstance(raw_keywords, list):
            # TMDB TV details return keywords under ``keywords.results``.
            raw_keywords = keyword_block.get("results")
        keywords = [
            str(k["name"])
            for k in (raw_keywords if isinstance(raw_keywords, list) else [])
            if isinstance(k, dict) and k.get("name")
        ]
        if keywords:
            extra["keywords"] = keywords
        for key in ("budget", "revenue", "number_of_seasons", "number_of_episodes"):
            value = _to_int(data.get(key))
            if value:
                camel = {
                    "number_of_seasons": "seasonCount",
                    "number_of_episodes": "episodeCount",
                }.get(key, key)
                extra[camel] = value
        if data.get("last_air_date"):
            extra["lastAirDate"] = str(data["last_air_date"])
        age_rating = map_age_rating(data)

        return MetadataResult(
            provider="tmdb",
            external_id=str(candidate.external_id),
            title=str(title),
            original_title=original,
            year=_year_of(date),
            overview=str(data.get("overview") or ""),
            poster_url=self._image(data.get("poster_path"), "w780"),
            backdrop_url=self._image(data.get("backdrop_path"), "w1280"),
            logo_url=logo_url,
            ratings=ratings,
            genres=genres,
            countries=countries,
            premiere_date=date or None,
            runtime_ms=int(runtime) * 60_000 if runtime else None,
            age_rating=age_rating,
            cast=cast,
            seasons=seasons,
            episodes=episodes,
            extra=extra,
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
