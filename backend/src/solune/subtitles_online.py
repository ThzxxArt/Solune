"""Online subtitle search / download and AI translation helpers."""

from __future__ import annotations

import asyncio
import hashlib
import re
import secrets
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import func, select

from .metadata import normalize_external_provider
from .models import ExternalId, MediaFile, MediaItem, MediaStream
from .subtitles import decode_subtitle_bytes, read_subtitle_file, subtitle_to_vtt

if TYPE_CHECKING:
    from .context import AppContext

logger = structlog.get_logger("solune.subtitles")

MAX_SUBTITLE_BYTES = 2 * 1024 * 1024
PROVIDER_TIMEOUT_SECONDS = 15.0
DOWNLOAD_TIMEOUT_SECONDS = 30.0
MAX_PROVIDER_RESULTS = 200
_FORMAT_BY_EXT = {"vtt": "vtt", "srt": "srt", "ass": "ass", "ssa": "ass"}


def _guess_format(filename: str, content: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext in _FORMAT_BY_EXT:
        return _FORMAT_BY_EXT[ext]
    if content.lstrip().upper().startswith("WEBVTT"):
        return "vtt"
    if "[Script Info]" in content[:2000] or "Dialogue:" in content[:4000]:
        return "ass"
    return "srt"


def _online_subtitle_stem(provider: str, result_id: str, file_id: str) -> str:
    """Deterministic, collision-resistant cache filename stem for an online subtitle."""

    identity = f"{provider}_{result_id}_{file_id}"
    safe_prefix = re.sub(r"[^a-zA-Z0-9._-]", "_", identity)[:64].strip("._") or "subtitle"
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12]
    return f"{safe_prefix}_{digest}"


class SubtitleSearchService:
    """Queries ``subtitle.provider`` plugins and installs downloaded tracks."""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        # Serialize the attach step of online subtitle downloads per media file: two concurrent
        # downloads of the same subtitle must update one external track instead of inserting
        # duplicate streams, while unrelated files should not block each other.
        self._attach_locks: dict[str, asyncio.Lock] = {}

    def providers(self) -> list[tuple[str, Any]]:
        out: list[tuple[str, Any]] = []
        for record in self.ctx.registry.list("subtitle.provider"):
            if hasattr(record.impl, "search") and hasattr(record.impl, "download"):
                out.append((record.name, record.impl))
        return out

    async def _query_context(self, db: Any, item: MediaItem, query: str | None) -> dict[str, Any]:
        context: dict[str, Any] = {
            "itemId": item.id,
            "kind": item.kind,
            "title": item.title,
            "originalTitle": item.original_title or "",
            "year": item.year,
            "query": (query or "").strip(),
            "seasonNumber": None,
            "episodeNumber": None,
            "imdbId": "",
            "tmdbId": "",
            "tvdbId": "",
        }

        async def collect(target_id: str) -> dict[str, str]:
            ext_rows = (
                (await db.execute(select(ExternalId).where(ExternalId.item_id == target_id))).scalars().all()
            )
            found: dict[str, str] = {}
            for row in ext_rows:
                key = normalize_external_provider(row.provider)
                if key in {"imdb", "tmdb", "tvdb"} and row.external_id:
                    found[key] = row.external_id
            return found

        if (item.kind or "").endswith(".episode") and item.series_id:
            series = await db.get(MediaItem, item.series_id)
            if series is not None:
                context["title"] = series.title
                context["originalTitle"] = series.original_title or ""
                context["year"] = series.year or item.year
                context["episodeTitle"] = item.title
                context["seasonNumber"] = item.season_number
                context["episodeNumber"] = item.episode_number
                ids = await collect(series.id)
                if item.id != series.id:
                    ids = {**(await collect(item.id)), **ids}
                context["tmdbId"] = ids.get("tmdb", "")
                context["imdbId"] = ids.get("imdb", "")
                context["tvdbId"] = ids.get("tvdb", "")
        else:
            ids = await collect(item.id)
            context["tmdbId"] = ids.get("tmdb", "")
            context["imdbId"] = ids.get("imdb", "")
            context["tvdbId"] = ids.get("tvdb", "")
        return context

    async def search(
        self, db: Any, item: MediaItem, *, query: str | None = None, language: str | None = None
    ) -> dict[str, Any]:
        context = await self._query_context(db, item, query)
        if language:
            context["language"] = language
        providers = self.providers()
        semaphore = asyncio.Semaphore(4)

        async def query_provider(name: str, impl: Any) -> tuple[str, list[Any] | None]:
            async with semaphore:
                try:
                    found = await asyncio.wait_for(impl.search(context), timeout=PROVIDER_TIMEOUT_SECONDS)
                except Exception as exc:
                    logger.warning("subtitle provider search failed", provider=name, error=str(exc))
                    return name, None
            try:
                return name, list(found or [])[:MAX_PROVIDER_RESULTS]
            except Exception as exc:
                logger.warning("subtitle provider search failed", provider=name, error=str(exc))
                return name, None

        provider_results = await asyncio.gather(*(query_provider(name, impl) for name, impl in providers))
        results: list[dict[str, Any]] = []
        searched: list[str] = []
        for name, found_items in provider_results:
            if found_items is None:
                continue
            searched.append(name)
            for entry in found_items:
                if not isinstance(entry, dict):
                    continue
                try:
                    downloads = int(entry.get("downloads") or 0)
                except (TypeError, ValueError, OverflowError):
                    downloads = 0
                result = {
                    "provider": name,
                    "id": str(entry.get("id") or ""),
                    "title": str(entry.get("title") or context["title"])[:255],
                    "language": str(entry.get("language") or "")[:32],
                    "release": str(entry.get("release") or "")[:255],
                    "format": str(entry.get("format") or "")[:16],
                    "downloads": downloads,
                    "payload": entry.get("payload") if isinstance(entry.get("payload"), dict) else {},
                }
                if result["id"]:
                    results.append(result)
        results.sort(key=lambda row: row["downloads"], reverse=True)
        return {"items": results[:60], "providers": searched, "query": context["query"] or context["title"]}

    async def download(
        self,
        db: Any,
        item: MediaItem,
        *,
        provider: str,
        result_id: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        impl = next((impl for name, impl in self.providers() if name == provider), None)
        if impl is None:
            raise LookupError("字幕提供方不存在或未启用")
        file = (
            (
                await db.execute(
                    select(MediaFile)
                    .where(MediaFile.item_id == item.id, MediaFile.missing_at.is_(None))
                    .order_by(MediaFile.added_at)
                    .limit(1)
                )
            )
            .scalars()
            .first()
        )
        if file is None:
            raise ValueError("该条目没有可挂载字幕的媒体文件")
        downloaded = await asyncio.wait_for(
            impl.download(result_id, payload or {}), timeout=DOWNLOAD_TIMEOUT_SECONDS
        )
        if not isinstance(downloaded, dict):
            raise RuntimeError("字幕提供方返回了无效内容")
        raw = downloaded.get("content")
        if isinstance(raw, (bytes, bytearray)) and len(raw) > MAX_SUBTITLE_BYTES:
            raise RuntimeError("字幕内容超过 2 MiB 大小限制")
        if isinstance(raw, str) and len(raw.encode("utf-8", errors="replace")) > MAX_SUBTITLE_BYTES:
            raise RuntimeError("字幕内容超过 2 MiB 大小限制")
        text = decode_subtitle_bytes(bytes(raw)) if isinstance(raw, (bytes, bytearray)) else str(raw or "")
        if not text.strip():
            raise RuntimeError("字幕内容为空")
        filename = str(downloaded.get("filename") or f"{provider}_{result_id}.srt")[:255]
        fmt = _guess_format(filename, text)
        language = str(downloaded.get("language") or "")[:32]
        label = str(downloaded.get("title") or language or provider)[:255]
        encoded = text.encode("utf-8")
        if len(encoded) > MAX_SUBTITLE_BYTES:
            raise RuntimeError("字幕内容超过 2 MiB 大小限制")
        target_dir = self.ctx.settings.cache_dir / "subtitles" / "online"
        target_dir.mkdir(parents=True, exist_ok=True)
        safe_id = _online_subtitle_stem(provider, result_id, file.id)
        target = target_dir / f"{safe_id}.{fmt}"
        tmp = target.with_name(f"{target.name}.{secrets.token_hex(4)}.tmp")
        try:
            await asyncio.to_thread(tmp.write_bytes, encoded)
            await asyncio.to_thread(tmp.replace, target)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
        attach_lock = self._attach_locks.get(file.id)
        if attach_lock is None:
            attach_lock = asyncio.Lock()
            self._attach_locks[file.id] = attach_lock
        try:
            async with attach_lock:
                max_idx = (
                    await db.execute(
                        select(func.coalesce(func.max(MediaStream.idx), 0)).where(
                            MediaStream.file_id == file.id
                        )
                    )
                ).scalar_one()
                existing = (
                    (
                        await db.execute(
                            select(MediaStream).where(
                                MediaStream.file_id == file.id,
                                MediaStream.kind == "subtitle",
                                MediaStream.is_external.is_(True),
                                MediaStream.path == str(target),
                            )
                        )
                    )
                    .scalars()
                    .first()
                )
                if existing is not None:
                    existing.codec = fmt
                    existing.language = language
                    existing.title = label
                    existing.format = fmt
                    await db.commit()
                    await db.refresh(existing)
                    stream = existing
                else:
                    stream = MediaStream(
                        file_id=file.id,
                        idx=int(max_idx or 0) + 1,
                        kind="subtitle",
                        codec=fmt,
                        language=language,
                        title=label,
                        is_external=True,
                        path=str(target),
                        format=fmt,
                    )
                    db.add(stream)
                    await db.commit()
                    await db.refresh(stream)
        finally:
            if len(self._attach_locks) > 256:
                for key in list(self._attach_locks):
                    if key != file.id and not self._attach_locks[key].locked():
                        self._attach_locks.pop(key, None)
        return {
            "streamId": stream.id,
            "title": label,
            "language": language,
            "format": fmt,
            "provider": provider,
        }

    async def load_stream_vtt(self, db: Any, stream: MediaStream) -> str | None:
        """Return the WebVTT text for an external or embedded subtitle stream."""

        file = await db.get(MediaFile, stream.file_id)
        if file is None:
            return None
        if stream.is_external and stream.path:
            from .api.media import resolve_external_subtitle_path

            path = await resolve_external_subtitle_path(self.ctx, file, stream, db)
            if path is None or not path.is_file():
                return None
            try:
                raw = await asyncio.to_thread(read_subtitle_file, path)
            except (OSError, ValueError):
                return None
            return subtitle_to_vtt(decode_subtitle_bytes(raw), stream.format or path.suffix.lstrip("."))
        from .api.media import _extract_embedded_subtitle, _file_stamp

        source = await self.ctx.storages.path_for(db, file)
        if not source.is_file():
            return None
        cache_path = (
            self.ctx.settings.cache_dir / "subtitles" / f"{file.id}_{stream.idx}_{_file_stamp(file)}.vtt"
        )
        return await _extract_embedded_subtitle(self.ctx, source, stream.idx, cache_path)


def _clean_terms(value: Any, limit: int, max_length: int = 100) -> list[str]:
    if isinstance(value, str):
        raw_values: list[Any] = [value]
    elif isinstance(value, (list, tuple, set)):
        raw_values = list(value)
    else:
        raw_values = []
    out: list[str] = []
    for entry in raw_values:
        if isinstance(entry, bool) or not isinstance(entry, (str, int, float)):
            continue
        text = str(entry).strip()[:max_length]
        if text and text not in out:
            out.append(text)
        if len(out) >= limit:
            break
    return out


def _clean_year(value: Any) -> int | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        year = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return year if 1800 <= year <= 2200 else None


class AssistantService:
    """Natural-language search interpretation with a graceful local fallback."""

    KIND_WORDS = {
        "movie": ("电影", "影片", "movie", "movies", "film", "films"),
        "series": ("电视剧", "剧集", "美剧", "日剧", "韩剧", "国产剧", "series", "tv", "shows"),
        "variety": ("综艺", "variety"),
        "short_drama": ("短剧",),
        "short_video": ("短视频", "shorts"),
        "music": ("音乐", "专辑", "歌曲", "music", "songs", "albums"),
        "photo": ("图片", "相册", "照片", "photo", "photos"),
    }
    _FILLER_WORDS = ("想看", "想找", "推荐", "一些", "类似", "关于", "有关")
    _YEAR_BOUNDARY = r"(?=年|$|[\s,，。;；、/|!！?？()（）\[\]【】]|[-–—~～至到])"
    _YEAR_TOKEN = rf"(?<![A-Za-z0-9])((?:19|20)\d{{2}})(?!\d){_YEAR_BOUNDARY}"
    _YEAR_SPAN_RE = re.compile(
        rf"(?<![A-Za-z0-9])(?:19|20)\d{{2}}(?!\d){_YEAR_BOUNDARY}\s*年?"
        rf"(?:\s*(?:-|–|—|~|～|至|到)\s*(?:19|20)\d{{2}}(?!\d){_YEAR_BOUNDARY}\s*年?)?"
    )

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx

    def providers(self) -> list[tuple[str, Any]]:
        out: list[tuple[str, Any]] = []
        for record in self.ctx.registry.list("search.assistant"):
            if hasattr(record.impl, "interpret"):
                out.append((record.name, record.impl))
        return out

    @staticmethod
    def _contains_words(lowered: str, words: tuple[str, ...]) -> bool:
        for word in words:
            escaped = re.escape(word)
            if word.isascii():
                if re.search(rf"(?<![a-z0-9]){escaped}(?![a-z0-9])", lowered):
                    return True
            elif word in lowered:
                return True
        return False

    def _strip_query_words(self, text: str) -> str:
        words = {word for group in self.KIND_WORDS.values() for word in group} | set(self._FILLER_WORDS)
        parts: list[str] = []
        for word in sorted(words, key=len, reverse=True):
            escaped = re.escape(word)
            if word.isascii():
                parts.append(rf"(?<![a-z0-9]){escaped}(?![a-z0-9])")
            else:
                parts.append(escaped)
        if not parts:
            return text
        return re.sub("|".join(parts), " ", text, flags=re.IGNORECASE)

    def local_interpret(self, query: str) -> dict[str, Any]:
        text = (query or "").strip()
        kinds: list[str] = []
        lowered = text.lower()
        for kind, words in self.KIND_WORDS.items():
            if self._contains_words(lowered, words):
                kinds.append(kind)
        years = sorted({int(value) for value in re.findall(self._YEAR_TOKEN, text)})
        year_from = years[0] if years else None
        year_to = years[-1] if len(years) > 1 else None
        without_years = self._YEAR_SPAN_RE.sub(" ", text)
        if without_years != text:
            # Drop a dangling 的 left behind after removing a year phrase (e.g. "2019年的科幻").
            without_years = re.sub(r"(^|\s)的(?=\S)", r"\1", without_years)
        cleaned = self._strip_query_words(without_years)
        keywords = [
            part.strip()[:100] for part in re.split(r"[\s,，。;；!！?？、/|]+", cleaned) if part.strip()
        ]
        keywords = keywords[:6]
        explanation = f"本地理解：关键词「{' '.join(keywords) or text}」"
        if kinds:
            explanation += f"，类型 {'/'.join(kinds)}"
        if year_from:
            explanation += f"，年份 {year_from}" + (
                f"–{year_to}" if year_to and year_to != year_from else " 起"
            )
        return {
            "provider": "local",
            "keywords": keywords[:6],
            "kinds": kinds,
            "genres": [],
            "yearFrom": year_from,
            "yearTo": year_to,
            "explanation": explanation,
        }

    async def interpret(self, query: str) -> dict[str, Any]:
        for name, impl in self.providers():
            try:
                result = await asyncio.wait_for(impl.interpret(query), timeout=PROVIDER_TIMEOUT_SECONDS)
            except Exception as exc:
                logger.warning("search assistant failed", provider=name, error=str(exc))
                continue
            if isinstance(result, dict) and any(
                key in result for key in ("keywords", "kinds", "genres", "yearFrom", "yearTo")
            ):
                year_from = _clean_year(result.get("yearFrom"))
                year_to = _clean_year(result.get("yearTo"))
                if year_from is not None and year_to is not None and year_from > year_to:
                    year_from, year_to = year_to, year_from
                normalized = {
                    "provider": name,
                    "keywords": _clean_terms(result.get("keywords"), 8),
                    "kinds": _clean_terms(result.get("kinds"), 4, 64),
                    "genres": _clean_terms(result.get("genres"), 6, 64),
                    "yearFrom": year_from,
                    "yearTo": year_to,
                    "explanation": str(result.get("explanation") or "").strip()[:500],
                }
                if (
                    normalized["keywords"]
                    or normalized["kinds"]
                    or normalized["genres"]
                    or year_from is not None
                    or year_to is not None
                ):
                    return normalized
        return self.local_interpret(query)
