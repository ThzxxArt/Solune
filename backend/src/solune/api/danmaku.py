"""Danmaku endpoint: aggregated comments for an item (episode or movie)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from ..access import item_accessible
from ..models import MediaItem
from .deps import CtxDep, CurrentUser, DbDep, api_error

router = APIRouter(tags=["danmaku"])


@router.get("/items/{item_id}/danmaku")
async def get_danmaku(
    item_id: str,
    user: CurrentUser,
    ctx: CtxDep,
    db: DbDep,
    refresh: bool = Query(default=False),
) -> dict[str, Any]:
    item = await db.get(MediaItem, item_id)
    if item is None or item.deleted_at is not None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "条目不存在")
    return await ctx.danmaku.fetch(db, item, refresh=refresh)
