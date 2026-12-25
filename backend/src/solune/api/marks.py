"""片头片尾跳过标记 (skip marks): per-user timestamps stored on the series (episodes inherit) or item."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..access import item_accessible
from ..db import upsert_row
from ..models import IntroMark, MediaItem, User, new_id, utcnow
from .deps import CtxDep, CurrentUser, DbDep, api_error

router = APIRouter(tags=["library"])

MAX_MARK_MS = 24 * 3600 * 1000


class SkipMarkInput(BaseModel):
    startMs: int = Field(ge=0, le=MAX_MARK_MS)
    endMs: int = Field(ge=0, le=MAX_MARK_MS)


def mark_target_id(item: MediaItem) -> str:
    """Episodes inherit the marks stored on their series; everything else stores on itself."""

    if (item.kind or "").endswith(".episode") and item.series_id:
        return item.series_id
    return item.id


async def _serialize(
    db: AsyncSession, user_id: str, target_id: str, ctx: CtxDep | None = None
) -> dict[str, Any]:
    rows = (
        (
            await db.execute(
                select(IntroMark).where(IntroMark.user_id == user_id, IntroMark.item_id == target_id)
            )
        )
        .scalars()
        .all()
    )
    data: dict[str, Any] = {
        "targetId": target_id,
        "intro": None,
        "outro": None,
        "suggested": {"intro": None, "outro": None},
        "auto": {"intro": None, "outro": None},
    }
    for row in rows:
        if row.kind in {"intro", "outro"}:
            data[row.kind] = {"startMs": row.start_ms, "endMs": row.end_ms}

    # Community suggestions: aggregate other active users' saved marks for the same item.
    others = (
        (
            await db.execute(
                select(IntroMark)
                .join(User, User.id == IntroMark.user_id)
                .where(
                    IntroMark.item_id == target_id,
                    IntroMark.user_id != user_id,
                    User.disabled.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    for kind in ("intro", "outro"):
        if data[kind] is not None:
            continue
        kind_rows = [row for row in others if row.kind == kind]
        if kind_rows:
            starts = sorted(row.start_ms for row in kind_rows)
            ends = sorted(row.end_ms for row in kind_rows)
            middle = len(kind_rows) // 2
            start_ms, end_ms = int(starts[middle]), int(ends[middle])
            if 0 <= start_ms < end_ms:
                data["suggested"][kind] = {
                    "startMs": start_ms,
                    "endMs": end_ms,
                    "count": len(kind_rows),
                    "source": "community",
                }
    # Automatic detection (chapters / audio fingerprints) fills in when community marks are absent.
    if ctx is not None:
        try:
            cached = await ctx.intro.detect_cached(db, target_id)
        except Exception:
            cached = None
        if isinstance(cached, dict):
            for kind in ("intro", "outro"):
                candidate = cached.get(kind)
                if not isinstance(candidate, dict):
                    continue
                try:
                    start_ms = int(candidate.get("startMs") or 0)
                    end_ms = int(candidate.get("endMs") or 0)
                except (TypeError, ValueError, OverflowError):
                    continue
                if 0 <= start_ms < end_ms:
                    safe_candidate = {**candidate, "startMs": start_ms, "endMs": end_ms}
                    data["auto"][kind] = safe_candidate
                    if data[kind] is None and data["suggested"][kind] is None:
                        data["suggested"][kind] = safe_candidate
    return data


@router.get("/items/{item_id}/skip-marks")
async def get_skip_marks(item_id: str, user: CurrentUser, db: DbDep, ctx: CtxDep) -> dict[str, Any]:
    item = await db.get(MediaItem, item_id)
    if item is None or item.deleted_at is not None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "条目不存在")
    return await _serialize(db, user.id, mark_target_id(item), ctx)


@router.post("/items/{item_id}/skip-marks/auto")
async def detect_skip_marks(
    item_id: str, user: CurrentUser, db: DbDep, ctx: CtxDep, refresh: bool = False
) -> dict[str, Any]:
    item = await db.get(MediaItem, item_id)
    if item is None or item.deleted_at is not None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "条目不存在")
    target_id = mark_target_id(item)
    payload = await ctx.intro.detect_and_cache(db, item, target_id, refresh=refresh)
    data = await _serialize(db, user.id, target_id, ctx)
    data["detection"] = payload
    return data


@router.put("/items/{item_id}/skip-marks/{kind}")
async def put_skip_mark(
    item_id: str, kind: str, body: SkipMarkInput, user: CurrentUser, db: DbDep, ctx: CtxDep
) -> dict[str, Any]:
    if kind not in {"intro", "outro"}:
        raise api_error(422, "invalid_kind", "标记类型只能是 intro 或 outro")
    if body.endMs <= body.startMs:
        raise api_error(422, "invalid_mark", "结束时间必须晚于开始时间")
    item = await db.get(MediaItem, item_id)
    if item is None or item.deleted_at is not None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "条目不存在")
    target_id = mark_target_id(item)
    await upsert_row(
        db,
        IntroMark,
        {
            "id": new_id(),
            "user_id": user.id,
            "item_id": target_id,
            "kind": kind,
            "start_ms": int(body.startMs),
            "end_ms": int(body.endMs),
            "updated_at": utcnow(),
        },
        index_elements=[IntroMark.user_id, IntroMark.item_id, IntroMark.kind],
        update_columns=["start_ms", "end_ms", "updated_at"],
    )
    await db.commit()
    return await _serialize(db, user.id, target_id, ctx)


@router.delete("/items/{item_id}/skip-marks/{kind}")
async def delete_skip_mark(
    item_id: str, kind: str, user: CurrentUser, db: DbDep, ctx: CtxDep
) -> dict[str, Any]:
    if kind not in {"intro", "outro"}:
        raise api_error(422, "invalid_kind", "标记类型只能是 intro 或 outro")
    item = await db.get(MediaItem, item_id)
    if item is None or item.deleted_at is not None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "条目不存在")
    target_id = mark_target_id(item)
    rows = (
        (
            await db.execute(
                select(IntroMark).where(
                    IntroMark.user_id == user.id, IntroMark.item_id == target_id, IntroMark.kind == kind
                )
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        await db.delete(row)
    await db.commit()
    return await _serialize(db, user.id, target_id, ctx)
