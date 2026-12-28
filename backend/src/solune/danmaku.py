"""Danmaku (弹幕) aggregation service backed by ``danmaku.provider`` plugins."""

from __future__ import annotations

import asyncio
import itertools
import math
import time
from collections import OrderedDict
from typing import TYPE_CHECKING, Any

import structlog

from .models import MediaItem

if TYPE_CHECKING:
    from .context import AppContext

logger = structlog.get_logger("solune.danmaku")

MAX_COMMENTS = 8000
MAX_PROVIDER_ITEMS = MAX_COMMENTS * 2
PROVIDER_TIMEOUT_SECONDS = 15.0
CACHE_TTL = 600.0
MAX_CACHE_ENTRIES = 128


def normalize_comment(raw: Any) -> dict[str, Any] | None:
    """Normalize provider comments to ``{time, mode, color, text}``."""

    if not isinstance(raw, dict):
        return None
    text = str(raw.get("text") or raw.get("content") or "").strip()
    if not text or len(text) > 300:
        return None
    try:
        when = float(raw.get("time") if raw.get("time") is not None else raw.get("t", 0))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(when) or when < 0 or when > 24 * 3600:
        return None
    try:
        mode = int(raw.get("mode") or raw.get("m") or 1)
    except (TypeError, ValueError, OverflowError):
        mode = 1
    if mode < 1 or mode > 6:
        mode = 1
    color_raw = raw.get("color", raw.get("c", 0xFFFFFF))
    if isinstance(color_raw, str):
        color_text = color_raw.strip()
        prefixed = color_text.startswith("#")
        digits = color_text.lstrip("#")
        try:
            if prefixed and len(digits) == 3 and all(c in "0123456789abcdefABCDEF" for c in digits):
                color = int(digits * 2, 16)
            elif prefixed or digits.lower().startswith("0x") or any(c in "abcdefABCDEF" for c in digits):
                color = int(digits, 16)
            else:
                color = int(digits) if digits else 0xFFFFFF
        except (TypeError, ValueError, OverflowError):
            color = 0xFFFFFF
    else:
        if isinstance(color_raw, float) and not math.isfinite(color_raw):
            color = 0xFFFFFF
        else:
            try:
                color = int(color_raw or 0)
            except (TypeError, ValueError, OverflowError):
                color = 0xFFFFFF
    color = max(0, min(0xFFFFFF, color))
    return {"time": round(when, 3), "mode": mode, "color": color, "text": text}


class DanmakuService:
    """Fetches comments from all enabled providers and merges/deduplicates them."""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self._cache: OrderedDict[tuple[str, tuple[str, ...]], tuple[float, list[dict[str, Any]]]] = (
            OrderedDict()
        )
        self._locks: dict[tuple[Any, ...], asyncio.Lock] = {}

    async def context_for(self, db: Any, item: MediaItem) -> dict[str, Any]:
        context: dict[str, Any] = {
            "itemId": item.id,
            "kind": item.kind,
            "title": item.title,
            "originalTitle": item.original_title or "",
            "year": item.year,
            "episodeTitle": "",
            "seasonNumber": None,
            "episodeNumber": None,
            "airDate": item.air_date,
        }
        if (item.kind or "").endswith(".episode") and item.series_id:
            series = await db.get(MediaItem, item.series_id)
            if series is not None:
                context["title"] = series.title
                context["originalTitle"] = series.original_title or ""
                context["year"] = series.year or item.year
            context["episodeTitle"] = item.title
            context["seasonNumber"] = item.season_number
            context["episodeNumber"] = item.episode_number
        return context

    def providers(self) -> list[tuple[str, Any]]:
        out: list[tuple[str, Any]] = []
        for record in self.ctx.registry.list("danmaku.provider"):
            if hasattr(record.impl, "fetch_comments"):
                out.append((record.name, record.impl))
        return out

    async def fetch(self, db: Any, item: MediaItem, *, refresh: bool = False) -> dict[str, Any]:
        providers = self.providers()
        signature = tuple((name, id(impl)) for name, impl in providers)
        cache_key = (item.id, signature)
        now = time.monotonic()
        cached = self._cache.get(cache_key)
        if cached is not None and not refresh and now - cached[0] < CACHE_TTL:
            self._cache.move_to_end(cache_key)
            return {
                "itemId": item.id,
                "comments": cached[1],
                "count": len(cached[1]),
                "providers": ["cache"],
                "cached": True,
            }
        lock = self._locks.get(cache_key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[cache_key] = lock
        try:
            async with lock:
                # Another request may have populated the cache while we waited for the lock.
                now = time.monotonic()
                cached = self._cache.get(cache_key)
                if cached is not None and not refresh and now - cached[0] < CACHE_TTL:
                    self._cache.move_to_end(cache_key)
                    return {
                        "itemId": item.id,
                        "comments": cached[1],
                        "count": len(cached[1]),
                        "providers": ["cache"],
                        "cached": True,
                    }
                return await self._fetch_with_providers(db, item, providers, cache_key, now, cached)
        finally:
            if len(self._locks) > 256:
                for key in list(self._locks):
                    if key != cache_key and not self._locks[key].locked():
                        self._locks.pop(key, None)

    async def _fetch_with_providers(
        self,
        db: Any,
        item: MediaItem,
        providers: list[tuple[str, Any]],
        cache_key: tuple[str, tuple[tuple[str, int], ...]],
        now: float,
        cached: tuple[float, list[dict[str, Any]]] | None,
    ) -> dict[str, Any]:
        context = await self.context_for(db, item)
        semaphore = asyncio.Semaphore(4)

        async def query_provider(name: str, impl: Any) -> tuple[str, list[dict[str, Any]], bool]:
            async with semaphore:
                try:
                    raw_list = await asyncio.wait_for(
                        impl.fetch_comments(context), timeout=PROVIDER_TIMEOUT_SECONDS
                    )
                    if raw_list is None:
                        iterator: Any = iter(())
                    else:
                        iterator = iter(raw_list)
                    normalized_items: list[dict[str, Any]] = []
                    for raw in itertools.islice(iterator, MAX_PROVIDER_ITEMS):
                        try:
                            comment = normalize_comment(raw)
                        except Exception:
                            # One malformed entry must never discard the rest of a provider batch.
                            continue
                        if comment is not None:
                            normalized_items.append(comment)
                    return name, normalized_items, True
                except Exception as exc:  # providers must never break playback
                    logger.warning("danmaku provider failed", provider=name, error=str(exc))
                    return name, [], False

        provider_results = await asyncio.gather(*(query_provider(name, impl) for name, impl in providers))
        merged: list[dict[str, Any]] = []
        used: list[str] = []
        seen: set[tuple[float, str]] = set()
        succeeded = 0
        for name, normalized_items, ok in provider_results:
            if not ok:
                continue
            succeeded += 1
            if not normalized_items:
                continue
            used.append(name)
            for comment in normalized_items:
                key = (comment["time"], comment["text"])
                if key in seen:
                    continue
                seen.add(key)
                merged.append(comment)
        if succeeded == 0 and providers and cached is not None:
            # All configured providers failed: keep serving the last known-good snapshot instead
            # of replacing it with an empty result that would be cached for ten minutes.
            if cache_key in self._cache:
                self._cache.move_to_end(cache_key)
            return {
                "itemId": item.id,
                "comments": cached[1],
                "count": len(cached[1]),
                "providers": ["cache"],
                "cached": True,
            }
        merged.sort(key=lambda c: c["time"])
        comments = merged[:MAX_COMMENTS]
        if succeeded > 0 or not providers:
            self._cache[cache_key] = (now, comments)
            self._cache.move_to_end(cache_key)
            while len(self._cache) > MAX_CACHE_ENTRIES:
                self._cache.popitem(last=False)
        return {
            "itemId": item.id,
            "comments": comments,
            "count": len(comments),
            "providers": used,
            "cached": False,
        }
