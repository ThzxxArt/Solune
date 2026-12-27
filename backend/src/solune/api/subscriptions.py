"""追更 / 订阅 (Subscriptions): follow a series and get notified on new episodes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from ..access import filter_accessible_items, item_accessible
from ..db import upsert_row
from ..kinds import kind_for_library
from ..models import Library, MediaItem, Subscription, new_id, utcnow
from ..serializers import iso, item_brief
from .deps import CtxDep, CurrentUser, DbDep, api_error

router = APIRouter(prefix="/me/subscriptions", tags=["subscriptions"])


class SubscriptionCreate(BaseModel):
    seriesId: str = Field(min_length=1, max_length=36)


@router.get("")
async def list_subscriptions(user: CurrentUser, db: DbDep) -> dict[str, Any]:
    rows = (
        (
            await db.execute(
                select(Subscription)
                .where(Subscription.user_id == user.id)
                .order_by(Subscription.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    series_ids = list(dict.fromkeys(row.series_id for row in rows))
    series_rows: list[MediaItem] = []
    for start in range(0, len(series_ids), 400):
        chunk = series_ids[start : start + 400]
        series_rows.extend(
            (await db.execute(select(MediaItem).where(MediaItem.id.in_(chunk)))).scalars().all()
        )
    # One batch visibility / inherited-rating pass instead of one ancestor walk per subscription.
    visible = await filter_accessible_items(db, series_rows, user)
    series_by_id = {item.id: item for item in visible}
    items: list[dict[str, Any]] = []
    for row in rows:
        series = series_by_id.get(row.series_id)
        if series is None:
            continue
        items.append(
            {
                "id": row.id,
                "seriesId": row.series_id,
                "series": item_brief(series),
                "createdAt": iso(row.created_at),
            }
        )
    return {"items": items, "total": len(items)}


@router.get("/{series_id}")
async def subscription_status(series_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    item = await db.get(MediaItem, series_id)
    if item is None or item.deleted_at is not None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "条目不存在")
    row = (
        (
            await db.execute(
                select(Subscription).where(
                    Subscription.user_id == user.id, Subscription.series_id == series_id
                )
            )
        )
        .scalars()
        .first()
    )
    return {"seriesId": series_id, "subscribed": row is not None}


@router.post("")
async def subscribe(body: SubscriptionCreate, ctx: CtxDep, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    item = await db.get(MediaItem, body.seriesId)
    if item is None or item.deleted_at is not None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "条目不存在")
    library = await db.get(Library, item.library_id) if item.library_id else None
    spec = kind_for_library(ctx.registry, library.kind) if library is not None else None
    if spec is None or spec.structure != "series" or item.kind != library.kind:
        raise api_error(422, "not_a_series", "只能追更剧集类条目")
    await upsert_row(
        db,
        Subscription,
        {
            "id": new_id(),
            "user_id": user.id,
            "series_id": body.seriesId,
            "created_at": utcnow(),
        },
        index_elements=[Subscription.user_id, Subscription.series_id],
        update_columns=[],
    )
    await db.commit()
    return {"subscribed": True, "seriesId": body.seriesId}


@router.delete("/{series_id}")
async def unsubscribe(series_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    await db.execute(
        delete(Subscription).where(Subscription.user_id == user.id, Subscription.series_id == series_id)
    )
    await db.commit()
    return {"subscribed": False, "seriesId": series_id}
