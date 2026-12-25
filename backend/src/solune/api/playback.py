"""Playback decision, progress reporting and transcode sessions."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import case, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..access import age_condition, is_admin, item_accessible, parental_limit
from ..kinds import kind_for_library, season_kind
from ..models import (
    Library,
    MediaFile,
    MediaItem,
    MediaStream,
    PlaybackSession,
    PlaybackState,
    User,
    utcnow,
)
from ..playback import collect_profiles, decide_playback
from ..serializers import item_brief, progress_public
from .deps import CtxDep, CurrentUser, DbDep, RawToken, api_error, get_admin_user, get_current_user

router = APIRouter(prefix="/playback", tags=["playback"])

_LANG_LABELS = {
    "zh-hans": "简体中文",
    "zh-hant": "繁體中文",
    "zh": "中文",
    "chi": "中文",
    "zho": "中文",
    "en": "English",
    "eng": "English",
    "ja": "日本語",
    "jpn": "日本語",
    "ko": "한국어",
    "kor": "한국어",
}


class Capabilities(BaseModel):
    containers: list[str] = Field(default_factory=lambda: ["mp4", "webm"])
    videoCodecs: list[str] = Field(default_factory=lambda: ["h264", "vp9", "av1"])
    audioCodecs: list[str] = Field(default_factory=lambda: ["aac", "mp3", "opus", "vorbis", "flac", "wav"])
    hls: bool = True
    maxWidth: int = 3840
    maxHeight: int = 2160
    bandwidthKbps: int | None = None


class DecideRequest(BaseModel):
    itemId: str | None = None
    fileId: str | None = None
    capabilities: Capabilities = Field(default_factory=Capabilities)
    preferences: dict[str, Any] = Field(default_factory=dict)


class ProgressRequest(BaseModel):
    itemId: str
    fileId: str | None = None
    positionMs: int = Field(ge=0, le=2_000_000_000)
    durationMs: int | None = Field(default=None, ge=0, le=2_000_000_000)
    finished: bool = False


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


async def _active_files(db: AsyncSession, item_id: str) -> list[MediaFile]:
    return list(
        (
            await db.execute(
                select(MediaFile)
                .where(MediaFile.item_id == item_id, MediaFile.missing_at.is_(None))
                .order_by(MediaFile.added_at)
            )
        )
        .scalars()
        .all()
    )


def _has_file_subquery():
    return select(MediaFile.item_id).where(MediaFile.missing_at.is_(None)).distinct()


async def _filter_accessible(db: AsyncSession, items: list[MediaItem], user: User | None) -> list[MediaItem]:
    """Respect inherited age ratings when choosing the next episode/track to play."""

    if user is None or is_admin(user) or parental_limit(user) == 0:
        return items
    out: list[MediaItem] = []
    for item in items:
        if await item_accessible(db, item, user):
            out.append(item)
    return out


async def _episodes_with_files(
    db: AsyncSession,
    *,
    series_id: str | None = None,
    season_id: str | None = None,
    user: User | None = None,
) -> list[MediaItem]:
    conditions = [MediaItem.deleted_at.is_(None), MediaItem.id.in_(_has_file_subquery())]
    if series_id is not None:
        conditions += [MediaItem.series_id == series_id, MediaItem.kind.like("%.episode")]
    if season_id is not None:
        conditions += [MediaItem.parent_id == season_id, MediaItem.kind.like("%.episode")]
    age_filter = age_condition(user)
    if age_filter is not None:
        conditions.append(age_filter)
    rows = (
        (
            await db.execute(
                select(MediaItem)
                .where(*conditions)
                .order_by(MediaItem.season_number, MediaItem.episode_number, MediaItem.sort_index)
            )
        )
        .scalars()
        .all()
    )
    return await _filter_accessible(db, list(rows), user)


async def _pick_episode(db: AsyncSession, episodes: list[MediaItem], user_id: str) -> MediaItem | None:
    if not episodes:
        return None
    states = {
        state.item_id: state
        for state in (
            await db.execute(
                select(PlaybackState).where(
                    PlaybackState.user_id == user_id,
                    PlaybackState.item_id.in_([episode.id for episode in episodes]),
                )
            )
        )
        .scalars()
        .all()
    }
    watched = [
        (states[episode.id].last_played_at, index, episode)
        for index, episode in enumerate(episodes)
        if episode.id in states and states[episode.id].last_played_at is not None
    ]
    if watched:
        watched.sort(key=lambda row: row[0], reverse=True)
        _, index, last = watched[0]
        if not states[last.id].finished:
            return last
        if index + 1 < len(episodes):
            return episodes[index + 1]
        return episodes[0]
    return episodes[0]


async def resolve_play_target(
    ctx: CtxDep, db: AsyncSession, item: MediaItem, user_id: str, user: User | None = None
) -> tuple[MediaItem, MediaFile] | None:
    """Turn a click on any container item into ``(playable item, file)``."""

    files = await _active_files(db, item.id)
    if files:
        return item, files[0]
    library = await db.get(Library, item.library_id) if item.library_id else None
    spec = kind_for_library(ctx.registry, library.kind) if library is not None else None
    if spec is not None and spec.structure == "series":
        if item.kind == season_kind(spec.kind):
            episodes = await _episodes_with_files(db, season_id=item.id, user=user)
        else:
            episodes = await _episodes_with_files(db, series_id=item.id, user=user)
        chosen = await _pick_episode(db, episodes, user_id)
        if chosen is None:
            return None
        chosen_files = await _active_files(db, chosen.id)
        return (chosen, chosen_files[0]) if chosen_files else None
    if spec is not None and spec.structure == "album":
        track_conditions = [
            MediaItem.parent_id == item.id,
            MediaItem.deleted_at.is_(None),
            MediaItem.id.in_(_has_file_subquery()),
        ]
        age_filter = age_condition(user)
        if age_filter is not None:
            track_conditions.append(age_filter)
        tracks = list(
            (await db.execute(select(MediaItem).where(*track_conditions).order_by(MediaItem.sort_index)))
            .scalars()
            .all()
        )
        tracks = await _filter_accessible(db, tracks, user)
        track = await _pick_episode(db, tracks, user_id)
        if track is not None:
            track_files = await _active_files(db, track.id)
            return (track, track_files[0]) if track_files else None
    return None


async def next_playable(
    ctx: CtxDep, db: AsyncSession, item: MediaItem, user: User | None = None
) -> MediaItem | None:
    age_filter = age_condition(user)
    if (item.kind or "").endswith(".episode") and item.series_id:
        episode_conditions = [
            MediaItem.series_id == item.series_id,
            MediaItem.kind == item.kind,
            MediaItem.deleted_at.is_(None),
            MediaItem.id.in_(_has_file_subquery()),
        ]
        if age_filter is not None:
            episode_conditions.append(age_filter)
        episodes = await _filter_accessible(
            db,
            list(
                (
                    await db.execute(
                        select(MediaItem)
                        .where(*episode_conditions)
                        .order_by(MediaItem.season_number, MediaItem.episode_number, MediaItem.sort_index)
                    )
                )
                .scalars()
                .all()
            ),
            user,
        )
        for index, episode in enumerate(episodes):
            if episode.id == item.id:
                return episodes[index + 1] if index + 1 < len(episodes) else None
        current_key = (item.season_number or 0, item.episode_number or 0, float(item.sort_index or 0))
        for episode in episodes:
            key = (episode.season_number or 0, episode.episode_number or 0, float(episode.sort_index or 0))
            if key > current_key:
                return episode
        return None
    if (item.kind or "").endswith(".track") and item.parent_id:
        track_conditions = [
            MediaItem.parent_id == item.parent_id,
            MediaItem.deleted_at.is_(None),
            MediaItem.id.in_(_has_file_subquery()),
        ]
        if age_filter is not None:
            track_conditions.append(age_filter)
        tracks = list(
            (await db.execute(select(MediaItem).where(*track_conditions).order_by(MediaItem.sort_index)))
            .scalars()
            .all()
        )
        tracks = await _filter_accessible(db, tracks, user)
        for index, track in enumerate(tracks):
            if track.id == item.id:
                return tracks[index + 1] if index + 1 < len(tracks) else None
    return None


def _subtitle_sort_key(stream: MediaStream) -> tuple[int, int, int]:
    lang = (stream.language or "").lower()
    if lang.startswith("zh-hans") or lang in {"zh", "chi", "zho"}:
        priority = 0
    elif lang.startswith("zh"):
        priority = 1
    else:
        priority = 2
    return (priority, 0 if stream.is_external else 1, stream.idx)


# --------------------------------------------------------------------------- #
# endpoints
# --------------------------------------------------------------------------- #


@router.get("/profiles")
async def list_profiles(ctx: CtxDep, user: CurrentUser) -> dict[str, Any]:
    profiles = collect_profiles(ctx.registry)
    return {
        "items": [
            {
                "id": p["id"],
                "label": p["label"],
                "description": p["description"],
                "maxHeight": p["max_height"],
                "maxrateKbps": p["maxrate_kbps"],
            }
            for p in profiles.values()
        ]
    }


@router.post("/decide")
async def decide(
    body: DecideRequest,
    ctx: CtxDep,
    db: DbDep,
    user: CurrentUser,
    raw_token: RawToken,
) -> dict[str, Any]:
    item: MediaItem | None = None
    file: MediaFile | None = None
    if body.fileId:
        file = await db.get(MediaFile, body.fileId)
        if file is None:
            raise api_error(404, "file_not_found", "媒体文件不存在")
        item = await db.get(MediaItem, file.item_id)
        if not await item_accessible(db, item, user):
            raise api_error(404, "not_found", "条目不存在")
    elif body.itemId:
        requested = await db.get(MediaItem, body.itemId)
        if (
            requested is None
            or requested.deleted_at is not None
            or not await item_accessible(db, requested, user)
        ):
            raise api_error(404, "not_found", "条目不存在")
        target = await resolve_play_target(ctx, db, requested, user.id, user=user)
        if target is None:
            raise api_error(422, "not_playable", "该条目暂无可播放的文件")
        item, file = target
    else:
        raise api_error(422, "invalid_request", "需要提供 itemId 或 fileId")

    if item is None or file is None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "条目不存在")
    if file.missing_at is not None:
        raise api_error(422, "file_missing", "媒体文件缺失")
    source = await ctx.storages.path_for(db, file)
    if not source.is_file():
        raise api_error(422, "file_missing", "媒体文件不存在，可能已被移动或删除")

    caps = body.capabilities.model_dump()
    prefs = dict(body.preferences or {})
    profiles = collect_profiles(ctx.registry)
    decision = decide_playback(file, caps, prefs, profiles)

    playback_id: str | None = None
    token: str | None = None
    api_prefix = ctx.settings.base_path + "/api/v1"
    if decision["mode"] == "direct":
        url = f"{api_prefix}/media/files/{file.id}/stream?token={quote(raw_token)}"
    else:
        if not source.exists():
            raise api_error(422, "file_missing", "媒体文件不存在")
        try:
            playback = await ctx.transcode.create_session(
                user_id=user.id,
                file=file,
                item_id=item.id,
                decision=decision,
                client={"capabilities": caps, "preferences": prefs},
            )
        except (RuntimeError, OSError) as exc:
            raise api_error(503, "transcode_failed", str(exc) or "转码启动失败") from None
        playback_id = playback.id
        token = playback.token
        url = f"{api_prefix}/media/hls/{playback.id}/{playback.token}/index.m3u8"

    sub_rows = list(
        (
            await db.execute(
                select(MediaStream).where(MediaStream.file_id == file.id, MediaStream.kind == "subtitle")
            )
        )
        .scalars()
        .all()
    )
    sub_rows.sort(key=_subtitle_sort_key)
    subtitle_bitmap_formats = {"pgs", "vobsub", "dvd_subtitle", "hdmv_pgs_subtitle", "dvb_subtitle", "xsub"}
    subtitles: list[dict[str, Any]] = []
    for stream in sub_rows:
        language = stream.language or "und"
        label = stream.title or _LANG_LABELS.get(language.lower(), "") or f"字幕 {len(subtitles) + 1}"
        row_format = (stream.format or "").lower().lstrip(".")
        codec = (stream.codec or "").lower()
        if row_format in subtitle_bitmap_formats or codec in subtitle_bitmap_formats:
            # Bitmap subtitles (PGS/VobSub) cannot be converted to WebVTT by ffmpeg.
            continue
        suffix = Path(stream.path or "").suffix.lower().lstrip(".") if stream.path else ""
        is_ass = row_format in {"ass", "ssa"} or suffix in {"ass", "ssa"}
        entry: dict[str, Any] = {
            "id": stream.id,
            "index": stream.idx,
            "external": stream.is_external,
            "language": language,
            "codec": stream.codec,
            "title": label,
            "format": "ass" if is_ass else "vtt",
            "ass": is_ass,
            "default": len(subtitles) == 0,
            "url": f"{api_prefix}/media/subtitles/{stream.id}?token={quote(raw_token)}",
        }
        if is_ass:
            entry["assUrl"] = f"{api_prefix}/media/subtitles/{stream.id}?format=ass&token={quote(raw_token)}"
        subtitles.append(entry)

    state = await db.get(PlaybackState, (user.id, item.id))
    nxt = await next_playable(ctx, db, item, user=user)
    return {
        "itemId": item.id,
        "fileId": file.id,
        "mode": decision["mode"],
        "reasons": decision["reasons"],
        "container": decision["container"],
        "videoCodec": decision["videoCodec"],
        "audioCodec": decision["audioCodec"],
        "hasVideo": decision["hasVideo"],
        "profile": decision["profile"],
        "url": url,
        "playbackId": playback_id,
        "token": token,
        "subtitles": subtitles,
        "progress": progress_public(state) if state else None,
        "next": item_brief(nxt) if nxt is not None else None,
        "source": {
            "width": file.width,
            "height": file.height,
            "durationMs": file.duration_ms,
            "container": file.container,
            "videoCodec": file.video_codec,
            "audioCodec": file.audio_codec,
        },
    }


@router.post("/progress")
async def report_progress(body: ProgressRequest, ctx: CtxDep, db: DbDep, user: CurrentUser) -> dict[str, Any]:
    item = await db.get(MediaItem, body.itemId)
    if item is None or item.deleted_at is not None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "条目不存在")

    file_id = body.fileId
    file: MediaFile | None = None
    if file_id:
        file = await db.get(MediaFile, file_id)
        if file is not None and file.item_id != item.id:
            file = None
    if file is None:
        files = await _active_files(db, item.id)
        file = files[0] if files else None
        file_id = file.id if file else None

    existing = await db.get(PlaybackState, (user.id, item.id))
    now = utcnow()
    duration = (
        body.durationMs
        or (file.duration_ms if file else 0)
        or item.duration_ms
        or (existing.duration_ms if existing else 0)
        or 0
    )
    position = max(0, int(body.positionMs))
    if duration:
        position = min(position, int(duration))
    values: dict[str, Any] = {
        "user_id": user.id,
        "item_id": item.id,
        "file_id": file_id or (existing.file_id if existing else None),
        "position_ms": position,
        "duration_ms": int(duration or 0),
        "finished": bool(body.finished),
        "play_count": 1 if body.finished else 0,
        "updated_at": now,
        "last_played_at": now,
    }
    bind = db.get_bind()
    dialect = str(getattr(getattr(bind, "dialect", None), "name", "sqlite") or "sqlite").lower()
    insert_fn = postgresql_insert if dialect in {"postgres", "postgresql"} else sqlite_insert
    statement = insert_fn(PlaybackState).values(**values)
    update_values: dict[str, Any] = {
        "file_id": statement.excluded.file_id,
        "position_ms": statement.excluded.position_ms,
        "duration_ms": statement.excluded.duration_ms,
        "finished": statement.excluded.finished,
        "updated_at": statement.excluded.updated_at,
        "last_played_at": statement.excluded.last_played_at,
    }
    if body.finished:
        # Increment exactly once on the false -> true transition, atomically with the update.
        update_values["play_count"] = PlaybackState.play_count + case(
            (PlaybackState.finished.is_(False), 1), else_=0
        )
    statement = statement.on_conflict_do_update(
        index_elements=[PlaybackState.user_id, PlaybackState.item_id],
        set_=update_values,
    )
    await db.execute(statement)

    # Heartbeat for any active transcode sessions of this user on the same file.
    if file_id:
        sessions = (
            (
                await db.execute(
                    select(PlaybackSession).where(
                        PlaybackSession.user_id == user.id,
                        PlaybackSession.file_id == file_id,
                        PlaybackSession.status == "active",
                    )
                )
            )
            .scalars()
            .all()
        )
        for playback in sessions:
            playback.last_heartbeat = now
            if playback.mode != "direct":
                ctx.transcode.touch(playback.id)

    await db.commit()
    state = (
        await db.execute(
            select(PlaybackState)
            .where(PlaybackState.user_id == user.id, PlaybackState.item_id == item.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    ctx.events.publish(
        "playback.sync",
        {
            "userId": user.id,
            "itemId": item.id,
            "positionMs": state.position_ms,
            "durationMs": state.duration_ms,
            "finished": state.finished,
        },
    )
    return {"progress": progress_public(state)}


@router.post("/sessions/{session_id}/stop")
async def stop_session(
    session_id: str,
    ctx: CtxDep,
    db: DbDep,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    playback = await db.get(PlaybackSession, session_id)
    if playback is None:
        raise api_error(404, "not_found", "播放会话不存在")
    if playback.user_id != user.id and user.role != "admin":
        raise api_error(403, "forbidden", "无权操作该播放会话")
    await ctx.transcode.stop_session(session_id)
    return {"ok": True}


_ = get_admin_user
