"""User-side library, item, home, favorites and history endpoints."""

from __future__ import annotations

import asyncio
import inspect
import json
import math
import re
from collections import Counter
from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import Response
from sqlalchemy import String, and_, cast, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..access import (
    accessible_item_conditions,
    age_condition,
    can_access_library,
    filter_accessible_items,
    item_accessible,
)
from ..db import upsert_row
from ..images import is_valid_image_key
from ..kinds import (
    episode_kind,
    image_kind,
    kind_by_kind,
    kind_for_library,
    nav_kinds,
    season_kind,
    track_kind,
)
from ..models import (
    ExternalId,
    Favorite,
    Library,
    MediaCredit,
    MediaFile,
    MediaItem,
    Person,
    PlaybackState,
    utcnow,
)
from ..naming import escape_like, like_contains
from ..posters import POSTER_TEMPLATES, poster_metadata, render_share_poster
from ..serializers import file_public, item_brief, library_public, progress_public
from .deps import CtxDep, CurrentUser, DbDep, api_error

router = APIRouter(tags=["library"])

_LEAF_SUFFIXES = (".episode", ".track", ".image", ".season")


def _json_array_contains(column: Any, value: str) -> Any:
    """Match an element inside a JSON list column across raw and ``\\uXXXX``-escaped text."""

    text = func.coalesce(cast(column, String), "")
    clauses = [text.like(f'%"{escape_like(value)}"%', escape="!")]
    escaped = escape_like(json.dumps(value, ensure_ascii=True)[1:-1])
    if escaped != escape_like(value):
        clauses.append(text.like(f'%"{escaped}"%', escape="!"))
    return or_(*clauses)


def _json_text_like(column: Any, value: str) -> Any:
    """Case-insensitive LIKE pre-filter for JSON columns whose non-ASCII may be escaped on disk."""

    text = func.lower(func.coalesce(cast(column, String), ""))
    clauses = [text.like(like_contains(value), escape="!")]
    encoded = json.dumps(value, ensure_ascii=True)[1:-1]
    if encoded != value:
        clauses.append(text.like(like_contains(encoded), escape="!"))
    return or_(*clauses)


async def get_library_or_404(db: AsyncSession, library_id: str) -> Library:
    library = await db.get(Library, library_id)
    if library is None:
        raise api_error(404, "library_not_found", "媒体库不存在")
    return library


async def library_payloads(
    ctx: CtxDep, db: AsyncSession, libraries: list[Library], user: Any | None = None
) -> dict[str, dict[str, Any]]:
    """Assemble user-side library payloads with batched counts and covers."""

    if not libraries:
        return {}
    age_filter = age_condition(user) if user is not None else None
    ids = [library.id for library in libraries]
    kinds = sorted({library.kind for library in libraries})
    counts: dict[tuple[str, str], int] = {}
    covers: dict[tuple[str, str], str | None] = {}
    for start in range(0, len(ids), 400):
        chunk = ids[start : start + 400]
        count_conditions = [
            MediaItem.library_id.in_(chunk),
            MediaItem.kind.in_(kinds),
            MediaItem.deleted_at.is_(None),
        ]
        cover_conditions = [
            *count_conditions,
            MediaItem.poster.is_not(None),
        ]
        if age_filter is not None:
            count_conditions.append(age_filter)
            cover_conditions.append(age_filter)
        count_rows = await db.execute(
            select(MediaItem.library_id, MediaItem.kind, func.count())
            .select_from(MediaItem)
            .where(*count_conditions)
            .group_by(MediaItem.library_id, MediaItem.kind)
        )
        for library_id, kind, count in count_rows.all():
            counts[(str(library_id), str(kind))] = int(count)
        ranked = (
            select(
                MediaItem.library_id.label("library_id"),
                MediaItem.kind.label("kind"),
                MediaItem.poster.label("poster"),
                func.row_number()
                .over(
                    partition_by=[MediaItem.library_id, MediaItem.kind],
                    order_by=[MediaItem.created_at.desc(), MediaItem.id.desc()],
                )
                .label("rn"),
            )
            .where(*cover_conditions)
            .subquery()
        )
        cover_rows = await db.execute(
            select(ranked.c.library_id, ranked.c.kind, ranked.c.poster).where(ranked.c.rn == 1)
        )
        for library_id, kind, poster in cover_rows.all():
            covers[(str(library_id), str(kind))] = poster
    payloads: dict[str, dict[str, Any]] = {}
    for library in libraries:
        spec = kind_for_library(ctx.registry, library.kind)
        key = (str(library.id), str(library.kind))
        payloads[library.id] = library_public(
            library,
            spec.to_dict() if spec else None,
            counts.get(key, 0),
            covers.get(key),
        )
    return payloads


async def library_payload(
    ctx: CtxDep, db: AsyncSession, library: Library, user: Any | None = None
) -> dict[str, Any]:
    return (await library_payloads(ctx, db, [library], user))[library.id]


async def _progress_map(db: AsyncSession, user_id: str, ids: list[str]) -> dict[str, PlaybackState]:
    if not ids:
        return {}
    rows = (
        (
            await db.execute(
                select(PlaybackState).where(PlaybackState.user_id == user_id, PlaybackState.item_id.in_(ids))
            )
        )
        .scalars()
        .all()
    )
    return {row.item_id: row for row in rows}


async def _favorite_ids(db: AsyncSession, user_id: str, ids: list[str]) -> set[str]:
    if not ids:
        return set()
    rows = (
        await db.execute(
            select(Favorite.item_id).where(Favorite.user_id == user_id, Favorite.item_id.in_(ids))
        )
    ).all()
    return {str(r[0]) for r in rows}


# --------------------------------------------------------------------------- #
# Libraries
# --------------------------------------------------------------------------- #


@router.get("/libraries")
async def list_libraries(user: CurrentUser, ctx: CtxDep, db: DbDep) -> dict[str, Any]:
    libraries = (
        (await db.execute(select(Library).order_by(Library.sort_order, Library.created_at))).scalars().all()
    )
    libraries = [lib for lib in libraries if can_access_library(lib, user)]
    payloads = await library_payloads(ctx, db, libraries, user)
    return {
        "items": [payloads[lib.id] for lib in libraries],
        "kinds": [spec.to_dict() for spec in nav_kinds(ctx.registry)],
    }


@router.get("/libraries/{library_id}")
async def get_library(library_id: str, user: CurrentUser, ctx: CtxDep, db: DbDep) -> dict[str, Any]:
    library = await get_library_or_404(db, library_id)
    if not can_access_library(library, user):
        raise api_error(404, "library_not_found", "媒体库不存在")
    payload = await library_payload(ctx, db, library, user)
    age_filter = age_condition(user)
    conditions = [
        MediaItem.library_id == library.id,
        MediaItem.kind == library.kind,
        MediaItem.deleted_at.is_(None),
    ]
    if age_filter is not None:
        conditions.append(age_filter)
    rows = (await db.execute(select(MediaItem.genres, MediaItem.year).where(*conditions))).all()
    genre_counter: Counter[str] = Counter()
    years: list[int] = []
    for genres, year in rows:
        for genre in genres or []:
            cleaned = str(genre).strip()
            if cleaned:
                genre_counter[cleaned] += 1
        if year:
            years.append(int(year))
    payload["filters"] = {
        "genres": [
            genre
            for genre, _count in sorted(genre_counter.items(), key=lambda entry: (-entry[1], entry[0]))[:30]
        ],
        "yearMin": min(years) if years else None,
        "yearMax": max(years) if years else None,
    }
    return {"library": payload}


@router.get("/libraries/{library_id}/items")
async def list_library_items(
    library_id: str,
    user: CurrentUser,
    ctx: CtxDep,
    db: DbDep,
    sort: str = Query(default="recent"),
    genre: str | None = Query(default=None),
    year_from: int | None = Query(default=None),
    year_to: int | None = Query(default=None),
    q: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1, le=1_000_000),
    page_size: int = Query(default=40, ge=1, le=100),
) -> dict[str, Any]:
    library = await get_library_or_404(db, library_id)
    if not can_access_library(library, user):
        raise api_error(404, "library_not_found", "媒体库不存在")
    conditions = [
        MediaItem.library_id == library.id,
        MediaItem.kind == library.kind,
        MediaItem.deleted_at.is_(None),
    ]
    age_filter = age_condition(user)
    if age_filter is not None:
        conditions.append(age_filter)
    if genre:
        conditions.append(_json_array_contains(MediaItem.genres, genre))
    if year_from is not None:
        if (
            year_from < 0
            or year_from > 9999
            or (year_to is not None and (year_to < 0 or year_to > 9999 or year_from > year_to))
        ):
            raise api_error(422, "invalid_year_range", "年份筛选范围不合法")
        conditions.append(MediaItem.year >= year_from)
    if year_to is not None:
        if year_to < 0 or year_to > 9999:
            raise api_error(422, "invalid_year_range", "年份筛选范围不合法")
        conditions.append(MediaItem.year <= year_to)
    if q and q.strip():
        needle = q.strip().lower()
        like = like_contains(needle)
        conditions.append(
            func.lower(MediaItem.title).like(like, escape="!")
            | func.lower(func.coalesce(MediaItem.original_title, "")).like(like, escape="!")
            | _json_text_like(MediaItem.aliases, needle)
        )

    total = int(
        (await db.execute(select(func.count()).select_from(MediaItem).where(*conditions))).scalar_one()
    )
    order = {
        "recent": (MediaItem.created_at.desc(),),
        "updated": (MediaItem.updated_at.desc(),),
        "title": (MediaItem.sort_title.asc(),),
        "rating": (MediaItem.rating_value.desc(), MediaItem.sort_title.asc()),
        "year": (MediaItem.year.desc().nullslast(), MediaItem.sort_title.asc()),
    }.get(sort, (MediaItem.created_at.desc(),))
    rows = (
        (
            await db.execute(
                select(MediaItem)
                .where(*conditions)
                .order_by(*order)
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return {
        "items": [item_brief(row) for row in rows],
        "total": total,
        "page": page,
        "pageSize": page_size,
        "library": await library_payload(ctx, db, library, user),
    }


# --------------------------------------------------------------------------- #
# Items
# --------------------------------------------------------------------------- #


async def build_item_detail(ctx: CtxDep, db: AsyncSession, item: MediaItem, user: Any) -> dict[str, Any]:
    user_id = user.id
    data = item_brief(item)
    data["overview"] = item.overview or ""

    library = await db.get(Library, item.library_id) if item.library_id else None
    spec = None
    if library is not None:
        spec = kind_for_library(ctx.registry, library.kind)
        data["library"] = {
            "id": library.id,
            "name": library.name,
            "kind": library.kind,
            "kindInfo": spec.to_dict() if spec else None,
        }
    if spec is None:
        spec = kind_by_kind(ctx.registry, item.kind)
    ep_kind = episode_kind(spec.kind) if spec else None
    tr_kind = track_kind(spec.kind) if spec else None
    img_kind = image_kind(spec.kind) if spec else None
    season_kind_name = season_kind(spec.kind) if spec else None
    is_series_root = bool(
        library is not None and item.kind == library.kind and spec is not None and spec.structure == "series"
    )

    files = (
        (
            await db.execute(
                select(MediaFile)
                .where(MediaFile.item_id == item.id, MediaFile.missing_at.is_(None))
                .order_by(MediaFile.added_at)
            )
        )
        .scalars()
        .all()
    )
    data["files"] = [file_public(f) for f in files]
    data["playable"] = bool(files)

    state = await db.get(PlaybackState, (user_id, item.id))
    data["progress"] = progress_public(state) if state else None
    data["favorite"] = (await db.get(Favorite, (user_id, item.id))) is not None

    credit_rows = (
        await db.execute(
            select(Person.id, Person.name, MediaCredit.role, MediaCredit.character_, Person.avatar)
            .join(MediaCredit, MediaCredit.person_id == Person.id)
            .where(MediaCredit.item_id == item.id)
            .order_by(MediaCredit.sort_order)
        )
    ).all()
    data["cast"] = [
        {"id": r[0], "name": r[1], "role": r[2], "character": r[3], "avatar": r[4]} for r in credit_rows
    ]
    ext_rows = (
        await db.execute(
            select(ExternalId.provider, ExternalId.external_id).where(ExternalId.item_id == item.id)
        )
    ).all()
    data["externalIds"] = {r[0]: r[1] for r in ext_rows}

    if item.series_id and item.series_id != item.id:
        series = await db.get(MediaItem, item.series_id)
        if series is not None and await item_accessible(db, series, user):
            data["series"] = item_brief(series)
    if item.parent_id and ep_kind and item.kind == ep_kind:
        season = await db.get(MediaItem, item.parent_id)
        if season is not None and season.kind == season_kind_name and await item_accessible(db, season, user):
            data["season"] = item_brief(season)

    accessible_conditions = await accessible_item_conditions(db, user)
    child_conditions = [MediaItem.parent_id == item.id, *accessible_conditions]
    total_children = int(
        (await db.execute(select(func.count()).select_from(MediaItem).where(*child_conditions))).scalar_one()
    )
    children = (
        (
            await db.execute(
                select(MediaItem)
                .where(*child_conditions)
                .order_by(MediaItem.sort_index, MediaItem.title)
                .limit(500)
            )
        )
        .scalars()
        .all()
    )
    if children:
        child_ids = [c.id for c in children]
        states = await _progress_map(db, user_id, child_ids)
        season_ids = [
            child.id
            for child in children
            if is_series_root and season_kind_name and child.kind == season_kind_name and ep_kind
        ]
        season_stats: dict[str, tuple[int, int]] = {}
        if season_ids:
            # Aggregate every season's episode / watched counts in two queries instead of two
            # queries per season (series with many seasons previously scaled linearly).
            episode_counts = {
                str(parent_id): int(count)
                for parent_id, count in (
                    await db.execute(
                        select(MediaItem.parent_id, func.count(MediaItem.id))
                        .where(
                            MediaItem.parent_id.in_(season_ids),
                            MediaItem.kind == ep_kind,
                            *accessible_conditions,
                        )
                        .group_by(MediaItem.parent_id)
                    )
                ).all()
            }
            watched_counts = {
                str(parent_id): int(count)
                for parent_id, count in (
                    await db.execute(
                        select(MediaItem.parent_id, func.count(PlaybackState.item_id))
                        .select_from(PlaybackState)
                        .join(MediaItem, MediaItem.id == PlaybackState.item_id)
                        .where(
                            PlaybackState.user_id == user_id,
                            PlaybackState.finished.is_(True),
                            MediaItem.parent_id.in_(season_ids),
                            MediaItem.kind == ep_kind,
                            *accessible_conditions,
                        )
                        .group_by(MediaItem.parent_id)
                    )
                ).all()
            }
            for season_id in season_ids:
                season_stats[season_id] = (
                    episode_counts.get(season_id, 0),
                    watched_counts.get(season_id, 0),
                )
        child_list: list[dict[str, Any]] = []
        for child in children:
            brief = item_brief(child, states.get(child.id))
            if child.id in season_stats:
                episode_count, watched_count = season_stats[child.id]
                brief["extra"] = {
                    **brief.get("extra", {}),
                    "episodeCount": episode_count,
                    "watchedCount": watched_count,
                }
            child_list.append(brief)
        data["children"] = child_list
    else:
        data["children"] = []
    data["childrenTotal"] = total_children
    _ = (tr_kind, img_kind, inspect)
    return data


@router.get("/items/{item_id}")
async def get_item(item_id: str, user: CurrentUser, ctx: CtxDep, db: DbDep) -> dict[str, Any]:
    item = await db.get(MediaItem, item_id)
    if item is None or item.deleted_at is not None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "条目不存在")
    return {"item": await build_item_detail(ctx, db, item, user)}


@router.get("/items/{item_id}/children")
async def list_children(
    item_id: str,
    user: CurrentUser,
    db: DbDep,
    page: int = Query(default=1, ge=1, le=1_000_000),
    page_size: int = Query(default=100, ge=1, le=300),
    offset: int | None = Query(default=None, ge=0, le=1_000_000),
) -> dict[str, Any]:
    item = await db.get(MediaItem, item_id)
    if item is None or item.deleted_at is not None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "条目不存在")
    conditions = [MediaItem.parent_id == item.id, *(await accessible_item_conditions(db, user))]
    total = int(
        (await db.execute(select(func.count()).select_from(MediaItem).where(*conditions))).scalar_one()
    )
    effective_offset = offset if offset is not None else (page - 1) * page_size
    rows = (
        (
            await db.execute(
                select(MediaItem)
                .where(*conditions)
                .order_by(MediaItem.sort_index, MediaItem.title)
                .limit(page_size)
                .offset(effective_offset)
            )
        )
        .scalars()
        .all()
    )
    states = await _progress_map(db, user.id, [row.id for row in rows])
    return {
        "items": [item_brief(row, states.get(row.id)) for row in rows],
        "total": total,
        "page": page,
        "pageSize": page_size,
        "offset": effective_offset,
    }


def _default_similarity(base: dict[str, Any], candidate: dict[str, Any]) -> float:
    if base["id"] == candidate["id"]:
        return -100.0
    shared_genres = len(set(base.get("genres") or []) & set(candidate.get("genres") or []))
    shared_tags = len(set(base.get("tags") or []) & set(candidate.get("tags") or []))
    score = shared_genres * 2.0 + shared_tags * 1.0
    if base.get("year") and candidate.get("year"):
        gap = abs(int(base["year"]) - int(candidate["year"]))
        if gap == 0:
            score += 0.6
        elif gap <= 2:
            score += 0.3
    if base.get("collection") and base.get("collection") == candidate.get("collection"):
        score += 3.0
    score += float(candidate.get("rating") or 0) * 0.15
    return score


@router.get("/items/{item_id}/similar")
async def similar_items(
    item_id: str, user: CurrentUser, ctx: CtxDep, db: DbDep, limit: int = Query(default=12, ge=1, le=30)
) -> dict[str, Any]:
    item = await db.get(MediaItem, item_id)
    if item is None or item.deleted_at is not None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "条目不存在")
    library = await db.get(Library, item.library_id) if item.library_id else None
    if library is None:
        return {"items": []}
    base_item = item
    if item.kind != library.kind and item.series_id:
        series = await db.get(MediaItem, item.series_id)
        if series is not None and series.kind == library.kind:
            base_item = series

    candidate_conditions = [
        MediaItem.library_id == library.id,
        MediaItem.kind == library.kind,
        MediaItem.id != base_item.id,
        MediaItem.deleted_at.is_(None),
    ]
    age_filter = age_condition(user)
    if age_filter is not None:
        candidate_conditions.append(age_filter)
    candidates = (
        (
            await db.execute(
                select(MediaItem)
                .where(*candidate_conditions)
                .order_by(MediaItem.rating_value.desc(), MediaItem.updated_at.desc())
                .limit(150)
            )
        )
        .scalars()
        .all()
    )
    if not candidates:
        return {"items": []}

    def summary(row: MediaItem) -> dict[str, Any]:
        return {
            "id": row.id,
            "title": row.title,
            "genres": row.genres or [],
            "tags": row.tags or [],
            "year": row.year,
            "rating": row.rating_value,
            "collection": (row.extra or {}).get("collection"),
            "kind": row.kind,
        }

    base = summary(base_item)
    scorer = ctx.registry.one("recommend.similar")
    impl = scorer.impl if scorer is not None and hasattr(scorer.impl, "score") else None

    scores: list[float] = []
    if impl is not None:
        semaphore = asyncio.Semaphore(8)

        async def score_candidate(candidate: MediaItem) -> float:
            cand = summary(candidate)
            try:
                async with semaphore:
                    value = impl.score(base, cand)
                    if inspect.isawaitable(value):
                        value = await asyncio.wait_for(value, timeout=5.0)
                score = float(value)
                if not math.isfinite(score):
                    raise ValueError("non-finite similarity score")
                return score
            except Exception:
                return _default_similarity(base, cand)

        scores = list(await asyncio.gather(*(score_candidate(candidate) for candidate in candidates)))
    else:
        scores = [_default_similarity(base, summary(candidate)) for candidate in candidates]
    scored: list[tuple[float, MediaItem]] = list(zip(scores, candidates, strict=True))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    positive = [row for score, row in scored if score > 0][:limit]
    if len(positive) < limit:
        seen = {row.id for row in positive}
        for _, row in scored:
            if row.id not in seen:
                positive.append(row)
                seen.add(row.id)
            if len(positive) >= limit:
                break
    return {"items": [item_brief(row) for row in positive]}


@router.post("/items/{item_id}/favorite")
async def add_favorite(item_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    item = await db.get(MediaItem, item_id)
    if item is None or item.deleted_at is not None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "条目不存在")
    await upsert_row(
        db,
        Favorite,
        {"user_id": user.id, "item_id": item_id, "created_at": utcnow()},
        index_elements=[Favorite.user_id, Favorite.item_id],
        update_columns=[],
    )
    await db.commit()
    return {"favorite": True}


@router.delete("/items/{item_id}/favorite")
async def remove_favorite(item_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    await db.execute(delete(Favorite).where(Favorite.user_id == user.id, Favorite.item_id == item_id))
    await db.commit()
    return {"favorite": False}


# --------------------------------------------------------------------------- #
# Personal views
# --------------------------------------------------------------------------- #


@router.get("/me/home")
async def home(user: CurrentUser, ctx: CtxDep, db: DbDep) -> dict[str, Any]:
    libraries = (
        (await db.execute(select(Library).order_by(Library.sort_order, Library.created_at))).scalars().all()
    )
    libraries = [lib for lib in libraries if can_access_library(lib, user)]
    payload_map = await library_payloads(ctx, db, libraries, user)
    lib_payloads = [payload_map[lib.id] for lib in libraries]
    age_filter = age_condition(user)

    hero: list[MediaItem] = []
    recently: list[MediaItem] = []
    if libraries:
        base_conditions = [
            MediaItem.deleted_at.is_(None),
            or_(*(and_(MediaItem.library_id == lib.id, MediaItem.kind == lib.kind) for lib in libraries)),
        ]
        if age_filter is not None:
            base_conditions.append(age_filter)
        hero = list(
            (
                await db.execute(
                    select(MediaItem)
                    .where(*base_conditions, MediaItem.backdrop.is_not(None))
                    .order_by(MediaItem.rating_value.desc(), MediaItem.updated_at.desc())
                    .limit(8)
                )
            )
            .scalars()
            .all()
        )
        recently = list(
            (
                await db.execute(
                    select(MediaItem).where(*base_conditions).order_by(MediaItem.created_at.desc()).limit(20)
                )
            )
            .scalars()
            .all()
        )
    if not hero:
        hero = list(recently[:6])

    # Continue watching — aggregate episodes by series, keep the latest per key.
    access_conditions = await accessible_item_conditions(db, user)
    state_rows = (
        await db.execute(
            select(PlaybackState, MediaItem)
            .join(MediaItem, MediaItem.id == PlaybackState.item_id)
            .where(
                PlaybackState.user_id == user.id,
                PlaybackState.finished.is_(False),
                PlaybackState.position_ms > 3000,
                *access_conditions,
            )
            .order_by(PlaybackState.updated_at.desc())
        )
    ).all()
    picked: list[tuple[PlaybackState, MediaItem]] = []
    seen_keys: set[str] = set()
    for state, item in state_rows:
        key = item.series_id if item.series_id and item.series_id != item.id else item.id
        if key in seen_keys:
            continue
        seen_keys.add(key)
        picked.append((state, item))
        if len(picked) >= 12:
            break
    parent_ids = {
        item.parent_id for _state, item in picked if item.parent_id and (item.kind or "").endswith(".episode")
    }
    series_ids = {item.series_id for _state, item in picked if item.series_id and item.series_id != item.id}
    related_ids = {item_id for item_id in parent_ids | series_ids if item_id}
    related: dict[str, MediaItem] = {}
    if related_ids:
        related_rows = (
            (await db.execute(select(MediaItem).where(MediaItem.id.in_(related_ids)))).scalars().all()
        )
        related = {row.id: row for row in await filter_accessible_items(db, list(related_rows), user)}
    continue_list: list[dict[str, Any]] = []
    for state, item in picked:
        entry: dict[str, Any] = {"item": item_brief(item, state), "progress": progress_public(state)}
        if item.series_id and item.series_id != item.id:
            series = related.get(item.series_id)
            if series is not None:
                entry["series"] = item_brief(series)
        if item.parent_id and (item.kind or "").endswith(".episode"):
            season = related.get(item.parent_id)
            if season is not None and (season.kind or "").endswith(".season"):
                entry["seasonNumber"] = season.season_number
        continue_list.append(entry)

    fav_rows = (
        await db.execute(
            select(Favorite, MediaItem)
            .join(MediaItem, MediaItem.id == Favorite.item_id)
            .where(Favorite.user_id == user.id, *access_conditions)
            .order_by(Favorite.created_at.desc())
            .limit(20)
        )
    ).all()
    favorites = [item_brief(item) for _favorite, item in fav_rows]

    return {
        "hero": [item_brief(row) for row in hero],
        "continueWatching": continue_list,
        "recentlyAdded": [item_brief(row) for row in recently],
        "libraries": lib_payloads,
        "favorites": favorites,
    }


@router.get("/me/history")
async def history(
    user: CurrentUser,
    db: DbDep,
    page: int = Query(default=1, ge=1, le=1_000_000),
    page_size: int = Query(default=30, ge=1, le=100),
) -> dict[str, Any]:
    access_conditions = await accessible_item_conditions(db, user)
    total = int(
        (
            await db.execute(
                select(func.count())
                .select_from(PlaybackState)
                .join(MediaItem, MediaItem.id == PlaybackState.item_id)
                .where(PlaybackState.user_id == user.id, *access_conditions)
            )
        ).scalar_one()
    )
    state_rows = (
        await db.execute(
            select(PlaybackState, MediaItem)
            .join(MediaItem, MediaItem.id == PlaybackState.item_id)
            .where(PlaybackState.user_id == user.id, *access_conditions)
            .order_by(PlaybackState.last_played_at.desc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
    ).all()
    series_ids = {
        item.series_id for _state, item in state_rows if item.series_id and item.series_id != item.id
    }
    series_map: dict[str, MediaItem] = {}
    if series_ids:
        series_rows = (
            (await db.execute(select(MediaItem).where(MediaItem.id.in_(series_ids)))).scalars().all()
        )
        series_map = {row.id: row for row in await filter_accessible_items(db, list(series_rows), user)}
    items: list[dict[str, Any]] = []
    for state, item in state_rows:
        entry: dict[str, Any] = {"item": item_brief(item), "progress": progress_public(state)}
        if item.series_id and item.series_id != item.id:
            series = series_map.get(item.series_id)
            if series is not None:
                entry["series"] = item_brief(series)
        items.append(entry)
    return {"items": items, "total": total, "page": page, "pageSize": page_size}


@router.get("/me/favorites")
async def list_favorites(
    user: CurrentUser,
    db: DbDep,
    page: int = Query(default=1, ge=1, le=1_000_000),
    page_size: int = Query(default=40, ge=1, le=100),
) -> dict[str, Any]:
    access_conditions = await accessible_item_conditions(db, user)
    total = int(
        (
            await db.execute(
                select(func.count())
                .select_from(Favorite)
                .join(MediaItem, MediaItem.id == Favorite.item_id)
                .where(Favorite.user_id == user.id, *access_conditions)
            )
        ).scalar_one()
    )
    rows = (
        await db.execute(
            select(Favorite, MediaItem)
            .join(MediaItem, MediaItem.id == Favorite.item_id)
            .where(Favorite.user_id == user.id, *access_conditions)
            .order_by(Favorite.created_at.desc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
    ).all()
    items: list[dict[str, Any]] = []
    for _favorite, item in rows:
        brief = item_brief(item)
        brief["favorite"] = True
        items.append(brief)
    return {"items": items, "total": total, "page": page, "pageSize": page_size}


@router.get("/posters/templates")
async def poster_templates(user: CurrentUser) -> dict[str, Any]:
    _ = user
    return {"items": POSTER_TEMPLATES}


@router.get("/items/{item_id}/share-poster")
async def item_share_poster(
    item_id: str,
    user: CurrentUser,
    ctx: CtxDep,
    db: DbDep,
    template: str = "classic",
    accent: str | None = None,
) -> Response:
    item = await db.get(MediaItem, item_id)
    if item is None or item.deleted_at is not None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "条目不存在")
    valid = {entry["id"] for entry in POSTER_TEMPLATES}
    if template not in valid:
        raise api_error(422, "invalid_template", "海报模板不存在")
    if accent is not None and not re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
        raise api_error(422, "invalid_accent", "强调色必须为 #RRGGBB 格式")
    image_path = None
    for key in (item.poster, item.backdrop):
        if is_valid_image_key(key):
            candidate = await asyncio.to_thread(ctx.images.ensure_variant, key, "lg")
            if candidate is not None and candidate.is_file():
                image_path = candidate
                break
    data = await asyncio.to_thread(
        render_share_poster,
        image_path=image_path,
        template=template,
        accent=accent,
        **poster_metadata(item),
    )
    return Response(
        content=data,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "private, max-age=300",
            "Content-Disposition": 'inline; filename="solune-poster.jpg"',
        },
    )


_ = _favorite_ids
