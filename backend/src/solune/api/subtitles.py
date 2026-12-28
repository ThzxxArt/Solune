"""Online subtitle search / download and AI subtitle translation endpoints."""

from __future__ import annotations

import asyncio
import contextlib
import secrets
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from ..access import item_accessible
from ..models import MediaFile, MediaItem, MediaStream
from .deps import CtxDep, CurrentUser, DbDep, RawToken, api_error
from .media import resolve_external_subtitle_path

router = APIRouter(tags=["subtitles"])

MAX_TRANSLATION_BYTES = 5 * 1024 * 1024
TRANSLATE_TIMEOUT_SECONDS = 60.0


class SubtitleDownloadRequest(BaseModel):
    provider: str = Field(min_length=1, max_length=64)
    resultId: str = Field(min_length=1, max_length=256)
    payload: dict[str, Any] = Field(default_factory=dict)


class SubtitleTranslateRequest(BaseModel):
    targetLanguage: str = Field(default="zh-Hans", min_length=2, max_length=32)
    force: bool = False


async def _subtitle_source_stamp(ctx: CtxDep, db: DbDep, stream: MediaStream, file: MediaFile) -> str:
    """Cheap fingerprint of the underlying subtitle text so updated tracks re-translate."""

    try:
        if stream.is_external and stream.path:
            path = await resolve_external_subtitle_path(ctx, file, stream, db)
            if path is None:
                return "missing"
            stat = path.stat()
            return f"{stat.st_size:x}-{stat.st_mtime_ns:x}"
        return f"{int(file.size or 0):x}-{int(float(file.mtime or 0) * 1_000_000):x}-{stream.idx}"
    except (OSError, ValueError):
        return "missing"


def _translation_lock(ctx: CtxDep, stream_id: str, safe_lang: str) -> asyncio.Lock:
    key = f"translate:{stream_id}:{safe_lang}"
    lock = ctx.subtitle_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        ctx.subtitle_locks[key] = lock
    return lock


@router.get("/items/{item_id}/subtitles/search")
async def search_subtitles(
    item_id: str,
    user: CurrentUser,
    ctx: CtxDep,
    db: DbDep,
    query: str | None = Query(default=None, max_length=200),
    language: str | None = Query(default=None, max_length=16),
) -> dict[str, Any]:
    item = await db.get(MediaItem, item_id)
    if item is None or item.deleted_at is not None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "条目不存在")
    result = await ctx.subtitle_search.search(db, item, query=query, language=language)
    result["itemId"] = item.id
    return result


@router.post("/items/{item_id}/subtitles/download")
async def download_subtitle(
    item_id: str,
    body: SubtitleDownloadRequest,
    user: CurrentUser,
    ctx: CtxDep,
    db: DbDep,
    raw_token: RawToken,
) -> dict[str, Any]:
    item = await db.get(MediaItem, item_id)
    if item is None or item.deleted_at is not None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "条目不存在")
    try:
        stream = await ctx.subtitle_search.download(
            db, item, provider=body.provider, result_id=body.resultId, payload=body.payload
        )
    except LookupError as exc:
        raise api_error(404, "subtitle_provider_missing", str(exc)) from None
    except ValueError as exc:
        raise api_error(422, "not_playable", str(exc)) from None
    except Exception as exc:
        raise api_error(502, "subtitle_download_failed", f"字幕下载失败：{exc}") from None
    stream["url"] = (
        f"{ctx.settings.base_path}/api/v1/media/subtitles/{stream['streamId']}?token={quote(raw_token)}"
    )
    return {"subtitle": stream}


@router.post("/media/subtitles/{stream_id}/translate")
async def translate_subtitle(
    stream_id: str,
    body: SubtitleTranslateRequest,
    user: CurrentUser,
    ctx: CtxDep,
    db: DbDep,
) -> dict[str, Any]:
    stream = await db.get(MediaStream, stream_id)
    if stream is None or stream.kind != "subtitle":
        raise api_error(404, "not_found", "字幕不存在")
    file = await db.get(MediaFile, stream.file_id)
    item = await db.get(MediaItem, file.item_id) if file is not None else None
    if (
        file is None
        or file.missing_at is not None
        or item is None
        or not await item_accessible(db, item, user)
    ):
        raise api_error(404, "not_found", "字幕不存在")
    providers = [
        (record.name, record.impl)
        for record in ctx.registry.list("subtitle.processor")
        if hasattr(record.impl, "translate_vtt")
    ]
    if not providers:
        raise api_error(422, "translate_unavailable", "没有可用的字幕翻译插件（请启用 AI 插件并配置模型）")
    cache_dir = ctx.settings.cache_dir / "subtitles" / "translated"
    cache_dir.mkdir(parents=True, exist_ok=True)
    safe_lang = "".join(ch for ch in body.targetLanguage if ch.isalnum() or ch in "-_")[:24] or "zh"
    # Serialize translations for one stream/language so concurrent viewers share one provider call
    # and an older source revision can never overwrite or prune a newer cache entry.
    async with _translation_lock(ctx, stream.id, safe_lang):
        stamp = await _subtitle_source_stamp(ctx, db, stream, file)
        cache_path: Path = cache_dir / f"{stream.id}_{safe_lang}_{stamp}.vtt"
        if cache_path.is_file() and not body.force:
            try:
                raw_cached = await asyncio.to_thread(cache_path.read_bytes)
                if len(raw_cached) > MAX_TRANSLATION_BYTES:
                    with contextlib.suppress(OSError):
                        cache_path.unlink()
                elif raw_cached:
                    return {
                        "vtt": raw_cached.decode("utf-8", errors="replace"),
                        "language": body.targetLanguage,
                        "provider": "cache",
                        "cached": True,
                    }
            except OSError:
                pass
        vtt = await ctx.subtitle_search.load_stream_vtt(db, stream)
        if not vtt:
            raise api_error(422, "subtitle_missing", "字幕内容不可用或无法提取")
        if len(vtt.encode("utf-8", errors="replace")) > MAX_TRANSLATION_BYTES:
            raise api_error(422, "subtitle_too_large", "字幕内容超过 5 MiB 大小限制")
        provider_name = ""
        translated: str | None = None
        provider_errors = 0
        for name, impl in providers:
            try:
                value = await asyncio.wait_for(
                    impl.translate_vtt(vtt, body.targetLanguage), timeout=TRANSLATE_TIMEOUT_SECONDS
                )
            except Exception:
                provider_errors += 1
                continue
            if isinstance(value, str) and value.strip():
                translated = value
                provider_name = name
                break
        if not translated:
            if provider_errors:
                raise api_error(502, "translate_failed", "字幕翻译失败，请检查 AI 插件配置")
            raise api_error(
                422, "translate_unavailable", "字幕翻译插件尚未配置（请在插件中心配置 AI 模型 API Key）"
            )
        if not translated.lstrip().upper().startswith("WEBVTT"):
            translated = "WEBVTT\n\n" + translated.lstrip()
        encoded = translated.encode("utf-8")
        if len(encoded) > MAX_TRANSLATION_BYTES:
            raise api_error(502, "translate_too_large", "翻译后的字幕超过 5 MiB 大小限制")
        latest_stamp = await _subtitle_source_stamp(ctx, db, stream, file)
        if latest_stamp == stamp:
            tmp = cache_path.with_name(f"{cache_path.name}.{secrets.token_hex(4)}.tmp")
            try:
                await asyncio.to_thread(tmp.write_bytes, encoded)
                await asyncio.to_thread(tmp.replace, cache_path)
            finally:
                if tmp.exists():
                    with contextlib.suppress(OSError):
                        tmp.unlink()
            # Drop stale translations for previous content of the same stream/language, but never
            # remove a file written later by another process/request.
            try:
                written_mtime_ns = cache_path.stat().st_mtime_ns
            except OSError:
                written_mtime_ns = None
            for stale in cache_dir.glob(f"{stream.id}_{safe_lang}_*.vtt"):
                if stale == cache_path:
                    continue
                try:
                    if written_mtime_ns is not None and stale.stat().st_mtime_ns > written_mtime_ns:
                        continue
                    stale.unlink()
                except OSError:
                    continue
    return {"vtt": translated, "language": body.targetLanguage, "provider": provider_name, "cached": False}
