"""Admin API: dashboard, libraries, review queue, users, plugins, jobs, system, audit."""

from __future__ import annotations

import asyncio
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from solune_plugin_sdk import API_VERSION

from .. import __version__
from ..kinds import all_kinds, kind_for_library
from ..models import (
    ApiKey,
    AuditLog,
    Favorite,
    Job,
    Library,
    LibraryPath,
    MediaFile,
    MediaItem,
    MetadataCandidate,
    PlaybackSession,
    PlaybackState,
    RefreshToken,
    Storage,
    User,
    utcnow,
)
from ..naming import like_contains, to_sort_title
from ..plugins.sandbox import sandbox_status
from ..security import hash_password
from ..serializers import iso, item_brief, job_public, library_public, user_public
from .auth import sanitize_preferences
from .deps import AdminUser, CtxDep, DbDep, api_error, client_ip

router = APIRouter(prefix="/admin", tags=["admin"])

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


# --------------------------------------------------------------------------- #
# Request models
# --------------------------------------------------------------------------- #


class LibraryPathInput(BaseModel):
    rootPath: str = Field(min_length=1, max_length=1024)
    exclude: list[str] | None = Field(default=None, max_length=200)
    storageId: str | None = Field(default=None, max_length=36)


class StorageCreateRequest(BaseModel):
    pluginId: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    config: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class StorageUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    config: dict[str, Any] | None = None
    enabled: bool | None = None


class LibraryCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: str = Field(min_length=1, max_length=64)
    icon: str | None = Field(default=None, max_length=64)
    paths: list[LibraryPathInput] = Field(min_length=1, max_length=64)
    options: dict[str, Any] = Field(default_factory=dict)
    visibility: str = "public"
    allowedUserIds: list[str] = Field(default_factory=list, max_length=500)


class LibraryUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    icon: str | None = Field(default=None, max_length=64)
    sortOrder: int | None = Field(default=None, ge=-1_000_000, le=1_000_000)
    options: dict[str, Any] | None = None
    paths: list[LibraryPathInput] | None = Field(default=None, min_length=1, max_length=64)
    visibility: str | None = None
    allowedUserIds: list[str] | None = Field(default=None, max_length=500)


class ScanRequest(BaseModel):
    full: bool = False


class MatchRequest(BaseModel):
    candidateId: str


class ItemUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=512)
    originalTitle: str | None = Field(default=None, max_length=512)
    year: int | None = Field(default=None, ge=1800, le=2200)
    overview: str | None = Field(default=None, max_length=50000)
    genres: list[str] | None = Field(default=None, max_length=64)
    tags: list[str] | None = Field(default=None, max_length=64)
    locked: list[str] | None = Field(default=None, max_length=64)
    ageRating: int | None = Field(default=None, ge=0, le=21)


class UserCreateRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=8, max_length=128)
    displayName: str | None = Field(default=None, max_length=64)
    role: str = "user"


class UserUpdateRequest(BaseModel):
    displayName: str | None = Field(default=None, max_length=64)
    role: str | None = None
    disabled: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)
    preferences: dict[str, Any] | None = None


class PluginConfigRequest(BaseModel):
    config: dict[str, Any]


def _audit(
    db: AsyncSession,
    user: User | None,
    action: str,
    target: str | None = None,
    detail: dict[str, Any] | None = None,
    request: Request | None = None,
) -> None:
    # ``audit_logs.target`` is VARCHAR(255) while item titles may be 512 characters; truncate
    # centrally so PostgreSQL never rejects an otherwise valid admin action at commit time.
    safe_target = str(target)[:255] if target is not None else None
    db.add(
        AuditLog(
            actor_id=user.id if user else None,
            action=str(action)[:64],
            target=safe_target,
            detail=detail or {},
            ip=client_ip(request) if request else None,
        )
    )


_LOCKABLE_FIELDS = {
    "title",
    "original_title",
    "year",
    "overview",
    "genres",
    "tags",
    "countries",
    "ratings",
    "poster",
    "backdrop",
    "logo",
    "premiere_date",
    "duration_ms",
    "age_rating",
}


def _clean_terms(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value.strip()[:128] for value in values if value.strip()))


async def _validate_allowed_users(db: AsyncSession, ids: list[str]) -> list[str]:
    if len(ids) > 500:
        raise api_error(422, "invalid_user", "允许访问的用户最多 500 个")
    ordered: list[str] = []
    for raw in ids:
        uid = str(raw).strip()
        if not uid:
            continue
        if len(uid) > 64:
            raise api_error(422, "invalid_user", "用户 ID 过长或格式无效")
        if uid not in ordered:
            ordered.append(uid)
    if len(ordered) > 500:
        raise api_error(422, "invalid_user", "允许访问的用户最多 500 个")
    if not ordered:
        return []
    existing = set((await db.execute(select(User.id).where(User.id.in_(ordered)))).scalars().all())
    missing = [uid for uid in ordered if uid not in existing]
    if missing:
        raise api_error(422, "invalid_user", f"允许访问的用户不存在：{missing[0]}")
    return ordered


def _normalize_remote_root(raw: str) -> str:
    """Collapse separators and reject traversal/control characters in remote storage paths."""

    if any(ord(ch) < 32 or ord(ch) == 127 or ch == "\\" for ch in raw):
        raise api_error(422, "invalid_path", "远程存储路径包含非法字符")
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise api_error(422, "invalid_path", "远程存储路径不能包含 ..")
    return "/" + "/".join(parts)


async def _validate_paths(
    db: AsyncSession,
    ctx: CtxDep,
    paths: list[LibraryPathInput],
    existing_excludes: dict[tuple[str, str], list[str]] | None = None,
    existing_pairs: set[tuple[str, str]] | None = None,
) -> list[tuple[str, str, list[str]]]:
    """Validate library paths against their storage backend (local directory or remote plugin)."""

    storages = {row.id: row for row in (await db.execute(select(Storage))).scalars().all()}
    local_rows = [row for row in storages.values() if row.plugin_id == "local"]
    local_row = storages.get("local") or (local_rows[0] if local_rows else None)
    existing_excludes = existing_excludes or {}
    existing_pairs = existing_pairs or set()
    out: list[tuple[str, str, list[str]]] = []
    seen: set[tuple[str, str]] = set()
    for entry in paths:
        raw = entry.rootPath.strip()
        if not raw:
            raise api_error(422, "invalid_path", "媒体目录路径不能为空")
        storage_id = entry.storageId or (local_row.id if local_row is not None else "local")
        storage = storages.get(storage_id)
        if storage is None:
            raise api_error(422, "invalid_storage", f"存储不存在：{storage_id}")
        if storage.plugin_id in ("", "local"):
            try:
                expanded = Path(raw).expanduser()
                resolved = str(expanded.resolve())
                is_dir = expanded.is_dir()
            except (OSError, RuntimeError, ValueError):
                raise api_error(422, "invalid_path", f"媒体目录路径无效：{raw[:200]}") from None
            pair = (storage_id, resolved)
            # An existing unchanged path stays editable/removable even while its storage is disabled;
            # only new paths require an enabled storage and an existing directory.
            if pair not in existing_pairs:
                if not getattr(storage, "enabled", True):
                    raise api_error(422, "invalid_path", f"存储已停用：{storage.name}")
                if not is_dir:
                    raise api_error(422, "invalid_path", f"路径不存在或不是目录：{raw}")
        else:
            resolved = _normalize_remote_root(raw)
            pair = (storage_id, resolved)
            if pair not in existing_pairs:
                if not getattr(storage, "enabled", True):
                    raise api_error(422, "invalid_path", f"存储已停用：{storage.name}")
                try:
                    backend = ctx.storages.backend_for(
                        storage.plugin_id, dict(storage.config or {}), storage_id=storage.id
                    )
                except Exception as exc:
                    raise api_error(422, "storage_unavailable", f"存储配置无效：{exc}") from None
                if backend is None:
                    raise api_error(422, "storage_unavailable", f"存储插件不可用：{storage.plugin_id}")
                try:
                    exists = await asyncio.to_thread(backend.exists, resolved)  # type: ignore[attr-defined]
                except Exception:
                    exists = False
                if not exists:
                    raise api_error(422, "invalid_path", f"远程路径不存在或不可访问：{raw}")
        key = pair
        if key in seen:
            raise api_error(422, "duplicate_path", f"路径重复：{raw}")
        seen.add(key)
        if entry.exclude is None:
            exclude = list(existing_excludes.get(key, []))
        else:
            exclude = []
            for item in entry.exclude:
                pattern = item.strip()[:256]
                if pattern and pattern not in exclude:
                    exclude.append(pattern)
        out.append((storage_id, resolved, exclude))
    for index, (storage_id, root_path, _exclude) in enumerate(out):
        current = Path(root_path)
        for other_id, other_root, _other_exclude in out[index + 1 :]:
            if other_id != storage_id:
                continue
            other = Path(other_root)
            if current == other or current in other.parents or other in current.parents:
                raise api_error(422, "duplicate_path", f"路径重复或相互包含：{root_path} 与 {other_root}")
    return out


# --------------------------------------------------------------------------- #
# Overview
# --------------------------------------------------------------------------- #


@router.get("/overview")
async def overview(ctx: CtxDep, db: DbDep, admin: AdminUser) -> dict[str, Any]:
    # Fold independent scalar dashboard counters into one SELECT of scalar subqueries.
    totals = (
        await db.execute(
            select(
                select(func.count()).select_from(User).scalar_subquery().label("users"),
                select(func.count())
                .select_from(MediaItem)
                .where(MediaItem.deleted_at.is_(None))
                .scalar_subquery()
                .label("items"),
                select(func.count()).select_from(MediaFile).scalar_subquery().label("files"),
                select(func.coalesce(func.sum(MediaFile.size), 0)).scalar_subquery().label("total_size"),
                select(func.count())
                .select_from(MediaFile)
                .where(MediaFile.missing_at.is_not(None))
                .scalar_subquery()
                .label("missing_files"),
                select(func.count())
                .select_from(MediaItem)
                .where(MediaItem.status == "needs_review", MediaItem.deleted_at.is_(None))
                .scalar_subquery()
                .label("review_count"),
                select(func.count())
                .select_from(PlaybackSession)
                .where(PlaybackSession.status == "active")
                .scalar_subquery()
                .label("sessions_total"),
                select(func.count())
                .select_from(Job)
                .where(Job.status.in_(("pending", "running")))
                .scalar_subquery()
                .label("active_jobs_total"),
            )
        )
    ).one()
    user_count = int(totals.users)
    items_total = int(totals.items)
    files_total = int(totals.files)
    total_size = int(totals.total_size)
    missing_files = int(totals.missing_files)
    libraries = (
        (await db.execute(select(Library).order_by(Library.sort_order, Library.created_at))).scalars().all()
    )

    library_counts = await _item_counts_for_libraries(db, libraries)
    items_by_library: list[dict[str, Any]] = []
    for library in libraries:
        spec = kind_for_library(ctx.registry, library.kind)
        items_by_library.append(
            {
                "libraryId": library.id,
                "name": library.name,
                "kind": library.kind,
                "kindLabel": spec.label if spec else library.kind,
                "icon": spec.icon if spec else "library",
                "accent": spec.accent if spec else "#F6B64B",
                "count": library_counts.get((str(library.id), str(library.kind)), 0),
            }
        )

    top_kinds = [library.kind for library in libraries]
    recent_rows: list[MediaItem] = []
    if top_kinds:
        recent_rows = list(
            (
                await db.execute(
                    select(MediaItem)
                    .where(MediaItem.kind.in_(top_kinds), MediaItem.deleted_at.is_(None))
                    .order_by(MediaItem.created_at.desc())
                    .limit(8)
                )
            )
            .scalars()
            .all()
        )

    review_count = int(totals.review_count)

    sessions = (
        (
            await db.execute(
                select(PlaybackSession)
                .where(PlaybackSession.status == "active")
                .order_by(PlaybackSession.started_at.desc())
                .limit(10)
            )
        )
        .scalars()
        .all()
    )
    session_users: dict[str, User] = {}
    user_ids = sorted({str(playback.user_id) for playback in sessions if playback.user_id})
    for start in range(0, len(user_ids), 400):
        chunk = user_ids[start : start + 400]
        for row in (await db.execute(select(User).where(User.id.in_(chunk)))).scalars().all():
            session_users[row.id] = row
    session_items: dict[str, MediaItem] = {}
    session_item_ids = sorted({str(playback.item_id) for playback in sessions if playback.item_id})
    for start in range(0, len(session_item_ids), 400):
        chunk = session_item_ids[start : start + 400]
        for row in (await db.execute(select(MediaItem).where(MediaItem.id.in_(chunk)))).scalars().all():
            session_items[row.id] = row
    active_sessions: list[dict[str, Any]] = []
    for playback in sessions:
        user = session_users.get(playback.user_id)
        item = session_items.get(playback.item_id) if playback.item_id else None
        active_sessions.append(
            {
                "id": playback.id,
                "userId": playback.user_id,
                "userName": user.display_name if user else "未知用户",
                "itemId": playback.item_id,
                "title": item.title if item else "",
                "mode": playback.mode,
                "profileId": playback.profile_id,
                "startedAt": iso(playback.started_at),
                "lastHeartbeat": iso(playback.last_heartbeat),
            }
        )
    jobs, jobs_total = await ctx.jobs.list_jobs(limit=8)

    ffmpeg_ok = await ctx.ffmpeg_available()
    try:
        disk = shutil.disk_usage(ctx.settings.data_dir)
        disk_info = {"total": disk.total, "used": disk.used, "free": disk.free}
    except OSError:
        disk_info = None
    db_bytes = 0
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(ctx.settings.db_path) + suffix)
        if candidate.exists():
            db_bytes += candidate.stat().st_size

    sessions_total = int(totals.sessions_total)
    active_jobs_total = int(totals.active_jobs_total)
    states = ctx.runtime.states
    plugin_summary = {
        "total": len(states),
        "running": sum(1 for s in states.values() if s.status == "running"),
        "error": sum(1 for s in states.values() if s.status == "error"),
        "disabled": sum(1 for s in states.values() if s.status == "disabled"),
    }

    return {
        "stats": {
            "users": user_count,
            "libraries": len(libraries),
            "items": items_total,
            "files": files_total,
            "totalSize": total_size,
            "missingFiles": missing_files,
            "reviewPending": review_count,
            "jobsTotal": jobs_total,
            "activeJobs": active_jobs_total,
        },
        "itemsByLibrary": items_by_library,
        "recentItems": [item_brief(row) for row in recent_rows],
        "activeSessions": active_sessions,
        "activeSessionsTotal": sessions_total,
        "jobs": [job_public(job) for job in jobs],
        "plugins": plugin_summary,
        "system": {
            "version": __version__,
            "apiVersion": API_VERSION,
            "ffmpeg": ffmpeg_ok,
            "hardware": ctx.hardware.to_dict(),
            "dataDir": str(ctx.settings.data_dir),
            "dbBytes": db_bytes,
            "disk": disk_info,
            "uptimeSeconds": int(max(0.0, __import__("time").time() - ctx.started_at)),
        },
    }


# --------------------------------------------------------------------------- #
# Libraries
# --------------------------------------------------------------------------- #


async def _item_counts_for_libraries(
    db: AsyncSession, libraries: list[Library]
) -> dict[tuple[str, str], int]:
    counts: dict[tuple[str, str], int] = {}
    if not libraries:
        return counts
    ids = [library.id for library in libraries]
    kinds = sorted({library.kind for library in libraries})
    for start in range(0, len(ids), 400):
        chunk = ids[start : start + 400]
        rows = await db.execute(
            select(MediaItem.library_id, MediaItem.kind, func.count())
            .select_from(MediaItem)
            .where(
                MediaItem.library_id.in_(chunk),
                MediaItem.kind.in_(kinds),
                MediaItem.deleted_at.is_(None),
            )
            .group_by(MediaItem.library_id, MediaItem.kind)
        )
        for library_id, kind, count in rows.all():
            counts[(str(library_id), str(kind))] = int(count)
    return counts


async def _admin_library_payloads(
    ctx: CtxDep, db: AsyncSession, libraries: list[Library]
) -> dict[str, dict[str, Any]]:
    if not libraries:
        return {}
    ids = [library.id for library in libraries]
    item_counts = await _item_counts_for_libraries(db, libraries)
    file_counts: dict[str, int] = {}
    paths_by_library: dict[str, list[dict[str, Any]]] = {}
    for start in range(0, len(ids), 400):
        chunk = ids[start : start + 400]
        file_rows = await db.execute(
            select(MediaItem.library_id, func.count(MediaFile.id))
            .select_from(MediaFile)
            .join(MediaItem, MediaItem.id == MediaFile.item_id)
            .where(MediaItem.library_id.in_(chunk), MediaItem.deleted_at.is_(None))
            .group_by(MediaItem.library_id)
        )
        for library_id, count in file_rows.all():
            file_counts[str(library_id)] = int(count)
        path_rows = (
            (await db.execute(select(LibraryPath).where(LibraryPath.library_id.in_(chunk)))).scalars().all()
        )
        for row in path_rows:
            paths_by_library.setdefault(row.library_id, []).append(
                {
                    "id": row.id,
                    "storageId": row.storage_id,
                    "rootPath": row.root_path,
                    "exclude": row.exclude or [],
                }
            )
    active_jobs = (
        (
            await db.execute(
                select(Job)
                .where(Job.type == "scan.library", Job.status.in_(("pending", "running")))
                .order_by(Job.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    scan_jobs: dict[str, Job] = {}
    for job in active_jobs:
        library_id = str((job.payload or {}).get("libraryId") or "")
        if library_id and library_id not in scan_jobs:
            scan_jobs[library_id] = job
    payloads: dict[str, dict[str, Any]] = {}
    for library in libraries:
        spec = kind_for_library(ctx.registry, library.kind)
        scan_job = scan_jobs.get(library.id)
        payload = library_public(
            library,
            spec.to_dict() if spec else None,
            item_counts.get((str(library.id), str(library.kind)), 0),
            None,
        )
        payload.update(
            {
                "paths": paths_by_library.get(library.id, []),
                "fileCount": file_counts.get(library.id, 0),
                "scanJob": job_public(scan_job) if scan_job is not None else None,
                "visibility": library.visibility or "public",
                "allowedUserIds": list(library.allowed_user_ids or []),
            }
        )
        payloads[library.id] = payload
    return payloads


async def _admin_library_payload(ctx: CtxDep, db: AsyncSession, library: Library) -> dict[str, Any]:
    return (await _admin_library_payloads(ctx, db, [library]))[library.id]


async def _get_library_or_404(db: AsyncSession, library_id: str) -> Library:
    library = await db.get(Library, library_id)
    if library is None:
        raise api_error(404, "library_not_found", "媒体库不存在")
    return library


@router.get("/libraries")
async def admin_list_libraries(ctx: CtxDep, db: DbDep, admin: AdminUser) -> dict[str, Any]:
    libraries = (
        (await db.execute(select(Library).order_by(Library.sort_order, Library.created_at))).scalars().all()
    )
    storages = (await db.execute(select(Storage).order_by(Storage.created_at))).scalars().all()
    payloads = await _admin_library_payloads(ctx, db, libraries)
    return {
        "items": [payloads[library.id] for library in libraries],
        "kinds": [spec.to_dict() for spec in all_kinds(ctx.registry).values()],
        "storages": [
            {
                "id": row.id,
                "pluginId": row.plugin_id,
                "name": row.name,
                "enabled": bool(row.enabled),
            }
            for row in storages
        ],
    }


@router.post("/libraries")
async def admin_create_library(
    body: LibraryCreateRequest, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    spec = kind_for_library(ctx.registry, body.kind)
    if spec is None:
        raise api_error(422, "unknown_kind", f"没有插件提供媒体类型 {body.kind!r}")
    if body.kind not in all_kinds(ctx.registry):
        raise api_error(422, "unknown_kind", f"没有插件提供媒体类型 {body.kind!r}")
    if body.visibility not in {"public", "restricted"}:
        raise api_error(422, "invalid_visibility", "可见性只能是 public 或 restricted")
    name = body.name.strip()
    if not name:
        raise api_error(422, "invalid_name", "媒体库名称不能为空")
    allowed_user_ids = await _validate_allowed_users(db, body.allowedUserIds)
    validated = await _validate_paths(db, ctx, body.paths)
    max_order = (await db.execute(select(func.coalesce(func.max(Library.sort_order), 0)))).scalar_one()
    library = Library(
        name=name,
        kind=body.kind,
        icon=body.icon or spec.icon,
        sort_order=int(max_order or 0) + 1,
        options=body.options or {},
        visibility=body.visibility,
        allowed_user_ids=allowed_user_ids,
    )
    db.add(library)
    await db.flush()
    for storage_id, root_path, exclude in validated:
        db.add(
            LibraryPath(library_id=library.id, storage_id=storage_id, root_path=root_path, exclude=exclude)
        )
    _audit(
        db,
        admin,
        "library.create",
        library.name,
        {"kind": body.kind, "paths": [v[1] for v in validated]},
        request,
    )
    await db.commit()
    await db.refresh(library)
    return {"library": await _admin_library_payload(ctx, db, library)}


@router.patch("/libraries/{library_id}")
async def admin_update_library(
    library_id: str, body: LibraryUpdateRequest, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    library = await _get_library_or_404(db, library_id)
    changed: dict[str, Any] = {}
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise api_error(422, "invalid_name", "媒体库名称不能为空")
        library.name = name
        changed["name"] = library.name
    if body.icon is not None:
        library.icon = body.icon
    if body.sortOrder is not None:
        library.sort_order = body.sortOrder
    if body.options is not None:
        library.options = body.options
    if body.visibility is not None:
        if body.visibility not in {"public", "restricted"}:
            raise api_error(422, "invalid_visibility", "可见性只能是 public 或 restricted")
        library.visibility = body.visibility
        changed["visibility"] = body.visibility
    if body.allowedUserIds is not None:
        library.allowed_user_ids = await _validate_allowed_users(db, body.allowedUserIds)
        changed["allowedUserIds"] = library.allowed_user_ids
    if body.paths is not None:
        old_rows = (
            (await db.execute(select(LibraryPath).where(LibraryPath.library_id == library.id)))
            .scalars()
            .all()
        )
        existing_excludes = {(row.storage_id, row.root_path): list(row.exclude or []) for row in old_rows}
        existing_pairs = {(row.storage_id, row.root_path) for row in old_rows}
        validated = await _validate_paths(db, ctx, body.paths, existing_excludes, existing_pairs)
        old_pairs = {(row.storage_id, row.root_path) for row in old_rows}
        new_pairs = {(storage_id, root) for storage_id, root, _exclude in validated}
        removed_pairs = old_pairs - new_pairs
        for row in old_rows:
            await db.delete(row)
        await db.flush()
        for storage_id, root_path, exclude in validated:
            db.add(
                LibraryPath(
                    library_id=library.id, storage_id=storage_id, root_path=root_path, exclude=exclude
                )
            )
        for storage_id, removed_root in sorted(removed_pairs):
            await db.execute(
                update(MediaFile)
                .where(
                    MediaFile.item_id.in_(select(MediaItem.id).where(MediaItem.library_id == library.id)),
                    MediaFile.storage_id == storage_id,
                    MediaFile.root_path == removed_root,
                    MediaFile.missing_at.is_(None),
                )
                .values(missing_at=utcnow())
            )
        changed["paths"] = sorted({root for _storage_id, root in new_pairs})
    library.updated_at = utcnow()
    _audit(db, admin, "library.update", library.name, changed, request)
    await db.commit()
    await db.refresh(library)
    return {"library": await _admin_library_payload(ctx, db, library)}


@router.delete("/libraries/{library_id}")
async def admin_delete_library(
    library_id: str, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    library = await _get_library_or_404(db, library_id)
    item_ids = (
        (await db.execute(select(MediaItem.id).where(MediaItem.library_id == library.id))).scalars().all()
    )
    # Stop active playback/transcode sessions before their files are cascaded away.
    if item_ids:
        library_items = select(MediaItem.id).where(MediaItem.library_id == library.id)
        session_ids = (
            (
                await db.execute(
                    select(PlaybackSession.id)
                    .join(MediaFile, MediaFile.id == PlaybackSession.file_id)
                    .where(MediaFile.item_id.in_(library_items), PlaybackSession.status == "active")
                )
            )
            .scalars()
            .all()
        )
        for session_id in session_ids:
            await ctx.transcode.stop_session(str(session_id), mark_db=False)
    # Remove FTS rows in batches (constant statements per 400 items), then delete the library
    # (items/files cascade at the DB level).
    await ctx.search.remove_items(db, [str(item_id) for item_id in item_ids])
    name = library.name
    await db.delete(library)
    _audit(db, admin, "library.delete", name, {"items": len(item_ids)}, request)
    await db.commit()
    return {"ok": True}


@router.post("/libraries/{library_id}/scan")
async def admin_scan_library(
    library_id: str, body: ScanRequest, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    library = await _get_library_or_404(db, library_id)
    job = await ctx.jobs.submit(
        "scan.library",
        {"libraryId": library.id, "full": bool(body.full)},
        queue="scan",
        created_by=admin.id,
        dedupe=True,
    )
    _audit(db, admin, "library.scan", library.name, {"jobId": job.id, "full": body.full}, request)
    await db.commit()
    return {"jobId": job.id, "job": job_public(job)}


def _storage_public(row: Storage) -> dict[str, Any]:
    return {
        "id": row.id,
        "pluginId": row.plugin_id,
        "name": row.name,
        "config": row.config or {},
        "enabled": bool(row.enabled),
        "builtin": row.id == "local",
    }


@router.get("/storages")
async def admin_list_storages(ctx: CtxDep, db: DbDep, admin: AdminUser) -> dict[str, Any]:
    rows = (await db.execute(select(Storage).order_by(Storage.created_at))).scalars().all()
    preferred = {"local": 0, "storage.webdav": 1, "storage.smb": 2, "storage.cloud": 3}
    plugins = sorted(
        (
            {"pluginId": record.name, **(record.meta if isinstance(record.meta, dict) else {})}
            for record in ctx.registry.list("storage.backend")
        ),
        key=lambda row: (preferred.get(row["pluginId"], 99), str(row.get("label") or row["pluginId"])),
    )
    available = [{"pluginId": "local", "label": "本地存储"}, *plugins]
    return {
        "items": [_storage_public(row) for row in rows],
        "plugins": available,
        "availablePlugins": available,
    }


@router.post("/storages")
async def admin_create_storage(
    body: StorageCreateRequest, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    if body.pluginId != "local" and ctx.registry.one("storage.backend", name=body.pluginId) is None:
        raise api_error(422, "unknown_storage_plugin", f"没有插件提供存储后端 {body.pluginId!r}")
    name = body.name.strip()
    if not name:
        raise api_error(422, "invalid_name", "存储名称不能为空")
    row = Storage(
        plugin_id=body.pluginId,
        name=name[:120],
        config=body.config or {},
        enabled=bool(body.enabled),
        created_at=utcnow(),
    )
    db.add(row)
    await db.flush()
    _audit(db, admin, "storage.create", row.name, {"pluginId": row.plugin_id}, request)
    await db.commit()
    await db.refresh(row)
    return {"storage": _storage_public(row)}


@router.patch("/storages/{storage_id}")
async def admin_update_storage(
    storage_id: str,
    body: StorageUpdateRequest,
    request: Request,
    ctx: CtxDep,
    db: DbDep,
    admin: AdminUser,
) -> dict[str, Any]:
    row = await db.get(Storage, storage_id)
    if row is None:
        raise api_error(404, "storage_not_found", "存储不存在")
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise api_error(422, "invalid_name", "存储名称不能为空")
        row.name = name[:120]
    if body.config is not None:
        row.config = body.config
    if body.enabled is not None:
        if row.id == "local" and not body.enabled:
            raise api_error(422, "local_storage_protected", "内置本地存储不可停用")
        row.enabled = bool(body.enabled)
    _audit(db, admin, "storage.update", row.name, {"enabled": bool(row.enabled)}, request)
    await db.commit()
    await db.refresh(row)
    ctx.storages.invalidate(storage_id)
    return {"storage": _storage_public(row)}


@router.delete("/storages/{storage_id}")
async def admin_delete_storage(
    storage_id: str, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    row = await db.get(Storage, storage_id)
    if row is None:
        raise api_error(404, "storage_not_found", "存储不存在")
    if row.id == "local":
        raise api_error(422, "local_storage_protected", "内置本地存储不可删除")
    used = int(
        (
            await db.execute(
                select(func.count()).select_from(LibraryPath).where(LibraryPath.storage_id == storage_id)
            )
        ).scalar_one()
    )
    if used:
        raise api_error(422, "storage_in_use", f"仍有 {used} 个媒体库路径在使用该存储")
    file_count = int(
        (
            await db.execute(
                select(func.count()).select_from(MediaFile).where(MediaFile.storage_id == storage_id)
            )
        ).scalar_one()
    )
    if file_count:
        raise api_error(
            422,
            "storage_in_use",
            f"仍有 {file_count} 个媒体文件记录引用该存储（可先删除对应媒体库后再试）",
        )
    name = row.name
    await db.delete(row)
    _audit(db, admin, "storage.delete", name, {"pluginId": row.plugin_id}, request)
    await db.commit()
    ctx.storages.invalidate(storage_id)
    return {"ok": True}


# --------------------------------------------------------------------------- #
# Review queue & metadata editing
# --------------------------------------------------------------------------- #


def _candidate_public(row: MetadataCandidate) -> dict[str, Any]:
    payload = row.payload or {}
    return {
        "id": row.id,
        "provider": row.provider,
        "externalId": row.external_id,
        "score": round(float(row.score or 0.0), 3),
        "title": payload.get("title") or "",
        "originalTitle": payload.get("original_title"),
        "year": payload.get("year"),
        "overview": payload.get("overview") or "",
        "posterUrl": payload.get("poster_url"),
        "backdropUrl": payload.get("backdrop_url"),
        "status": row.status,
    }


@router.get("/review")
async def admin_review_queue(
    ctx: CtxDep,
    db: DbDep,
    admin: AdminUser,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=1_000_000),
) -> dict[str, Any]:
    total = int(
        (
            await db.execute(
                select(func.count())
                .select_from(MediaItem)
                .where(MediaItem.status == "needs_review", MediaItem.deleted_at.is_(None))
            )
        ).scalar_one()
    )
    items = (
        (
            await db.execute(
                select(MediaItem)
                .where(MediaItem.status == "needs_review", MediaItem.deleted_at.is_(None))
                .order_by(MediaItem.updated_at.desc(), MediaItem.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    entries: list[dict[str, Any]] = []
    if items:
        item_ids = [item.id for item in items]
        files_by_item: dict[str, list[MediaFile]] = {}
        candidates_by_item: dict[str, list[MetadataCandidate]] = {}
        for start in range(0, len(item_ids), 400):
            chunk = item_ids[start : start + 400]
            file_rows = (
                (await db.execute(select(MediaFile).where(MediaFile.item_id.in_(chunk)))).scalars().all()
            )
            for file in file_rows:
                files_by_item.setdefault(file.item_id, []).append(file)
            candidate_rows = (
                (
                    await db.execute(
                        select(MetadataCandidate)
                        .where(MetadataCandidate.item_id.in_(chunk))
                        .order_by(MetadataCandidate.score.desc())
                    )
                )
                .scalars()
                .all()
            )
            for candidate in candidate_rows:
                candidates_by_item.setdefault(candidate.item_id, []).append(candidate)
        for item in items:
            files = files_by_item.get(item.id, [])
            candidates = candidates_by_item.get(item.id, [])
            entries.append(
                {
                    "item": item_brief(item),
                    "files": [
                        {"id": f.id, "relPath": f.rel_path, "size": f.size, "durationMs": f.duration_ms}
                        for f in files
                    ],
                    "candidates": [_candidate_public(row) for row in candidates],
                }
            )
    return {"items": entries, "total": total}


@router.post("/items/{item_id}/match")
async def admin_match_item(
    item_id: str, body: MatchRequest, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    item = await db.get(MediaItem, item_id)
    if item is None or item.deleted_at is not None:
        raise api_error(404, "not_found", "条目不存在")
    row = await db.get(MetadataCandidate, body.candidateId)
    if row is None or row.item_id != item.id:
        raise api_error(404, "candidate_not_found", "候选不存在")
    candidate = ctx.metadata.candidate_from_payload(row.provider, row.payload or {})
    outcome = await ctx.metadata.apply_candidate(db, item, candidate, force=True)
    _audit(
        db,
        admin,
        "item.match",
        item.title,
        {"provider": row.provider, "externalId": row.external_id, "outcome": outcome},
        request,
    )
    await db.commit()
    await db.refresh(item)
    if outcome == "applied":
        ctx.events.publish(
            "item.metadata.updated",
            {
                "itemId": item.id,
                "libraryId": item.library_id,
                "title": item.title,
                "outcome": outcome,
            },
        )
    return {"outcome": outcome, "item": item_brief(item)}


@router.post("/items/{item_id}/ignore")
async def admin_ignore_item(
    item_id: str, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    item = await db.get(MediaItem, item_id)
    if item is None or item.deleted_at is not None:
        raise api_error(404, "not_found", "条目不存在")
    await ctx.metadata.mark_ignored(db, item)
    _audit(db, admin, "item.ignore", item.title, {}, request)
    await db.commit()
    return {"ok": True}


@router.post("/items/{item_id}/enrich")
async def admin_enrich_item(
    item_id: str, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    item = await db.get(MediaItem, item_id)
    if item is None or item.deleted_at is not None:
        raise api_error(404, "not_found", "条目不存在")
    outcome = await ctx.metadata.enrich(db, item, force=True)
    _audit(db, admin, "item.enrich", item.title, {"outcome": outcome}, request)
    await db.commit()
    await db.refresh(item)
    if outcome == "applied":
        ctx.events.publish(
            "item.metadata.updated",
            {
                "itemId": item.id,
                "libraryId": item.library_id,
                "title": item.title,
                "outcome": outcome,
            },
        )
    return {"outcome": outcome, "item": item_brief(item)}


@router.patch("/items/{item_id}")
async def admin_update_item(
    item_id: str, body: ItemUpdateRequest, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    item = await db.get(MediaItem, item_id)
    if item is None or item.deleted_at is not None:
        raise api_error(404, "not_found", "条目不存在")
    changes: dict[str, Any] = {}
    if body.title is not None and body.title.strip():
        item.title = body.title.strip()
        item.sort_title = to_sort_title(item.title)
        changes["title"] = item.title
    if body.originalTitle is not None:
        item.original_title = body.originalTitle.strip() or None
        changes["originalTitle"] = item.original_title
    if "year" in body.model_fields_set:
        item.year = body.year
        changes["year"] = body.year
    if body.overview is not None:
        item.overview = body.overview
        changes["overview"] = True
    if body.genres is not None:
        item.genres = _clean_terms(body.genres)
        changes["genres"] = item.genres
    if body.tags is not None:
        item.tags = _clean_terms(body.tags)
        changes["tags"] = item.tags
    if body.locked is not None:
        locked = _clean_terms(body.locked)
        unknown = [field for field in locked if field not in _LOCKABLE_FIELDS]
        if unknown:
            raise api_error(422, "invalid_locked", f"不支持的锁定字段：{unknown[0]}")
        item.locked = locked
        changes["locked"] = item.locked
    if body.ageRating is not None:
        item.age_rating = body.ageRating
        changes["ageRating"] = item.age_rating
    item.updated_at = utcnow()
    await db.flush()
    await ctx.search.index_item(db, item)
    _audit(db, admin, "item.update", item.title, changes, request)
    await db.commit()
    await db.refresh(item)
    return {"item": item_brief(item)}


@router.get("/items")
async def admin_list_items(
    db: DbDep,
    admin: AdminUser,
    q: str | None = Query(default=None, max_length=100),
    status: str | None = Query(default=None),
    kind: str | None = Query(default=None, max_length=64),
    page: int = Query(default=1, ge=1, le=1_000_000),
    page_size: int = Query(default=30, ge=1, le=100),
) -> dict[str, Any]:
    conditions = [MediaItem.deleted_at.is_(None)]
    if status:
        conditions.append(MediaItem.status == status)
    if kind:
        conditions.append(MediaItem.kind == kind)
    if q and q.strip():
        like = like_contains(q.strip().lower())
        conditions.append(
            func.lower(MediaItem.title).like(like, escape="!")
            | func.lower(func.coalesce(MediaItem.original_title, "")).like(like, escape="!")
        )
    total = int(
        (await db.execute(select(func.count()).select_from(MediaItem).where(*conditions))).scalar_one()
    )
    rows = (
        (
            await db.execute(
                select(MediaItem)
                .where(*conditions)
                .order_by(MediaItem.updated_at.desc(), MediaItem.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return {"items": [item_brief(row) for row in rows], "total": total, "page": page, "pageSize": page_size}


# --------------------------------------------------------------------------- #
# Users
# --------------------------------------------------------------------------- #


async def _admin_count(db: AsyncSession) -> int:
    return int(
        (
            await db.execute(
                select(func.count()).select_from(User).where(User.role == "admin", User.disabled.is_(False))
            )
        ).scalar_one()
    )


@router.get("/users")
async def admin_list_users(db: DbDep, admin: AdminUser) -> dict[str, Any]:
    rows = (await db.execute(select(User).order_by(User.created_at))).scalars().all()
    return {"items": [user_public(row) for row in rows]}


@router.post("/users")
async def admin_create_user(
    body: UserCreateRequest, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    username = body.username.strip()
    if not _USERNAME_RE.match(username):
        raise api_error(422, "invalid_username", "用户名需为 3–32 位字母、数字、下划线、点或短横线")
    # Serialize with setup/register so concurrent case-variant usernames cannot race the check.
    async with ctx.setup_lock:
        existing = (
            (await db.execute(select(User).where(func.lower(User.username) == username.lower())))
            .scalars()
            .first()
        )
        if existing is not None:
            raise api_error(409, "username_taken", "用户名已存在")
        if body.role not in {"admin", "user"}:
            raise api_error(422, "invalid_role", "角色只能是 admin 或 user")
        user = User(
            username=username,
            display_name=(body.displayName or username).strip()[:64] or username,
            password_hash=await asyncio.to_thread(hash_password, body.password),
            role=body.role,
            preferences={},
        )
        db.add(user)
        await db.flush()
        _audit(db, admin, "user.create", user.username, {"role": user.role}, request)
        await db.commit()
        await db.refresh(user)
    return {"user": user_public(user)}


async def _stop_user_sessions(ctx: CtxDep, user_id: str) -> None:
    """Stop every active transcode/remux session owned by a disabled/reset account."""

    async with ctx.sessionmaker() as session:
        ids = (
            (
                await session.execute(
                    select(PlaybackSession.id).where(
                        PlaybackSession.user_id == user_id, PlaybackSession.status == "active"
                    )
                )
            )
            .scalars()
            .all()
        )
    for session_id in ids:
        await ctx.transcode.stop_session(str(session_id))


@router.patch("/users/{user_id}")
async def admin_update_user(
    user_id: str, body: UserUpdateRequest, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    async with ctx.admin_lock:
        user = await db.get(User, user_id)
        if user is None:
            raise api_error(404, "not_found", "用户不存在")
        changes: dict[str, Any] = {}
        was_active_admin = user.role == "admin" and not user.disabled
        active_admins = await _admin_count(db) if was_active_admin else 0
        if body.displayName is not None and body.displayName.strip():
            user.display_name = body.displayName.strip()[:64]
            changes["displayName"] = user.display_name
        if body.role is not None:
            if body.role not in {"admin", "user"}:
                raise api_error(422, "invalid_role", "角色只能是 admin 或 user")
            if body.role != "admin" and was_active_admin and active_admins <= 1:
                raise api_error(422, "last_admin", "不能降级最后一个管理员")
            if user.id == admin.id and body.role != "admin":
                raise api_error(422, "cannot_demote_self", "不能降级当前登录的管理员账号")
            changes["role"] = body.role
            user.role = body.role
        if body.disabled is not None:
            if body.disabled and user.id == admin.id:
                raise api_error(422, "cannot_disable_self", "不能禁用当前登录的账号")
            if body.disabled and was_active_admin and active_admins <= 1:
                raise api_error(422, "last_admin", "不能禁用最后一个管理员")
            user.disabled = body.disabled
            if body.disabled:
                # Disabling an account must also revoke long-lived refresh tokens and API keys so
                # re-enabling it later cannot silently resurrect old sessions.
                await db.execute(
                    update(RefreshToken).where(RefreshToken.user_id == user.id).values(revoked=True)
                )
                await db.execute(delete(ApiKey).where(ApiKey.user_id == user.id))
            changes["disabled"] = body.disabled
        if body.password:
            user.password_hash = await asyncio.to_thread(hash_password, body.password)
            await db.execute(update(RefreshToken).where(RefreshToken.user_id == user.id).values(revoked=True))
            await db.execute(delete(ApiKey).where(ApiKey.user_id == user.id))
            changes["password"] = "reset"
        if body.preferences is not None:
            merged = dict(user.preferences or {})
            merged.update(sanitize_preferences(body.preferences))
            user.preferences = merged
            changes["preferences"] = True
        _audit(db, admin, "user.update", user.username, changes, request)
        await db.commit()
        if body.disabled is True or changes.get("password") or "role" in changes:
            await _stop_user_sessions(ctx, user.id)
        if "role" in changes or changes.get("password") or body.disabled is True:
            # Access tokens remain stateless, but live realtime sockets must not retain old
            # admin/visibility privileges or stay connected to a disabled/reset account.
            await ctx.ws.disconnect_user(user.id)
            await ctx.party.disconnect_user(user.id)
        await db.refresh(user)
    return {"user": user_public(user)}


@router.delete("/users/{user_id}")
async def admin_delete_user(
    user_id: str, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    async with ctx.admin_lock:
        user = await db.get(User, user_id)
        if user is None:
            raise api_error(404, "not_found", "用户不存在")
        if user.id == admin.id:
            raise api_error(422, "cannot_delete_self", "不能删除当前登录的账号")
        if user.role == "admin" and not user.disabled and await _admin_count(db) <= 1:
            raise api_error(422, "last_admin", "不能删除最后一个管理员")
        username = user.username
        active_ids = (
            (
                await db.execute(
                    select(PlaybackSession.id).where(
                        PlaybackSession.user_id == user.id, PlaybackSession.status == "active"
                    )
                )
            )
            .scalars()
            .all()
        )
        for session_id in active_ids:
            await ctx.transcode.stop_session(str(session_id), mark_db=False)
        # JSON allow-lists are not covered by database cascades; drop the deleted account id.
        for library in (await db.execute(select(Library))).scalars().all():
            allowed = [str(uid) for uid in (library.allowed_user_ids or [])]
            if user.id in allowed:
                library.allowed_user_ids = [uid for uid in allowed if uid != user.id]
        await db.execute(delete(Favorite).where(Favorite.user_id == user.id))
        await db.execute(delete(PlaybackState).where(PlaybackState.user_id == user.id))
        await db.execute(delete(RefreshToken).where(RefreshToken.user_id == user.id))
        await db.execute(delete(ApiKey).where(ApiKey.user_id == user.id))
        await db.execute(delete(PlaybackSession).where(PlaybackSession.user_id == user.id))
        await db.delete(user)
        _audit(db, admin, "user.delete", username, {}, request)
        await db.commit()
        await ctx.ws.disconnect_user(user_id)
        await ctx.party.disconnect_user(user_id)
    return {"ok": True}


# --------------------------------------------------------------------------- #
# Plugins
# --------------------------------------------------------------------------- #


async def _plugin_entry(ctx: CtxDep, plugin_id: str) -> dict[str, Any] | None:
    for entry in await ctx.runtime.list_plugins():
        if entry["id"] == plugin_id:
            return entry
    return None


@router.get("/plugins")
async def admin_list_plugins(ctx: CtxDep, db: DbDep, admin: AdminUser) -> dict[str, Any]:
    return {
        "items": await ctx.runtime.list_plugins(),
        "extensions": ctx.registry.snapshot(),
        "kernelApi": API_VERSION,
    }


@router.post("/plugins/reload")
async def admin_reload_plugins(request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser) -> dict[str, Any]:
    await ctx.runtime.reload()
    _audit(db, admin, "plugin.reload", None, {}, request)
    await db.commit()
    return {"items": await ctx.runtime.list_plugins(), "extensions": ctx.registry.snapshot()}


@router.post("/plugins/{plugin_id}/enable")
async def admin_enable_plugin(
    plugin_id: str, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    if plugin_id not in ctx.runtime.states:
        raise api_error(404, "plugin_not_found", "插件不存在")
    try:
        state = await ctx.runtime.enable(plugin_id)
    except KeyError:
        raise api_error(404, "plugin_not_found", "插件不存在") from None
    _audit(db, admin, "plugin.enable", plugin_id, {"status": state.status, "error": state.error}, request)
    await db.commit()
    return {"item": await _plugin_entry(ctx, plugin_id)}


@router.post("/plugins/{plugin_id}/disable")
async def admin_disable_plugin(
    plugin_id: str, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    if plugin_id not in ctx.runtime.states:
        raise api_error(404, "plugin_not_found", "插件不存在")
    try:
        await ctx.runtime.disable(plugin_id)
    except KeyError:
        raise api_error(404, "plugin_not_found", "插件不存在") from None
    _audit(db, admin, "plugin.disable", plugin_id, {}, request)
    await db.commit()
    return {"item": await _plugin_entry(ctx, plugin_id)}


@router.post("/plugins/{plugin_id}/restart")
async def admin_restart_plugin(
    plugin_id: str, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    if plugin_id not in ctx.runtime.states:
        raise api_error(404, "plugin_not_found", "插件不存在")
    try:
        state = await ctx.runtime.restart(plugin_id)
    except KeyError:
        raise api_error(404, "plugin_not_found", "插件不存在") from None
    _audit(db, admin, "plugin.restart", plugin_id, {"status": state.status}, request)
    await db.commit()
    return {"item": await _plugin_entry(ctx, plugin_id)}


@router.put("/plugins/{plugin_id}/config")
async def admin_update_plugin_config(
    plugin_id: str, body: PluginConfigRequest, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    if plugin_id not in ctx.runtime.states:
        raise api_error(404, "plugin_not_found", "插件不存在")
    try:
        config = await ctx.runtime.update_config(plugin_id, body.config)
    except KeyError:
        raise api_error(404, "plugin_not_found", "插件不存在") from None
    _audit(db, admin, "plugin.config", plugin_id, {"keys": sorted(body.config)}, request)
    await db.commit()
    return {"config": config, "item": await _plugin_entry(ctx, plugin_id)}


# --------------------------------------------------------------------------- #
# Jobs, system, audit
# --------------------------------------------------------------------------- #


@router.get("/jobs")
async def admin_list_jobs(
    ctx: CtxDep,
    admin: AdminUser,
    status: str | None = Query(default=None),
    type: str | None = Query(default=None),
    page: int = Query(default=1, ge=1, le=1_000_000),
    page_size: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    jobs, total = await ctx.jobs.list_jobs(
        status=status, type_name=type, limit=page_size, offset=(page - 1) * page_size
    )
    return {
        "items": [job_public(job) for job in jobs],
        "total": total,
        "page": page,
        "pageSize": page_size,
        "types": sorted({spec.type for spec in ctx.jobs.tasks.all()}),
    }


@router.get("/jobs/{job_id}")
async def admin_get_job(job_id: str, ctx: CtxDep, admin: AdminUser) -> dict[str, Any]:
    job = await ctx.jobs.get(job_id)
    if job is None:
        raise api_error(404, "not_found", "任务不存在")
    return {"job": job_public(job)}


@router.post("/jobs/{job_id}/cancel")
async def admin_cancel_job(
    job_id: str, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    ok = await ctx.jobs.cancel(job_id)
    if not ok:
        raise api_error(409, "not_cancellable", "任务不存在或已结束")
    _audit(db, admin, "job.cancel", job_id, {}, request)
    await db.commit()
    return {"ok": True}


@router.post("/jobs/{job_id}/retry")
async def admin_retry_job(
    job_id: str, request: Request, ctx: CtxDep, db: DbDep, admin: AdminUser
) -> dict[str, Any]:
    job = await ctx.jobs.retry(job_id)
    if job is None:
        raise api_error(409, "not_retryable", "任务状态不允许重试")
    _audit(db, admin, "job.retry", job_id, {}, request)
    await db.commit()
    return {"job": job_public(job)}


@router.get("/system")
async def admin_system(ctx: CtxDep, admin: AdminUser) -> dict[str, Any]:
    ffmpeg_ok = await ctx.ffmpeg_available()
    return {
        "version": __version__,
        "kernelApi": API_VERSION,
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "ffmpeg": ffmpeg_ok,
        "hardware": ctx.hardware.to_dict(),
        "transcode": ctx.transcode.snapshot(),
        "pluginSandbox": sandbox_status(),
        "dataDir": str(ctx.settings.data_dir),
        "dbUrl": "sqlite" if ctx.settings.async_db_url().startswith("sqlite") else "postgresql",
        "imageCacheBytes": await __import__("asyncio").to_thread(ctx.images.cache_size_bytes),
        "transcodeDir": str(ctx.settings.transcodes_dir),
        "plugins": {
            "total": len(ctx.runtime.states),
            "running": sum(1 for s in ctx.runtime.states.values() if s.status == "running"),
        },
        "extensionPoints": ctx.registry.points(),
        "jobTypes": [spec.type for spec in ctx.jobs.tasks.all()],
    }


@router.get("/audit-logs")
async def admin_audit_logs(
    db: DbDep,
    admin: AdminUser,
    page: int = Query(default=1, ge=1, le=1_000_000),
    page_size: int = Query(default=30, ge=1, le=100),
    action: str | None = Query(default=None, max_length=64),
    actor_id: str | None = Query(default=None, max_length=36),
) -> dict[str, Any]:
    conditions: list[Any] = []
    if action:
        conditions.append(AuditLog.action == action.strip())
    if actor_id:
        conditions.append(AuditLog.actor_id == actor_id.strip())
    count_stmt = select(func.count()).select_from(AuditLog)
    rows_stmt = select(AuditLog)
    if conditions:
        count_stmt = count_stmt.where(*conditions)
        rows_stmt = rows_stmt.where(*conditions)
    total = int((await db.execute(count_stmt)).scalar_one())
    rows = (
        (
            await db.execute(
                rows_stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    actor_ids = {row.actor_id for row in rows if row.actor_id}
    actors: dict[str, User] = {}
    if actor_ids:
        for user in (await db.execute(select(User).where(User.id.in_(actor_ids)))).scalars().all():
            actors[user.id] = user
    return {
        "items": [
            {
                "id": row.id,
                "actorId": row.actor_id,
                "actorName": actors[row.actor_id].username if row.actor_id in actors else None,
                "action": row.action,
                "target": row.target,
                "detail": row.detail or {},
                "ip": row.ip,
                "createdAt": iso(row.created_at),
            }
            for row in rows
        ],
        "total": total,
        "page": page,
        "pageSize": page_size,
    }
