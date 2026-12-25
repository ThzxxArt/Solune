"""Experimental Douban metadata provider (scrapes public subject pages, cached & rate-limited)."""

from __future__ import annotations

import contextlib
import html as html_lib
import re
from pathlib import Path
from typing import Any

from solune_plugin_sdk import (
    MetadataCandidate,
    MetadataQuery,
    MetadataResult,
    Plugin,
    PluginContext,
)

SUGGEST_URL = "https://movie.douban.com/j/subject_suggest"
SUBJECT_URL = "https://movie.douban.com/subject/{id}/"
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
_TAG_RE = re.compile(r"<[^>]+>")
_YEAR_RE = re.compile(r'<span class="year">\((\d{4})\)</span>')
_RATING_RE = re.compile(r'property="v:average"[^>]*>\s*([\d.]+)\s*<')
_TITLE_RE = re.compile(r'<span[^>]*property=["\']v:itemreviewed["\'][^>]*>(.*?)</span>', re.S)
_SUMMARY_RE = re.compile(r'<span[^>]*property=["\']v:summary["\'][^>]*>(.*?)</span>', re.S)
_GENRE_RE = re.compile(r'property=["\']v:genre["\'][^>]*>\s*(.*?)\s*</span>', re.S)
_COUNTRY_RE = re.compile(r"制片国家/地区[:：]?\s*</span>\s*(.*?)\s*<br", re.S)
_DATE_RE = re.compile(r'property="v:initialReleaseDate"[^>]*>\s*(\d{4}-\d{2}-\d{2})')
_RUNTIME_RE = re.compile(r'property="v:runtime"[^>]*>\s*(\d+)\s*分钟')
_AKA_RE = re.compile(r"又名[:：]?\s*</span>\s*(.*?)\s*<br", re.S)
_POSTER_RE = re.compile(
    r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']'
    r'|<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
    re.I,
)
_POSTER_RE_ALT = re.compile(r'<link[^>]+rel=["\']image_src["\'][^>]+href=["\']([^"\']+)["\']', re.I)
_DIRECTOR_RE = re.compile(r'rel="v:directedBy"[^>]*>(.*?)</a>', re.S)
_ACTOR_RE = re.compile(r'rel="v:starring"[^>]*>(.*?)</a>', re.S)
_IMDB_RE = re.compile(r"IMDb[:：]?\s*</span>\s*(tt\d+)")
_LANGUAGE_RE = re.compile(r"语言[:：]?\s*</span>\s*(.*?)\s*<br", re.S)
_EPISODES_RE = re.compile(r"集数[:：]?\s*</span>\s*(\d+)")
_SEASONS_RE = re.compile(r"季数[:：]?\s*</span>\s*(\d+)")
_VOTES_RE = re.compile(r'property="v:votes"[^>]*>\s*(\d+)')
_ALLOWED_TYPES = {
    "movie": {"movie"},
    "series": {"tv", "show"},
    "variety": {"show", "tv"},
    "short_drama": {"tv", "show"},
}


def _clean_text(value: str) -> str:
    text = _TAG_RE.sub("", value)
    text = html_lib.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def parse_subject_html(html: str) -> dict[str, Any]:
    """Extract metadata fields from a Douban subject HTML page."""

    data: dict[str, Any] = {}
    match = _TITLE_RE.search(html)
    if match:
        data["title"] = _clean_text(match.group(1))
    match = _YEAR_RE.search(html)
    if match:
        parsed_year = int(match.group(1))
        if 1800 <= parsed_year <= 2200:
            data["year"] = parsed_year
    match = _RATING_RE.search(html)
    if match:
        try:
            rating = float(match.group(1))
            if rating > 0:
                data["rating"] = rating
        except ValueError:
            pass
    match = _SUMMARY_RE.search(html)
    if match:
        summary = _clean_text(match.group(1))
        if summary:
            data["overview"] = summary
    genres = [_clean_text(g) for g in _GENRE_RE.findall(html) if _clean_text(g)]
    if genres:
        data["genres"] = list(dict.fromkeys(genres))
    match = _COUNTRY_RE.search(html)
    if match:
        countries = [
            part.strip() for part in re.split(r"[/／、]", _clean_text(match.group(1))) if part.strip()
        ]
        if countries:
            data["countries"] = countries
    match = _DATE_RE.search(html)
    if match:
        data["premiere_date"] = match.group(1)
    match = _RUNTIME_RE.search(html)
    if match:
        data["runtime_ms"] = int(match.group(1)) * 60_000
    match = _AKA_RE.search(html)
    if match:
        aliases = [
            _clean_text(part)
            for part in re.split(r"[/／]", html_lib.unescape(match.group(1)))
            if _clean_text(part)
        ]
        if aliases:
            data["aliases"] = list(dict.fromkeys(aliases))[:6]
    match = _POSTER_RE.search(html) or _POSTER_RE_ALT.search(html)
    if match:
        poster = html_lib.unescape(match.group(1) or match.group(2) or "").strip()
        if poster.startswith("//"):
            poster = "https:" + poster
        poster = poster.replace("/s_ratio_poster/", "/l_ratio_poster/").replace("/s_ratio/", "/l_ratio/")
        data["poster"] = poster
    directors = [_clean_text(d) for d in _DIRECTOR_RE.findall(html) if _clean_text(d)]
    actors = [_clean_text(a) for a in _ACTOR_RE.findall(html) if _clean_text(a)]
    if directors:
        data["directors"] = list(dict.fromkeys(directors))[:4]
    if actors:
        data["actors"] = list(dict.fromkeys(actors))[:15]
    match = _IMDB_RE.search(html)
    if match:
        data["imdb_id"] = match.group(1)
    match = _LANGUAGE_RE.search(html)
    if match:
        languages = [
            part.strip() for part in re.split(r"[/／、]", _clean_text(match.group(1))) if part.strip()
        ]
        if languages:
            data["languages"] = languages
    match = _EPISODES_RE.search(html)
    if match:
        data["episode_count"] = int(match.group(1))
    match = _SEASONS_RE.search(html)
    if match:
        data["season_count"] = int(match.group(1))
    match = _VOTES_RE.search(html)
    if match:
        with contextlib.suppress(ValueError):
            data["votes"] = int(match.group(1))
    return data


class DoubanProvider:
    name = "douban"

    def __init__(self, ctx: PluginContext) -> None:
        self.ctx = ctx

    @property
    def base_url(self) -> str:
        return str(self.ctx.config.get("base_url") or "https://movie.douban.com").strip().rstrip("/") or (
            "https://movie.douban.com"
        )

    def _enabled(self) -> bool:
        return bool(self.ctx.config.get("enabled", True))

    async def search(self, query: MetadataQuery) -> list[MetadataCandidate]:
        if not self._enabled() or not query.title:
            return []
        cache_key = f"douban:suggest:{self.base_url}:{query.title}"
        data = await self.ctx.kv.get(cache_key)
        if data is None:
            suggest_url = f"{self.base_url}/j/subject_suggest"
            if not self.ctx.http.is_allowed(suggest_url):
                return []
            try:
                response = await self.ctx.http.get(
                    suggest_url,
                    params={"q": query.title},
                    headers={"User-Agent": BROWSER_UA, "Accept-Language": "zh-CN,zh;q=0.9"},
                )
            except Exception as exc:
                self.ctx.logger.warning("douban suggest failed", error=str(exc))
                return []
            if response.status_code != 200:
                self.ctx.logger.warning("douban suggest rejected", status=response.status_code)
                return []
            try:
                data = response.json()
            except ValueError:
                return []
            if not isinstance(data, list):
                self.ctx.logger.warning("douban suggest returned invalid shape")
                return []
            await self.ctx.kv.set(cache_key, data, ttl_seconds=3 * 86400)
        candidates: list[MetadataCandidate] = []
        allowed_types = _ALLOWED_TYPES.get(query.kind, set())
        for item in (data if isinstance(data, list) else [])[:10]:
            if not isinstance(item, dict):
                continue
            subject_id = str(item.get("id") or "").strip()
            if not subject_id:
                continue
            subject_type = str(item.get("type") or "").lower()
            if subject_type and subject_type not in {"movie", "tv", "show"}:
                continue
            if allowed_types and subject_type and subject_type not in allowed_types:
                continue
            year_text = str(item.get("year") or "")
            try:
                year: int | None = int(year_text) if year_text.isdigit() else None
            except (TypeError, ValueError, OverflowError):
                year = None
            if year is not None and not 1800 <= year <= 2200:
                year = None
            candidates.append(
                MetadataCandidate(
                    provider="douban",
                    external_id=subject_id,
                    title=str(item.get("title") or ""),
                    original_title=(item.get("sub_title") or None),
                    year=year,
                    poster_url=item.get("img"),
                    score=0.5,
                    payload={
                        "id": subject_id,
                        "sub_title": item.get("sub_title") or "",
                        "type": subject_type,
                    },
                )
            )
        return candidates

    async def fetch(self, candidate: MetadataCandidate) -> MetadataResult | None:
        if not self._enabled():
            return None
        subject_id = str(candidate.payload.get("id") or candidate.external_id or "").strip()
        if not subject_id or not subject_id.isdigit():
            return None
        cache_key = f"douban:subject:{self.base_url}:{subject_id}"
        page = await self.ctx.kv.get(cache_key)
        info: dict[str, Any] | None = None
        if page is None:
            url = f"{self.base_url}/subject/{subject_id}/"
            if not self.ctx.http.is_allowed(url):
                return None
            try:
                response = await self.ctx.http.get(
                    url, headers={"User-Agent": BROWSER_UA, "Accept-Language": "zh-CN,zh;q=0.9"}
                )
            except Exception as exc:
                self.ctx.logger.warning("douban subject failed", id=subject_id, error=str(exc))
                return None
            if response.status_code != 200:
                self.ctx.logger.warning("douban subject rejected", id=subject_id, status=response.status_code)
                return None
            page = response.text
            info = parse_subject_html(page)
            if not info.get("title") and "rating" not in info:
                # Anti-bot / challenge / error pages must never be cached for a week.
                self.ctx.logger.warning("douban subject page unusable", id=subject_id)
                return None
            await self.ctx.kv.set(cache_key, page, ttl_seconds=7 * 86400)
        if not isinstance(page, str):
            return None
        if info is None:
            info = parse_subject_html(page)
        if not info.get("title") and "rating" not in info:
            return None
        cast: list[dict[str, str]] = []
        for name in info.get("directors", []):
            cast.append({"name": name, "role": "director", "character": ""})
        for name in info.get("actors", []):
            cast.append({"name": name, "role": "actor", "character": ""})
        extra: dict[str, Any] = {}
        if info.get("imdb_id"):
            extra["external_ids"] = {"imdb_id": info["imdb_id"]}
            extra["imdb_id"] = info["imdb_id"]
        if info.get("votes"):
            extra["votes"] = info["votes"]
        if info.get("languages"):
            extra["languages"] = info["languages"]
        if info.get("episode_count"):
            extra["episodeCount"] = info["episode_count"]
        if info.get("season_count"):
            extra["seasonCount"] = info["season_count"]
        return MetadataResult(
            provider="douban",
            external_id=subject_id,
            title=info.get("title") or candidate.title,
            original_title=candidate.original_title,
            year=info.get("year") or candidate.year,
            overview=info.get("overview") or "",
            poster_url=info.get("poster"),
            ratings={"douban": info["rating"]} if "rating" in info else {},
            genres=info.get("genres", []),
            tags=info.get("aliases", []),
            countries=info.get("countries", []),
            premiere_date=info.get("premiere_date"),
            runtime_ms=info.get("runtime_ms"),
            cast=cast,
            extra=extra,
        )


class DoubanPlugin(Plugin):
    manifest_path = Path(__file__).parent / "solune-plugin.toml"

    async def setup(self, ctx: PluginContext) -> None:
        ctx.register(
            "metadata.provider",
            "douban",
            DoubanProvider(ctx),
            priority=60,
            kinds=["movie", "series", "variety", "short_drama"],
            languages=["zh-CN"],
        )


plugin = DoubanPlugin()
