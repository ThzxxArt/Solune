"""Unified search and suggestions (FTS5 + pinyin + Traditional/Simplified)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..access import item_accessible
from ..models import MediaItem
from ..serializers import item_brief
from .deps import CtxDep, CurrentUser, DbDep

router = APIRouter(prefix="/search", tags=["search"])

_NON_TOP_SUFFIXES = (".season", ".episode", ".track", ".image")


class AssistantRequest(BaseModel):
    q: str = Field(min_length=1, max_length=300)
    limit: int = Field(default=20, ge=1, le=50)


@router.post("/assistant")
async def assistant_search(
    body: AssistantRequest, user: CurrentUser, ctx: CtxDep, db: DbDep
) -> dict[str, Any]:
    """Natural-language search: an AI plugin (or local heuristics) interprets the query."""

    interpretation = await ctx.assistant.interpret(body.q)
    ordered_ids: list[str] = []
    seen: set[str] = set()

    def add(values: list[str]) -> None:
        for value in values:
            if value not in seen:
                seen.add(value)
                ordered_ids.append(value)

    for keyword in interpretation.get("keywords") or []:
        add(await ctx.search.search_ids(db, keyword, limit=30))
        if len(ordered_ids) >= 60:
            break
    if not ordered_ids:
        add(await ctx.search.search_ids(db, body.q, limit=60))

    rows_by_id: dict[str, MediaItem] = {}
    if ordered_ids:
        result = (
            (
                await db.execute(
                    select(MediaItem).where(MediaItem.id.in_(ordered_ids), MediaItem.deleted_at.is_(None))
                )
            )
            .scalars()
            .all()
        )
        rows_by_id = {row.id: row for row in result}

    kinds = [kind for kind in (interpretation.get("kinds") or []) if isinstance(kind, str)]
    genres = [genre for genre in (interpretation.get("genres") or []) if isinstance(genre, str)]
    year_from = interpretation.get("yearFrom")
    year_to = interpretation.get("yearTo")
    items: list[dict[str, Any]] = []
    for item_id in ordered_ids:
        row = rows_by_id.get(item_id)
        if row is None:
            continue
        if (row.kind or "").endswith(_NON_TOP_SUFFIXES) or row.parent_id is not None:
            continue
        if kinds and not any(row.kind == kind or (row.kind or "").startswith(kind + ".") for kind in kinds):
            continue
        if genres and not set(genres) & set(row.genres or []):
            continue
        if isinstance(year_from, int) and (row.year is None or row.year < year_from):
            continue
        if isinstance(year_to, int) and (row.year is None or row.year > year_to):
            continue
        if not await item_accessible(db, row, user):
            continue
        items.append(item_brief(row))
        if len(items) >= body.limit:
            break
    return {
        "query": body.q,
        "interpretation": interpretation,
        "items": items,
        "total": len(items),
    }


@router.get("")
async def search_items(
    user: CurrentUser,
    ctx: CtxDep,
    db: DbDep,
    q: str = Query(min_length=1, max_length=100),
    kind: str | None = Query(default=None),
    limit: int = Query(default=40, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=1000),
) -> dict[str, Any]:
    ids = await ctx.search.search_ids(db, q, limit=offset + limit + 40)
    rows: list[MediaItem] = []
    if ids:
        result = (
            (await db.execute(select(MediaItem).where(MediaItem.id.in_(ids), MediaItem.deleted_at.is_(None))))
            .scalars()
            .all()
        )
        by_id = {row.id: row for row in result}
        for item_id in ids:
            row = by_id.get(item_id)
            if row is None:
                continue
            if (row.kind or "").endswith(".season"):
                continue
            if kind and row.kind != kind and not (row.kind or "").startswith(kind + "."):
                continue
            if not await item_accessible(db, row, user):
                continue
            rows.append(row)
    total = len(rows)
    page = rows[offset : offset + limit]
    return {
        "query": q,
        "items": [item_brief(row) for row in page],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/suggest")
async def suggest(
    user: CurrentUser,
    ctx: CtxDep,
    db: DbDep,
    q: str = Query(min_length=1, max_length=100),
    limit: int = Query(default=8, ge=1, le=20),
) -> dict[str, Any]:
    ids = await ctx.search.search_ids(db, q, limit=24)
    if not ids:
        return {"items": []}
    rows = (
        (await db.execute(select(MediaItem).where(MediaItem.id.in_(ids), MediaItem.deleted_at.is_(None))))
        .scalars()
        .all()
    )
    by_id = {row.id: row for row in rows}
    items: list[dict[str, Any]] = []
    seen_libraries: set[str] = set()
    for item_id in ids:
        row = by_id.get(item_id)
        if row is None or (row.kind or "").endswith(_NON_TOP_SUFFIXES):
            continue
        if row.parent_id is not None:
            continue
        if not await item_accessible(db, row, user):
            continue
        items.append(
            {
                "id": row.id,
                "title": row.title,
                "kind": row.kind,
                "poster": row.poster,
                "year": row.year,
                "rating": round(row.rating_value, 1) if row.rating_value else None,
            }
        )
        _ = seen_libraries
        if len(items) >= limit:
            break
    return {"items": items}
