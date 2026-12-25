"""JSON serializers shared by API routes (camelCase for the TypeScript frontends)."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from .models import Job, Library, MediaFile, MediaItem, MediaStream, PlaybackState, User


def _public_ratings(value: Any) -> dict[str, float]:
    ratings: dict[str, float] = {}
    if not isinstance(value, dict):
        return ratings
    for key, raw in value.items():
        if raw is None or isinstance(raw, bool):
            continue
        try:
            number = float(raw)
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(number):
            ratings[str(key)] = round(number, 1)
    return ratings


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.isoformat() + "Z"
    return value.isoformat()


def user_public(user: User) -> dict[str, Any]:
    return {
        "id": user.id,
        "username": user.username,
        "displayName": user.display_name,
        "role": user.role,
        "avatar": user.avatar,
        "preferences": user.preferences or {},
        "disabled": user.disabled,
        "createdAt": iso(user.created_at),
        "lastLoginAt": iso(user.last_login_at),
    }


def public_extra(extra: dict[str, Any] | None) -> dict[str, Any]:
    data = {k: v for k, v in (extra or {}).items() if not str(k).startswith("_")}
    # Backward compatibility for libraries scanned before camelCase container counts.
    if "photo_count" in data:
        data.setdefault("photoCount", data.pop("photo_count"))
    if "track_count" in data:
        data.setdefault("trackCount", data.pop("track_count"))
    return data


def item_brief(item: MediaItem, progress: PlaybackState | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": item.id,
        "kind": item.kind,
        "title": item.title,
        "originalTitle": item.original_title,
        "year": item.year,
        "poster": item.poster,
        "backdrop": item.backdrop,
        "rating": round(item.rating_value, 1) if item.rating_value else None,
        "ratings": _public_ratings(item.ratings),
        "genres": item.genres or [],
        "tags": item.tags or [],
        "locked": list(item.locked or []),
        "overview": item.overview or "",
        "durationMs": item.duration_ms or None,
        "libraryId": item.library_id,
        "seriesId": item.series_id,
        "parentId": item.parent_id,
        "seasonNumber": item.season_number,
        "episodeNumber": item.episode_number,
        "airDate": item.air_date,
        "premiereDate": item.premiere_date,
        "status": item.status,
        "ageRating": item.age_rating or 0,
        "extra": public_extra(item.extra),
        "createdAt": iso(item.created_at),
        "updatedAt": iso(item.updated_at),
    }
    if progress is not None:
        data["progress"] = progress_public(progress)
    return data


def progress_public(state: PlaybackState) -> dict[str, Any]:
    duration = state.duration_ms or 0
    percent = (state.position_ms / duration) if duration > 0 else 0.0
    return {
        "positionMs": state.position_ms,
        "durationMs": duration,
        "percent": round(max(0.0, min(1.0, percent)), 4),
        "finished": state.finished,
        "playCount": state.play_count,
        "updatedAt": iso(state.updated_at),
        "lastPlayedAt": iso(state.last_played_at),
    }


def file_public(file: MediaFile) -> dict[str, Any]:
    return {
        "id": file.id,
        "container": file.container,
        "size": file.size,
        "durationMs": file.duration_ms,
        "width": file.width,
        "height": file.height,
        "videoCodec": file.video_codec,
        "audioCodec": file.audio_codec,
        "bitrate": file.bitrate,
        "missing": file.missing_at is not None,
        "addedAt": iso(file.added_at),
    }


def stream_public(stream: MediaStream) -> dict[str, Any]:
    return {
        "id": stream.id,
        "index": stream.idx,
        "kind": stream.kind,
        "codec": stream.codec,
        "language": stream.language,
        "title": stream.title,
        "default": stream.is_default,
        "forced": stream.is_forced,
        "external": stream.is_external,
        "format": stream.format,
    }


def library_public(
    library: Library, kind_info: dict[str, Any] | None, item_count: int, cover: str | None = None
) -> dict[str, Any]:
    return {
        "id": library.id,
        "name": library.name,
        "kind": library.kind,
        "icon": library.icon or (kind_info or {}).get("icon"),
        "kindInfo": kind_info,
        "itemCount": item_count,
        "cover": cover,
        "options": library.options or {},
        "sortOrder": library.sort_order,
        "updatedAt": iso(library.updated_at),
        "createdAt": iso(library.created_at),
    }


def job_public(job: Job) -> dict[str, Any]:
    return {
        "id": job.id,
        "type": job.type,
        "queue": job.queue,
        "priority": job.priority,
        "status": job.status,
        "payload": job.payload or {},
        "progress": round(job.progress or 0.0, 4),
        "message": job.message or "",
        "result": job.result or {},
        "attempts": job.attempts,
        "maxAttempts": job.max_attempts,
        "runAfter": iso(job.run_after),
        "startedAt": iso(job.started_at),
        "finishedAt": iso(job.finished_at),
        "error": job.error,
        "createdBy": job.created_by,
        "createdAt": iso(job.created_at),
    }
