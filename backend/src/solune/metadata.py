"""Metadata pipeline: provider orchestration, field merging, artwork and review queue."""

from __future__ import annotations

import asyncio
import contextlib
import difflib
import hashlib
import ipaddress
import math
import socket
from dataclasses import asdict
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import httpx
import structlog
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from solune_plugin_sdk import EpisodeInfo, MetadataCandidate, MetadataQuery, MetadataResult

from .db import upsert_row
from .kinds import episode_kind
from .models import (
    ExternalId,
    Library,
    MediaCredit,
    MediaFile,
    MediaItem,
    MetadataCache,
    Person,
    as_utc,
    utcnow,
)
from .models import MetadataCandidate as CandidateRow
from .naming import normalize_title, to_sort_title

if TYPE_CHECKING:
    from .context import AppContext

logger = structlog.get_logger("solune.metadata")

REVIEW_THRESHOLD = 0.45
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_OVERVIEW_CHARS = 50_000
MAX_EXTRA_STRING_CHARS = 2000
MAX_EXTRA_ITEMS = 100
MAX_CAST_MEMBERS = 200
MAX_CAST_AVATARS = 32
MAX_IMAGE_REDIRECTS = 5
PROVIDER_TIMEOUT_SECONDS = 30.0
PROVIDER_CONCURRENCY = 4
_DROP = object()
_RATING_PRIORITY = ("nfo", "douban", "tmdb", "bangumi", "imdb")
_EXTERNAL_ID_ALIASES = {
    "imdb": "imdb",
    "imdb_id": "imdb",
    "imdbid": "imdb",
    "tvdb": "tvdb",
    "tvdb_id": "tvdb",
    "tvdbid": "tvdb",
    "tmdb": "tmdb",
    "tmdb_id": "tmdb",
    "tmdbid": "tmdb",
}


def normalize_external_provider(provider: str) -> str:
    """Normalise provider-specific external id keys (``imdb_id`` → ``imdb``)."""

    low = str(provider or "").strip().lower()
    return _EXTERNAL_ID_ALIASES.get(low, low)


def _safe_extra_value(value: Any, depth: int = 0) -> Any:
    """Coerce plugin-provided extra fields into bounded, JSON-safe values."""

    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return value[:MAX_EXTRA_STRING_CHARS]
    if depth >= 4:
        return str(value)[:500]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= MAX_EXTRA_ITEMS:
                break
            key_text = str(key)[:128]
            if key_text.startswith("_"):
                continue
            cleaned = _safe_extra_value(item, depth + 1)
            if cleaned is not _DROP:
                out[key_text] = cleaned
        return out
    if isinstance(value, (list, tuple, set, frozenset)):
        items: list[Any] = []
        for item in list(value)[:MAX_EXTRA_ITEMS]:
            cleaned = _safe_extra_value(item, depth + 1)
            if cleaned is not _DROP:
                items.append(cleaned)
        return items
    try:
        return str(value)[:MAX_EXTRA_STRING_CHARS]
    except Exception:
        return _DROP


def _safe_int(value: Any) -> int | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value) if value not in (None, "") else default
    except (TypeError, ValueError, OverflowError):
        return default
    return number if math.isfinite(number) else default


def title_similarity(a: str, b: str) -> float:
    na, nb = normalize_title(a or ""), normalize_title(b or "")
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if na in nb or nb in na:
        return 0.86
    return difflib.SequenceMatcher(None, na, nb).ratio()


def score_candidate(query: MetadataQuery, candidate: MetadataCandidate) -> float:
    if candidate.payload.get("trusted"):
        return 1.0
    base = title_similarity(query.title, candidate.title or "")
    alt = max(
        title_similarity(query.title, candidate.original_title or ""),
        title_similarity(query.title, str(candidate.payload.get("sub_title") or "")),
    )
    score = max(base, alt * 0.92)
    if query.year and candidate.year:
        diff = abs(query.year - candidate.year)
        if diff == 0:
            score += 0.08
        elif diff <= 1:
            score += 0.02
        else:
            score -= 0.12
    if base == 0 and alt == 0:
        score = min(score, 0.3)
    return round(max(0.0, min(1.0, score)), 4)


class MetadataService:
    """Runs metadata providers registered as ``metadata.provider`` extensions."""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx

    # -- provider lookup ---------------------------------------------------------

    def providers_for(self, kind: str) -> list[tuple[str, Any]]:
        out: list[tuple[str, Any]] = []
        for record in self.ctx.registry.list("metadata.provider"):
            impl = record.impl
            if not hasattr(impl, "search") or not hasattr(impl, "fetch"):
                continue
            kinds = record.meta.get("kinds") or []
            if isinstance(kinds, str):
                kinds = [kinds]
            if not isinstance(kinds, (list, tuple, set)):
                kinds = []
            allowed = {str(entry) for entry in kinds if str(entry)}
            if allowed and kind not in allowed:
                continue
            out.append((record.name, impl))
        return out

    def provider_impl(self, name: str) -> Any | None:
        for record in self.ctx.registry.list("metadata.provider", name=name):
            if hasattr(record.impl, "fetch"):
                return record.impl
        return None

    # -- searching ---------------------------------------------------------------

    @staticmethod
    def _normalize_candidate(provider: str, raw: Any, query: MetadataQuery) -> MetadataCandidate | None:
        if isinstance(raw, MetadataCandidate):
            cand = raw
        elif isinstance(raw, dict):
            known = {
                k: raw.get(k)
                for k in (
                    "external_id",
                    "title",
                    "original_title",
                    "year",
                    "overview",
                    "poster_url",
                    "backdrop_url",
                    "score",
                    "payload",
                )
            }
            extras = {k: v for k, v in raw.items() if k not in known}
            cand = MetadataCandidate(
                external_id=str(known["external_id"] or "")[:128],
                title=str(known["title"] or "")[:512],
                original_title=(
                    str(known["original_title"])[:512] if known["original_title"] is not None else None
                ),
                year=_safe_int(known.get("year")),
                overview=str(known["overview"] or ""),
                poster_url=known["poster_url"],
                backdrop_url=known["backdrop_url"],
                score=_safe_float(known.get("score")),
                payload={**(known["payload"] if isinstance(known["payload"], dict) else {}), **extras},
            )
        else:
            return None
        if not isinstance(cand.payload, dict):
            cand.payload = {}
        cand.provider = provider
        cand.external_id = str(cand.external_id or "")[:128]
        cand.title = str(cand.title or "")[:512]
        if cand.original_title is not None:
            cand.original_title = str(cand.original_title)[:512]
        cand.year = _safe_int(cand.year)
        cand.score = score_candidate(query, cand)
        return cand

    async def _query_provider(
        self, name: str, impl: Any, query: MetadataQuery, *, item_title: str
    ) -> list[MetadataCandidate]:
        try:
            raw_list = await asyncio.wait_for(impl.search(query), timeout=PROVIDER_TIMEOUT_SECONDS)
        except Exception:
            logger.exception("metadata provider search failed", provider=name, title=item_title)
            return []
        if not isinstance(raw_list, (list, tuple)):
            return []
        scored: list[MetadataCandidate] = []
        for raw in raw_list:
            try:
                cand = self._normalize_candidate(name, raw, query)
            except Exception:
                logger.warning("invalid metadata candidate ignored", provider=name)
                continue
            if cand is not None:
                scored.append(cand)
        scored.sort(key=lambda c: c.score, reverse=True)
        return scored

    async def _query_providers(
        self, providers: list[tuple[str, Any]], query: MetadataQuery, *, item_title: str
    ) -> list[list[MetadataCandidate]]:
        semaphore = asyncio.Semaphore(PROVIDER_CONCURRENCY)

        async def run(name: str, impl: Any) -> list[MetadataCandidate]:
            async with semaphore:
                return await self._query_provider(name, impl, query, item_title=item_title)

        return list(await asyncio.gather(*(run(name, impl) for name, impl in providers)))

    async def search(self, query: MetadataQuery) -> list[MetadataCandidate]:
        """Ask every applicable provider concurrently and return candidates (best first)."""

        providers = self.providers_for(query.kind)
        if not providers:
            return []
        scored_lists = await self._query_providers(providers, query, item_title=query.title)
        collected = [cand for scored in scored_lists for cand in scored]
        collected.sort(key=lambda c: c.score, reverse=True)
        return collected

    @staticmethod
    def candidate_to_payload(cand: MetadataCandidate) -> dict[str, Any]:
        return asdict(cand)

    @staticmethod
    def candidate_from_payload(provider: str, data: dict[str, Any]) -> MetadataCandidate:
        return MetadataCandidate(
            provider=str(data.get("provider") or provider)[:64],
            external_id=str(data.get("external_id") or "")[:128],
            title=str(data.get("title") or "")[:512],
            original_title=(
                str(data.get("original_title"))[:512] if data.get("original_title") is not None else None
            ),
            year=_safe_int(data.get("year")),
            overview=str(data.get("overview") or ""),
            poster_url=data.get("poster_url"),
            backdrop_url=data.get("backdrop_url"),
            score=_safe_float(data.get("score")),
            payload=dict(data.get("payload") or {}) if isinstance(data.get("payload"), dict) else {},
        )

    # -- enrichment ----------------------------------------------------------------

    async def _build_query(self, session: AsyncSession, item: MediaItem) -> MetadataQuery:
        files = list(
            (
                await session.execute(
                    select(MediaFile)
                    .where(MediaFile.item_id == item.id, MediaFile.missing_at.is_(None))
                    .order_by(MediaFile.added_at)
                )
            )
            .scalars()
            .all()
        )
        if not files:
            # Container items (series, seasons, albums…) own no files directly;
            # providers that read local NFO/artwork need the descendant files' locations.
            child_ids = select(MediaItem.id).where(
                or_(MediaItem.parent_id == item.id, MediaItem.series_id == item.id)
            )
            files = list(
                (
                    await session.execute(
                        select(MediaFile)
                        .where(MediaFile.item_id.in_(child_ids), MediaFile.missing_at.is_(None))
                        .order_by(MediaFile.rel_path)
                        .limit(300)
                    )
                )
                .scalars()
                .all()
            )
        paths: list[str] = []
        dirs: list[str] = []
        for file in files:
            abs_path = str(await self.ctx.storages.path_for(session, file))
            paths.append(abs_path)
            directory = str(Path(abs_path).parent)
            if directory not in dirs:
                dirs.append(directory)
        extra = {**(item.extra or {}), "_files": paths, "_dirs": dirs}
        library_kind = str((item.extra or {}).get("_library_kind", ""))
        if not library_kind and item.library_id:
            library = await session.get(Library, item.library_id)
            if library is not None:
                library_kind = str(library.kind or "")
        return MetadataQuery(
            title=item.title,
            kind=item.kind,
            year=item.year,
            library_kind=library_kind,
            extra=extra,
        )

    async def _replace_candidates(
        self, session: AsyncSession, item_id: str, collected: list[MetadataCandidate]
    ) -> list[MetadataCandidate]:
        """Replace pending review candidates with the collected results (top 8)."""

        await session.execute(delete(CandidateRow).where(CandidateRow.item_id == item_id))
        top = sorted(collected, key=lambda c: c.score, reverse=True)[:8]
        for cand in top:
            session.add(
                CandidateRow(
                    item_id=item_id,
                    provider=cand.provider,
                    external_id=cand.external_id,
                    score=cand.score,
                    payload=self.candidate_to_payload(cand),
                    status="pending",
                )
            )
        await session.flush()
        return top

    async def enrich(self, session: AsyncSession, item: MediaItem, *, force: bool = False) -> str:
        """Search providers and apply the best match.

        Returns one of ``applied``, ``needs_review``, ``none`` (no candidates),
        ``no_provider``.
        """

        providers = self.providers_for(item.kind)
        if not providers:
            item.status = "ready"
            return "no_provider"
        query = await self._build_query(session, item)
        scored_lists = await self._query_providers(providers, query, item_title=item.title)
        collected: list[MetadataCandidate] = []
        failures: list[str] = []
        persisted = False
        for scored in scored_lists:
            if not scored:
                continue
            collected.extend(scored[:5])
            confident = [cand for cand in scored[:5] if cand.score >= REVIEW_THRESHOLD]
            if not confident:
                continue
            # Persist review candidates before fetching so apply_candidate can mark their status.
            await self._replace_candidates(session, item.id, collected)
            persisted = True
            for cand in confident[:3]:
                outcome = await self.apply_candidate(session, item, cand, force=force)
                if outcome == "applied":
                    return "applied"
                failures.append(outcome)
            # A provider whose fetch failed must not hide a working lower-priority provider.

        if not persisted and collected:
            await self._replace_candidates(session, item.id, collected)
        top = sorted(collected, key=lambda c: c.score, reverse=True)[:8]
        if not top:
            return "none"
        if top[0].score < REVIEW_THRESHOLD:
            item.status = "needs_review"
            item.updated_at = utcnow()
            return "needs_review"
        if failures:
            return "error" if "error" in failures else "none"
        return "none"

    async def apply_candidate(
        self, session: AsyncSession, item: MediaItem, candidate: MetadataCandidate, *, force: bool = False
    ) -> str:
        impl = self.provider_impl(candidate.provider)
        if impl is None:
            logger.warning("no implementation for provider", provider=candidate.provider)
            return "error"
        # Release any pending kernel write transaction before invoking plugin code: plugins may
        # write to their namespaced KV cache using a separate session (SQLite single-writer).
        await session.commit()
        try:
            result = await asyncio.wait_for(impl.fetch(candidate), timeout=PROVIDER_TIMEOUT_SECONDS)
        except Exception:
            logger.exception("metadata provider fetch failed", provider=candidate.provider, item=item.title)
            return "error"
        if result is None:
            return "none"
        if not isinstance(result, MetadataResult):
            logger.warning(
                "provider returned unexpected result", provider=candidate.provider, type=type(result).__name__
            )
            return "error"
        result.provider = result.provider or candidate.provider
        result.external_id = result.external_id or candidate.external_id
        await self.apply_result(session, item, result, force=force)

        # Update review queue statuses.
        rows = (
            (await session.execute(select(CandidateRow).where(CandidateRow.item_id == item.id)))
            .scalars()
            .all()
        )
        for row in rows:
            if row.provider == candidate.provider and row.external_id == candidate.external_id:
                row.status = "applied"
            elif row.status == "pending":
                row.status = "dismissed"
        return "applied"

    async def apply_result(
        self, session: AsyncSession, item: MediaItem, result: MetadataResult, *, force: bool = False
    ) -> None:
        # Download season/episode artwork before any writes begin so a slow remote image can
        # never hold the SQLite writer lock during a long series scrape.
        media_artwork = await self._prefetch_media_artwork(session, item, result, force=force)
        locked = set(item.locked or [])
        is_episode = item.kind.endswith(".episode")

        def editable(field: str) -> bool:
            return field not in locked

        def clean_terms(values: Any, limit: int = 64, max_length: int = 255) -> list[str]:
            out: list[str] = []
            if not isinstance(values, (list, tuple, set)):
                return out
            for entry in values:
                if isinstance(entry, bool) or entry is None:
                    continue
                text = str(entry).strip()[:max_length]
                if text and text not in out:
                    out.append(text)
                if len(out) >= limit:
                    break
            return out

        if result.title and editable("title") and not is_episode:
            title = str(result.title).strip()[:512]
            if title:
                item.title = title
                item.sort_title = to_sort_title(title)
        if result.original_title and editable("original_title"):
            item.original_title = str(result.original_title).strip()[:512] or None
        year = _safe_int(result.year)
        if year is not None and not 1800 <= year <= 2200:
            year = None
        if year is not None and editable("year"):
            item.year = year
        if result.overview and editable("overview"):
            item.overview = str(result.overview)[:MAX_OVERVIEW_CHARS]
        if isinstance(result.ratings, dict) and result.ratings and editable("ratings"):
            clean_ratings: dict[str, float] = {}
            for key, value in result.ratings.items():
                if isinstance(value, bool) or value is None:
                    continue
                try:
                    number = float(value)
                except (TypeError, ValueError, OverflowError):
                    continue
                if math.isfinite(number):
                    clean_ratings[str(key)] = round(max(0.0, min(10.0, number)), 4)
            merged = {**(item.ratings or {}), **clean_ratings}
            item.ratings = merged
            preferred = next((merged[k] for k in _RATING_PRIORITY if k in merged), None)
            if preferred is None and merged:
                preferred = next(iter(merged.values()))
            if preferred is not None:
                item.rating_value = float(preferred)
        if result.genres and editable("genres"):
            cleaned = clean_terms(result.genres)
            if cleaned:
                item.genres = cleaned
        if result.tags and editable("tags"):
            cleaned = clean_terms(result.tags)
            if cleaned:
                item.tags = cleaned
        if result.countries and editable("countries"):
            cleaned = clean_terms(result.countries, max_length=120)
            if cleaned:
                item.countries = cleaned
        if result.premiere_date and editable("premiere_date"):
            premiere = str(result.premiere_date).strip()[:32]
            if premiere:
                item.premiere_date = premiere
                if not item.year and editable("year") and premiere[:4].isdigit():
                    parsed_year = int(premiere[:4])
                    if 1800 <= parsed_year <= 2200:
                        item.year = parsed_year
        runtime_ms = _safe_int(result.runtime_ms)
        if (
            runtime_ms
            and 0 < runtime_ms <= 7 * 24 * 3600 * 1000
            and editable("duration_ms")
            and (item.duration_ms == 0 or force)
            and not is_episode
        ):
            item.duration_ms = runtime_ms
        if isinstance(result.extra, dict) and result.extra:
            extra = dict(item.extra or {})
            for index, (key, value) in enumerate(result.extra.items()):
                if index >= MAX_EXTRA_ITEMS:
                    break
                key_text = str(key)[:128]
                if key_text.startswith("_"):
                    continue
                cleaned = _safe_extra_value(value)
                if cleaned is not _DROP:
                    extra[key_text] = cleaned
            item.extra = extra
        age_rating = _safe_int(result.age_rating)
        if age_rating is not None and editable("age_rating") and (not item.age_rating or force):
            item.age_rating = max(0, min(21, age_rating))

        await self._apply_artwork(session, item, result, force=force)
        if result.cast:
            await self._replace_credits(session, item, result.cast)
        if result.provider and result.external_id:
            await self._upsert_external_id(
                session, item.id, result.provider, result.external_id, result.title
            )
        if result.episodes:
            await self._apply_episodes(session, item, result.episodes, force=force, prefetched=media_artwork)
        if result.seasons:
            await self._apply_seasons(session, item, result.seasons, prefetched=media_artwork)
        ext_ids = (result.extra or {}).get("external_ids")
        if isinstance(ext_ids, dict):
            for provider, external_id in ext_ids.items():
                if external_id:
                    await self._upsert_external_id(
                        session,
                        item.id,
                        normalize_external_provider(str(provider)),
                        str(external_id),
                        result.title,
                    )

        item.status = "ready"
        item.updated_at = utcnow()
        await session.flush()
        await self.ctx.search.index_item(session, item)

    # -- artwork ---------------------------------------------------------------------

    async def _prefetch_media_artwork(
        self,
        session: AsyncSession,
        series: MediaItem,
        result: MetadataResult,
        *,
        force: bool,
    ) -> dict[str, str | None]:
        """Resolve child season/episode artwork keys before the result transaction writes."""

        requests: dict[str, str] = {}
        if result.seasons:
            rows = (
                (
                    await session.execute(
                        select(MediaItem).where(
                            MediaItem.parent_id == series.id,
                            MediaItem.kind.like("%.season"),
                        )
                    )
                )
                .scalars()
                .all()
            )
            by_number = {int(row.season_number or 0): row for row in rows}
            for info in result.seasons:
                if not isinstance(info, dict):
                    continue
                try:
                    number = int(info.get("season_number") or info.get("seasonNumber") or 0)
                except (TypeError, ValueError, OverflowError):
                    continue
                target = by_number.get(number)
                if target is None:
                    continue
                locked = set(target.locked or [])
                for field, key in (("poster", "poster_url"), ("backdrop", "backdrop_url")):
                    url = str(info.get(key) or "").strip()
                    if not url or field in locked or getattr(target, field):
                        continue
                    requests[f"{target.id}:{field}"] = url
        if result.episodes:
            rows = (
                (
                    await session.execute(
                        select(MediaItem).where(
                            MediaItem.series_id == series.id,
                            MediaItem.kind == episode_kind(series.kind),
                        )
                    )
                )
                .scalars()
                .all()
            )
            existing = {(ep.season_number, ep.episode_number): ep for ep in rows}
            for info in result.episodes:
                target = existing.get((info.season_number, info.episode_number))
                if target is None:
                    continue
                locked = set(target.locked or [])
                if info.still_url and "backdrop" not in locked and (force or not target.backdrop):
                    requests[f"{target.id}:backdrop"] = info.still_url
        if not requests:
            return {}
        urls = list(dict.fromkeys(requests.values()))
        semaphore = asyncio.Semaphore(4)

        async def fetch(url: str) -> str | None:
            async with semaphore:
                data = await self._download_image(url)
                if not data:
                    return None
                try:
                    return await asyncio.to_thread(self.ctx.images.import_bytes, data)
                except Exception:
                    return None

        keys = await asyncio.gather(*(fetch(url) for url in urls))
        by_url = dict(zip(urls, keys, strict=False))
        return {field_key: by_url.get(url) for field_key, url in requests.items()}

    async def _validate_image_url(self, url: str) -> str | None:
        """Validate an artwork URL and block SSRF to loopback/private/link-local addresses."""

        raw = str(url or "").strip()
        if not raw or len(raw) > 2048:
            return None
        if any(ord(ch) < 32 or ord(ch) == 127 or ch == "\\" for ch in raw):
            return None
        try:
            parsed = urlparse(raw)
            port = parsed.port
        except ValueError:
            return None
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return None
        if parsed.username is not None or parsed.password is not None:
            return None
        if port is not None and not 1 <= port <= 65535:
            return None
        if bool(getattr(self.ctx.settings, "allow_private_metadata_images", False)):
            return raw
        host = parsed.hostname.rstrip(".")
        if not host:
            return None
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(
                host,
                port or (443 if parsed.scheme == "https" else 80),
                type=socket.SOCK_STREAM,
            )
        except (OSError, UnicodeError):
            return None
        if not infos:
            return None
        for info in infos:
            address = str(info[4][0]).split("%", 1)[0]
            try:
                ip = ipaddress.ip_address(address)
            except ValueError:
                return None
            if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
                ip = ip.ipv4_mapped
            if not ip.is_global:
                return None
        return raw

    async def _download_image(self, url: str) -> bytes | None:
        if not url:
            return None
        current = str(url)
        headers = {
            "User-Agent": "Mozilla/5.0 (compatible; Solune/0.1.23; +https://github.com/ThzxxArt/Solune)"
        }
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(20.0, connect=8.0),
                follow_redirects=False,
                headers=headers,
            ) as client:
                for hop in range(MAX_IMAGE_REDIRECTS + 1):
                    safe_url = await self._validate_image_url(current)
                    if safe_url is None:
                        return None
                    async with client.stream("GET", safe_url) as response:
                        if response.status_code in {301, 302, 303, 307, 308}:
                            if hop >= MAX_IMAGE_REDIRECTS:
                                return None
                            location = response.headers.get("location")
                            if not location:
                                return None
                            try:
                                current = str(httpx.URL(safe_url).join(location))
                            except Exception:
                                return None
                            continue
                        if response.status_code != 200:
                            return None
                        content_type = response.headers.get("content-type", "")
                        if content_type and not content_type.startswith("image/"):
                            return None
                        try:
                            declared = int(response.headers.get("content-length") or 0)
                        except (TypeError, ValueError):
                            declared = 0
                        if declared > MAX_IMAGE_BYTES:
                            return None
                        chunks: list[bytes] = []
                        size = 0
                        async for chunk in response.aiter_bytes():
                            size += len(chunk)
                            if size > MAX_IMAGE_BYTES:
                                return None
                            chunks.append(chunk)
                        return b"".join(chunks)
        except Exception as exc:
            logger.warning("image download failed", url=str(url)[:120], error=str(exc))
            return None
        return None

    async def _apply_artwork(
        self, session: AsyncSession, item: MediaItem, result: MetadataResult, *, force: bool
    ) -> None:
        locked = set(item.locked or [])
        plan = (
            ("poster", "poster_url", "poster_data"),
            ("backdrop", "backdrop_url", "backdrop_data"),
            ("logo", "logo_url", "logo_data"),
        )
        for field, url_attr, data_attr in plan:
            if field in locked:
                continue
            data: bytes | None = getattr(result, data_attr)
            if data is None:
                url = getattr(result, url_attr)
                if not url:
                    continue
                # Existing posters are kept unless the caller explicitly forces a refresh;
                # scanner-generated video-frame backdrops may still be replaced by metadata.
                if field == "poster" and getattr(item, field) and not force:
                    continue
                data = await self._download_image(url)
            if not data or len(data) > MAX_IMAGE_BYTES:
                continue
            try:
                key = await asyncio.to_thread(self.ctx.images.import_bytes, data)
            except Exception as exc:
                logger.warning("invalid artwork data", item=item.title, field=field, error=str(exc))
                continue
            setattr(item, field, key)

    async def _upsert_external_id(
        self, session: AsyncSession, item_id: str, provider: str, external_id: str, title: str
    ) -> None:
        provider = normalize_external_provider(provider)[:64]
        external_id = str(external_id or "").strip()[:128]
        if not provider or not external_id:
            return
        rows = (
            (await session.execute(select(ExternalId).where(ExternalId.item_id == item_id))).scalars().all()
        )
        related = [row for row in rows if normalize_external_provider(row.provider) == provider]
        target = next((row for row in related if row.provider == provider), related[0] if related else None)
        for row in related:
            if row is not target:
                await session.delete(row)
        if target is None:
            session.add(
                ExternalId(
                    item_id=item_id, provider=provider, external_id=external_id, payload={"title": title}
                )
            )
        else:
            target.provider = provider
            target.external_id = external_id
            target.payload = {"title": title}

    async def _replace_credits(
        self, session: AsyncSession, item: MediaItem, cast: list[dict[str, str]]
    ) -> None:
        entries: list[tuple[str, str, str, str]] = []
        for member in cast or []:
            if len(entries) >= MAX_CAST_MEMBERS:
                break
            if not isinstance(member, dict):
                continue
            name = str(member.get("name") or "").strip()[:128]
            if not name:
                continue
            role = str(member.get("role") or "actor").strip()[:32] or "actor"
            character = str(member.get("character") or "").strip()[:255]
            avatar = str(member.get("avatar") or "").strip()
            entries.append((name, role, character, avatar))
        if not entries:
            return
        names = set(entry[0] for entry in entries)
        persons: dict[str, Person] = {}
        name_list = sorted(names)
        for start in range(0, len(name_list), 400):
            chunk = name_list[start : start + 400]
            rows = (await session.execute(select(Person).where(Person.name.in_(chunk)))).scalars().all()
            for person in rows:
                persons.setdefault(person.name, person)
        # Download/import remote avatars before opening the write transaction; network stalls
        # must never hold the SQLite writer lock for other requests.
        pending_avatars: dict[str, str] = {}
        for name, _role, _character, avatar in entries:
            if not avatar:
                continue
            existing = persons.get(name)
            if existing is not None and existing.avatar:
                continue
            pending_avatars.setdefault(name, avatar)
        avatar_keys: dict[str, str] = {}
        if pending_avatars:
            semaphore = asyncio.Semaphore(4)

            async def prepare_avatar(name: str, url: str) -> None:
                async with semaphore:
                    data = await self._download_image(url)
                    if not data:
                        return
                    try:
                        avatar_keys[name] = await asyncio.to_thread(self.ctx.images.import_bytes, data)
                    except Exception:
                        return

            await asyncio.gather(
                *(prepare_avatar(name, url) for name, url in list(pending_avatars.items())[:MAX_CAST_AVATARS])
            )
        await session.execute(delete(MediaCredit).where(MediaCredit.item_id == item.id))
        new_persons = 0
        for name in name_list:
            if name not in persons:
                person = Person(name=name)
                session.add(person)
                persons[name] = person
                new_persons += 1
        if new_persons:
            await session.flush()
        for index, (name, role, character, _avatar) in enumerate(entries):
            person = persons[name]
            if person.avatar is None and name in avatar_keys:
                person.avatar = avatar_keys[name]
            session.add(
                MediaCredit(
                    item_id=item.id,
                    person_id=person.id,
                    role=role,
                    character_=character,
                    sort_order=index,
                )
            )

    async def _apply_seasons(
        self,
        session: AsyncSession,
        series: MediaItem,
        seasons: list[dict[str, Any]],
        *,
        prefetched: dict[str, str | None] | None = None,
    ) -> None:
        rows = (
            (
                await session.execute(
                    select(MediaItem).where(
                        MediaItem.parent_id == series.id,
                        MediaItem.kind.like("%.season"),
                    )
                )
            )
            .scalars()
            .all()
        )
        by_number = {int(row.season_number or 0): row for row in rows}
        for info in seasons:
            if not isinstance(info, dict):
                continue
            try:
                number = int(info.get("season_number") or info.get("seasonNumber") or 0)
            except (TypeError, ValueError, OverflowError):
                continue
            target = by_number.get(number)
            if target is None:
                continue
            locked = set(target.locked or [])
            changed = False
            overview = str(info.get("overview") or "").strip()[:MAX_OVERVIEW_CHARS]
            if overview and "overview" not in locked:
                target.overview = overview
                changed = True
            air_date = str(info.get("air_date") or info.get("airDate") or "").strip()[:32]
            if air_date and "premiere_date" not in locked and "air_date" not in locked:
                target.air_date = air_date
                target.premiere_date = air_date
                if not target.year and air_date[:4].isdigit():
                    target.year = int(air_date[:4])
                changed = True
            for field, key in (("poster", "poster_url"), ("backdrop", "backdrop_url")):
                url = str(info.get(key) or "").strip()
                if not url or field in locked or getattr(target, field):
                    continue
                if prefetched is not None:
                    image_key = prefetched.get(f"{target.id}:{field}")
                    if image_key:
                        setattr(target, field, image_key)
                        changed = True
                    continue
                data = await self._download_image(url)
                if data:
                    with contextlib.suppress(Exception):
                        setattr(
                            target,
                            field,
                            await asyncio.to_thread(self.ctx.images.import_bytes, data),
                        )
                        changed = True
            if changed:
                target.updated_at = utcnow()
                await session.flush()
                await self.ctx.search.index_item(session, target)

    async def _apply_episodes(
        self,
        session: AsyncSession,
        series: MediaItem,
        episodes: list[EpisodeInfo],
        *,
        force: bool = False,
        prefetched: dict[str, str | None] | None = None,
    ) -> None:
        rows = (
            (
                await session.execute(
                    select(MediaItem).where(
                        MediaItem.series_id == series.id,
                        MediaItem.kind == episode_kind(series.kind),
                    )
                )
            )
            .scalars()
            .all()
        )
        existing = {(ep.season_number, ep.episode_number): ep for ep in rows}
        for info in episodes:
            target = existing.get((info.season_number, info.episode_number))
            if target is None:
                continue
            locked = set(target.locked or [])
            changed = False
            if info.title and "title" not in locked:
                title = str(info.title).strip()[:512]
                if title:
                    target.title = title
                    target.sort_title = to_sort_title(title)
                    changed = True
            if info.overview and "overview" not in locked:
                target.overview = str(info.overview)[:MAX_OVERVIEW_CHARS]
                changed = True
            if info.air_date and "air_date" not in locked and "premiere_date" not in locked:
                air_date = str(info.air_date).strip()[:32]
                if air_date:
                    target.air_date = air_date
                    changed = True
            if info.still_url and "backdrop" not in locked and (force or not target.backdrop):
                if prefetched is not None:
                    image_key = prefetched.get(f"{target.id}:backdrop")
                    if image_key:
                        target.backdrop = image_key
                        changed = True
                else:
                    data = await self._download_image(info.still_url)
                    if data:
                        with contextlib.suppress(Exception):
                            target.backdrop = await asyncio.to_thread(self.ctx.images.import_bytes, data)
                            changed = True
            if changed:
                target.updated_at = utcnow()
                await session.flush()
                await self.ctx.search.index_item(session, target)

    # -- review queue ----------------------------------------------------------------

    async def mark_ignored(self, session: AsyncSession, item: MediaItem) -> None:
        rows = (
            (await session.execute(select(CandidateRow).where(CandidateRow.item_id == item.id)))
            .scalars()
            .all()
        )
        for row in rows:
            if row.status == "pending":
                row.status = "ignored"
        item.status = "ready"
        item.updated_at = utcnow()

    # -- provider cache helpers (used by providers via ctx.kv) --------------------------

    @staticmethod
    def _cache_storage_key(key: str) -> str:
        if len(key) <= 250:
            return key
        return "h:" + hashlib.sha256(key.encode("utf-8")).hexdigest()

    async def cache_get(self, session: AsyncSession, key: str) -> Any | None:
        row = await session.get(MetadataCache, self._cache_storage_key(key))
        if row is None:
            return None
        if row.expires_at is not None and as_utc(row.expires_at) <= utcnow():
            return None
        return row.payload

    async def cache_set(
        self, session: AsyncSession, key: str, provider: str, payload: Any, ttl_days: int = 7
    ) -> None:
        expires = utcnow() + timedelta(days=ttl_days)
        storage_key = self._cache_storage_key(key)
        await upsert_row(
            session,
            MetadataCache,
            {
                "key": storage_key,
                "provider": provider,
                "payload": payload,
                "expires_at": expires,
            },
            index_elements=[MetadataCache.key],
            update_columns=["provider", "payload", "expires_at"],
        )
