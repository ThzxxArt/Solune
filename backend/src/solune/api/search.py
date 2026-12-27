"""Unified search and suggestions (FTS5 + pinyin + Traditional/Simplified)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..access import filter_accessible_items
from ..models import MediaItem
from ..serializers import item_brief
from .deps import CtxDep, CurrentUser, DbDep

router = APIRouter(prefix="/search", tags=["search"])

_NON_TOP_SUFFIXES = (".season", ".episode", ".track", ".image")
_MAX_SEARCH_SCAN = 5000
_ROW_BATCH = 400


class AssistantRequest(BaseModel):
    q: str = Field(min_length=1, max_length=300)
    limit: int = Field(default=20, ge=1, le=50)


async def _rows_by_id(db: AsyncSession, ids: list[str]) -> dict[str, MediaItem]:
    rows: dict[str, MediaItem] = {}
    for start in range(0, len(ids), _ROW_BATCH):
        chunk = ids[start : start + _ROW_BATCH]
        result = (
            (
                await db.execute(
                    select(MediaItem).where(
                        MediaItem.id.in_(chunk),
                        MediaItem.deleted_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        for row in result:
            rows[row.id] = row
    return rows


async def _search_visible(
    ctx: CtxDep,
    db: AsyncSession,
    query: str,
    user: Any,
    *,
    limit: int,
    kind: str | None = None,
    top_only: bool = False,
    accept: Callable[[MediaItem], bool] | None = None,
) -> tuple[list[MediaItem], bool]:
    """Collect up to ``limit`` accessible matches, expanding the candidate window.

    Hidden items (restricted libraries, parental ratings, deleted rows) must not consume the
    result quota of the search index. The second tuple value reports whether the candidate
    window was full when we stopped, i.e. more indexed matches may exist beyond the scan cap.
    """

    if limit <= 0:
        return [], False
    window = min(_MAX_SEARCH_SCAN, max(120, limit + 40))
    while True:
        ids = await ctx.search.search_ids(db, query, limit=window)
        rows_by_id = await _rows_by_id(db, ids)
        candidates: list[MediaItem] = []
        for item_id in ids:
            row = rows_by_id.get(item_id)
            if row is None:
                continue
            row_kind = row.kind or ""
            if row_kind.endswith(".season"):
                continue
            if top_only and (row_kind.endswith(_NON_TOP_SUFFIXES) or row.parent_id is not None):
                continue
            if kind and row_kind != kind and not row_kind.startswith(kind + "."):
                continue
            if accept is not None and not accept(row):
                continue
            candidates.append(row)
        visible = await filter_accessible_items(db, candidates, user)
        if len(visible) >= limit:
            return visible[:limit], len(ids) >= window
        full_window = len(ids) >= window
        if not full_window or window >= _MAX_SEARCH_SCAN:
            return visible, full_window
        next_window = min(_MAX_SEARCH_SCAN, window * 2)
        if next_window <= window:
            return visible, full_window
        window = next_window


@router.post("/assistant")
async def assistant_search(
    body: AssistantRequest, user: CurrentUser, ctx: CtxDep, db: DbDep
) -> dict[str, Any]:
    """Natural-language search: an AI plugin (or local heuristics) interprets the query."""

    interpretation = await ctx.assistant.interpret(body.q)
    raw_kinds = interpretation.get("kinds") or []
    raw_genres = interpretation.get("genres") or []
    kinds = [kind for kind in raw_kinds if isinstance(kind, str) and kind]
    genres = [genre for genre in raw_genres if isinstance(genre, str) and genre]
    year_from = interpretation.get("yearFrom")
    year_to = interpretation.get("yearTo")

    def accept(row: MediaItem) -> bool:
        if kinds and not any(row.kind == kind or (row.kind or "").startswith(kind + ".") for kind in kinds):
            return False
        if genres and not set(genres) & set(row.genres or []):
            return False
        if isinstance(year_from, int) and (row.year is None or row.year < year_from):
            return False
        return not (isinstance(year_to, int) and (row.year is None or row.year > year_to))

    selected: list[MediaItem] = []
    seen: set[str] = set()

    async def collect(query: str, limit: int) -> None:
        rows, _truncated = await _search_visible(
            ctx,
            db,
            query,
            user,
            limit=limit,
            top_only=True,
            accept=accept,
        )
        for row in rows:
            if row.id in seen:
                continue
            seen.add(row.id)
            selected.append(row)
            if len(selected) >= 60:
                return

    for keyword in interpretation.get("keywords") or []:
        await collect(str(keyword), 30)
        if len(selected) >= 60:
            break
    if not selected:
        await collect(body.q, max(body.limit, 20))

    return {
        "query": body.q,
        "interpretation": interpretation,
        "items": [item_brief(row) for row in selected[: body.limit]],
        "total": len(selected),
        "hasMore": len(selected) > body.limit,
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
    scan_limit = offset + limit + 40
    rows, truncated = await _search_visible(
        ctx,
        db,
        q,
        user,
        limit=scan_limit,
        kind=kind,
    )
    if truncated or len(rows) >= scan_limit:
        # The initial scan window was filled; expand to the full candidate cap so `total`
        # (and hasMore) stay independent of the requested limit/offset page window.
        rows, truncated = await _search_visible(
            ctx,
            db,
            q,
            user,
            limit=_MAX_SEARCH_SCAN,
            kind=kind,
        )
    page = rows[offset : offset + limit]
    has_more = len(rows) > offset + limit or (truncated and len(rows) <= offset + limit)
    return {
        "query": q,
        "items": [item_brief(row) for row in page],
        "total": len(rows),
        "limit": limit,
        "offset": offset,
        "hasMore": has_more,
    }


@router.get("/suggest")
async def suggest(
    user: CurrentUser,
    ctx: CtxDep,
    db: DbDep,
    q: str = Query(min_length=1, max_length=100),
    limit: int = Query(default=8, ge=1, le=20),
) -> dict[str, Any]:
    rows, _truncated = await _search_visible(
        ctx,
        db,
        q,
        user,
        limit=limit,
        top_only=True,
    )
    return {
        "items": [
            {
                "id": row.id,
                "title": row.title,
                "kind": row.kind,
                "poster": row.poster,
                "year": row.year,
                "rating": round(row.rating_value, 1) if row.rating_value else None,
            }
            for row in rows
        ]
    }
