"""Media delivery endpoints: images, photos, direct streams, HLS and subtitles."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import re
import secrets
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response
from sqlalchemy import or_, select

from ..access import filter_accessible_items, item_accessible
from ..images import VALID_SIZES, is_valid_image_key
from ..models import (
    MediaCredit,
    MediaFile,
    MediaItem,
    MediaStream,
    Person,
    PlaybackSession,
    Storage,
    User,
)
from ..playback import file_stream_response
from ..storage import safe_join
from ..subtitles import MAX_SUBTITLE_BYTES, subtitle_to_ass_file, subtitle_to_vtt_file
from .deps import CtxDep, CurrentUser, DbDep, OptionalUser, api_error

router = APIRouter(prefix="/media", tags=["media"])

_HLS_FILE_RE = re.compile(r"^(index\.m3u8|init\.mp4|seg_\d+\.m4s)$")
_IMMUTABLE = {"Cache-Control": "private, max-age=31536000, immutable"}
_NO_STORE = {"Cache-Control": "no-store"}
_SUBTITLE_CACHE = {"Cache-Control": "private, no-cache"}


async def resolve_external_subtitle_path(
    ctx: CtxDep, file: MediaFile, stream: MediaStream, db: Any = None
) -> Path | None:
    """Resolve an external subtitle path only inside its media root / managed cache directories."""

    raw = str(stream.path or "")
    if not raw or "\x00" in raw:
        return None
    try:
        raw_path = Path(raw)
        if raw_path.is_absolute():
            target = raw_path.resolve()
        else:
            target = safe_join(Path(str(file.root_path)).expanduser(), raw).resolve()
    except (OSError, ValueError):
        return None
    roots: list[Path] = []
    storage_id = str(getattr(file, "storage_id", "") or "local")
    is_local = storage_id in ("", "local")
    if not is_local and db is not None:
        try:
            storage = await db.get(Storage, storage_id)
            if storage is not None and str(getattr(storage, "plugin_id", "") or "local") in ("", "local"):
                is_local = True
        except Exception:
            pass
    if is_local:
        with contextlib.suppress(OSError):
            roots.append(Path(str(file.root_path)).expanduser().resolve())
    else:
        with contextlib.suppress(Exception):
            roots.append(Path(ctx.storages.cache_root).resolve())
    with contextlib.suppress(Exception):
        roots.append((ctx.settings.cache_dir / "subtitles" / "online").resolve())
    for root in roots:
        if target == root or root in target.parents:
            return target
    return None


async def _image_key_accessible(db: DbDep, key: str, user: object | None) -> bool:
    """Whether a scraped image belongs to at least one item the viewer may access.

    Anonymous viewers only see images of public-library items rated <= 6; signed-in
    users are checked against library visibility and their parental limit as well, so
    knowing a content hash can never bypass access control.
    """

    public_only = user is None
    rows = (
        (
            await db.execute(
                select(MediaItem).where(
                    MediaItem.deleted_at.is_(None),
                    or_(MediaItem.poster == key, MediaItem.backdrop == key, MediaItem.logo == key),
                )
            )
        )
        .scalars()
        .all()
    )
    if rows and await filter_accessible_items(db, list(rows), user, public_only=public_only):
        return True
    # Cast portraits are stored on Person.avatar and may be fetched by viewers who can
    # access at least one item the person is credited on. Use an IN subquery instead of
    # SELECT DISTINCT over the item row (PostgreSQL JSON columns have no equality operator).
    person_ids = (await db.execute(select(Person.id).where(Person.avatar == key))).scalars().all()
    if not person_ids:
        return False
    credited_subquery = select(MediaCredit.item_id).where(MediaCredit.person_id.in_(person_ids))
    credited_items = (
        (
            await db.execute(
                select(MediaItem).where(MediaItem.id.in_(credited_subquery), MediaItem.deleted_at.is_(None))
            )
        )
        .scalars()
        .all()
    )
    if not credited_items:
        return False
    return bool(await filter_accessible_items(db, list(credited_items), user, public_only=public_only))


@router.get("/images/{key}")
async def get_image(key: str, user: OptionalUser, ctx: CtxDep, db: DbDep, size: str = "md") -> Response:
    if not is_valid_image_key(key) or size not in VALID_SIZES:
        raise api_error(404, "image_not_found", "图片不存在")
    if not await _image_key_accessible(db, key, user):
        raise api_error(404, "image_not_found", "图片不存在")
    path = await asyncio.to_thread(ctx.images.ensure_variant, key, size)
    if path is None or not path.is_file():
        raise api_error(404, "image_not_found", "图片不存在")
    return FileResponse(path, media_type="image/jpeg", headers=_IMMUTABLE)


@router.get("/photos/{file_id}")
async def get_photo(
    file_id: str, request: Request, user: OptionalUser, ctx: CtxDep, db: DbDep, size: str = "md"
) -> Response:
    if size not in VALID_SIZES:
        raise api_error(404, "image_not_found", "图片不存在")
    file = await db.get(MediaFile, file_id)
    if file is None or file.missing_at is not None:
        raise api_error(404, "image_not_found", "图片不存在")
    item = await db.get(MediaItem, file.item_id)
    if (
        item is None
        or not (item.kind or "").endswith(".image")
        or not await item_accessible(db, item, user, public_only=user is None)
    ):
        raise api_error(404, "image_not_found", "图片不存在")
    source = await ctx.storages.path_for(db, file)
    if not source.is_file():
        raise api_error(404, "file_missing", "图片文件不存在")
    if size == "orig":
        return file_stream_response(request, source)
    variant = await asyncio.to_thread(ctx.images.photo_variant, file.id, source, size)
    if variant is None or not variant.is_file():
        raise api_error(404, "image_not_found", "图片处理失败")
    return FileResponse(variant, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/files/{file_id}/stream")
async def stream_file(file_id: str, request: Request, user: CurrentUser, ctx: CtxDep, db: DbDep) -> Response:
    file = await db.get(MediaFile, file_id)
    if file is None or file.missing_at is not None:
        raise api_error(404, "file_not_found", "媒体文件不存在")
    item = await db.get(MediaItem, file.item_id)
    if item is None or not await item_accessible(db, item, user):
        raise api_error(404, "file_not_found", "媒体文件不存在")
    source = await ctx.storages.path_for(db, file)
    if not source.is_file():
        raise api_error(404, "file_missing", "媒体文件不存在，可能已被移动或删除")
    return file_stream_response(request, source)


@router.get("/hls/{session_id}/{token}/{file_path:path}")
async def get_hls_file(session_id: str, token: str, file_path: str, ctx: CtxDep, db: DbDep) -> Response:
    if not _HLS_FILE_RE.fullmatch(file_path):
        raise api_error(404, "not_found", "文件不存在")
    playback = await db.get(PlaybackSession, session_id)
    if (
        playback is None
        or playback.status != "active"
        or not playback.hls_dir
        or not hmac.compare_digest(playback.token, token)
    ):
        raise api_error(404, "session_not_found", "播放会话不存在或已结束")
    owner = await db.get(User, playback.user_id)
    if owner is None or owner.disabled:
        raise api_error(404, "session_not_found", "播放会话不存在或已结束")
    item_id = playback.item_id
    if not item_id:
        media_file = await db.get(MediaFile, playback.file_id)
        item_id = media_file.item_id if media_file is not None else None
    item = await db.get(MediaItem, item_id) if item_id else None
    if item is None or item.deleted_at is not None or not await item_accessible(db, item, owner):
        raise api_error(404, "session_not_found", "播放会话不存在或已结束")
    base_dir = (ctx.settings.transcodes_dir / session_id).resolve()
    try:
        target = safe_join(base_dir, file_path)
    except ValueError:
        raise api_error(404, "not_found", "文件不存在") from None
    if not target.is_file():
        raise api_error(404, "not_ready", "分片尚未生成")
    ctx.transcode.touch(session_id)
    if file_path.endswith(".m3u8"):
        return FileResponse(target, media_type="application/vnd.apple.mpegurl", headers=_NO_STORE)
    return FileResponse(target, media_type="video/mp4", headers=_NO_STORE)


def _lang_from_name(name: str) -> str:
    low = name.lower()
    if any(k in low for k in ("zh-hant", "cht", ".tc", "繁", "zh-tw")):
        return "zh-Hant"
    if any(k in low for k in ("zh-hans", "chs", ".sc", "简", "zh-cn", "chi")):
        return "zh-Hans"
    return ""


def _file_stamp(file: MediaFile) -> str:
    """Cache stamp sensitive to sub-second mtime and size changes."""

    return f"{int(file.size or 0):x}-{int(float(file.mtime or 0) * 1_000_000):x}"


class _SubtitleExtractionTooLarge(Exception):
    pass


async def _read_limited_stream(stream: asyncio.StreamReader, limit: int) -> bytes:
    chunks: list[bytes] = []
    size = 0
    while True:
        chunk = await stream.read(65536)
        if not chunk:
            break
        size += len(chunk)
        if size > limit:
            raise _SubtitleExtractionTooLarge
        chunks.append(chunk)
    return b"".join(chunks)


async def _kill_process(proc: asyncio.subprocess.Process) -> None:
    with contextlib.suppress(ProcessLookupError):
        proc.kill()
    with contextlib.suppress(Exception):
        await proc.wait()


def _read_cached_subtitle(cache_path: Path) -> str | None:
    if not cache_path.is_file():
        return None
    try:
        cached_bytes = cache_path.read_bytes() if cache_path.stat().st_size <= MAX_SUBTITLE_BYTES else b""
    except OSError:
        return None
    if not cached_bytes:
        with contextlib.suppress(OSError):
            cache_path.unlink()
        return None
    cached = cached_bytes.decode("utf-8", errors="replace")
    return cached if cached.strip() else None


def _subtitle_cache_lock(ctx: CtxDep, cache_path: Path) -> asyncio.Lock:
    key = str(cache_path)
    lock = ctx.subtitle_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        ctx.subtitle_locks[key] = lock
    return lock


async def _extract_embedded_subtitle(
    ctx: CtxDep,
    source: Path,
    stream_idx: int,
    cache_path: Path,
    *,
    target_format: str = "webvtt",
) -> str | None:
    cached = await asyncio.to_thread(_read_cached_subtitle, cache_path)
    if cached is not None:
        return cached
    # Single-flight per cache path: concurrent viewers asking for the same embedded subtitle
    # must not each spawn an ffmpeg extraction for the same file.
    async with _subtitle_cache_lock(ctx, cache_path):
        cached = await asyncio.to_thread(_read_cached_subtitle, cache_path)
        if cached is not None:
            return cached
        args = [
            ctx.settings.ffmpeg,
            "-v",
            "error",
            "-nostdin",
            "-i",
            str(source),
            "-map",
            f"0:{stream_idx}",
        ]
        if target_format == "ass":
            args += ["-c:s", "ass"]
        args += [
            "-f",
            target_format,
            "-",
        ]
        try:
            proc = await asyncio.create_subprocess_exec(
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                stdin=asyncio.subprocess.DEVNULL,
            )
        except (FileNotFoundError, OSError):
            return None
        if proc.stdout is None:
            await _kill_process(proc)
            return None
        try:
            out = await asyncio.wait_for(
                _read_limited_stream(proc.stdout, MAX_SUBTITLE_BYTES),
                timeout=25,
            )
            await asyncio.wait_for(proc.wait(), timeout=5)
        except TimeoutError:
            await _kill_process(proc)
            return None
        except _SubtitleExtractionTooLarge:
            await _kill_process(proc)
            return None
        except BaseException:
            await _kill_process(proc)
            raise
        if proc.returncode != 0 or not out:
            return None
        text = out.decode("utf-8", errors="replace")
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache_path.with_name(f"{cache_path.name}.{secrets.token_hex(4)}.tmp")
        try:
            await asyncio.to_thread(tmp.write_text, text, encoding="utf-8")
            await asyncio.to_thread(tmp.replace, cache_path)
        finally:
            with contextlib.suppress(OSError):
                if tmp.exists():
                    tmp.unlink()
        return text


@router.get("/subtitles/{stream_id}")
async def get_subtitle(
    stream_id: str, user: CurrentUser, ctx: CtxDep, db: DbDep, format: str = "vtt"
) -> Response:
    stream = await db.get(MediaStream, stream_id)
    if stream is None or stream.kind != "subtitle":
        raise api_error(404, "not_found", "字幕不存在")
    file = await db.get(MediaFile, stream.file_id)
    if file is None or file.missing_at is not None:
        raise api_error(404, "not_found", "字幕不存在")
    item = await db.get(MediaItem, file.item_id)
    if item is None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "字幕不存在")
    stream_format = (stream.format or stream.codec or "").lower().lstrip(".")
    if stream_format in {"pgs", "vobsub", "dvd_subtitle", "hdmv_pgs_subtitle", "dvb_subtitle", "xsub"}:
        raise api_error(422, "subtitle_unsupported", "暂不支持图形字幕（PGS / VobSub）")
    want_ass = format.lower() in {"ass", "ssa", "raw"}
    if stream.is_external and stream.path:
        path = await resolve_external_subtitle_path(ctx, file, stream, db)
        if path is None or not path.is_file():
            raise api_error(404, "subtitle_missing", "外挂字幕文件不存在")
        try:
            if want_ass:
                text = await asyncio.to_thread(
                    subtitle_to_ass_file, path, stream.format or "", title=file.container or "Solune"
                )
                return PlainTextResponse(
                    text,
                    media_type="text/x-ssa; charset=utf-8",
                    headers=_SUBTITLE_CACHE,
                )
            text = await asyncio.to_thread(subtitle_to_vtt_file, path, stream.format or "")
        except ValueError:
            raise api_error(422, "subtitle_too_large", "字幕文件超过 5 MiB 大小限制") from None
        return PlainTextResponse(text, media_type="text/vtt; charset=utf-8", headers=_SUBTITLE_CACHE)
    source = await ctx.storages.path_for(db, file)
    if not source.is_file():
        raise api_error(404, "subtitle_missing", "媒体文件不存在，无法提取内封字幕")
    if want_ass:
        cache_ass = ctx.settings.cache_dir / "subtitles" / f"{file.id}_{stream.idx}_{_file_stamp(file)}.ass"
        ass_text = await _extract_embedded_subtitle(ctx, source, stream.idx, cache_ass, target_format="ass")
        if not ass_text:
            raise api_error(500, "subtitle_extract_failed", "内封字幕提取失败（可能是图形字幕）")
        return PlainTextResponse(
            ass_text,
            media_type="text/x-ssa; charset=utf-8",
            headers=_SUBTITLE_CACHE,
        )
    cache_path = ctx.settings.cache_dir / "subtitles" / f"{file.id}_{stream.idx}_{_file_stamp(file)}.vtt"
    text = await _extract_embedded_subtitle(ctx, source, stream.idx, cache_path)
    if not text:
        raise api_error(500, "subtitle_extract_failed", "内封字幕提取失败（可能是图形字幕）")
    return PlainTextResponse(text, media_type="text/vtt; charset=utf-8", headers=_SUBTITLE_CACHE)
