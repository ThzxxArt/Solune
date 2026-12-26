"""Library visibility and parental-rating helpers shared by user-facing APIs."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import case, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Library, MediaItem


def is_admin(user: Any) -> bool:
    return str(getattr(user, "role", "") or "") == "admin"


def can_access_library(library: Library | None, user: Any, *, public_only: bool = False) -> bool:
    """Whether ``user`` may see ``library``.

    ``restricted`` libraries are only visible to admins and explicitly allowed users.
    ``public_only`` is used for anonymous share-link views (no age bypass).
    """

    if library is None:
        return True
    if not public_only and is_admin(user):
        return True
    if (library.visibility or "public") == "public":
        return True
    if public_only:
        return False
    allowed = library.allowed_user_ids or []
    return str(getattr(user, "id", "") or "") in {str(value) for value in allowed}


def parental_limit(user: Any) -> int:
    """Maximum allowed age rating (0 = no limit). Admins are never limited."""

    if is_admin(user):
        return 0
    preferences = getattr(user, "preferences", None) or {}
    try:
        value = int(preferences.get("parentalMaxAge") or 0)
    except (TypeError, ValueError):
        return 0
    return max(0, min(21, value))


async def effective_age_rating(db: AsyncSession, item: MediaItem) -> int:
    """Highest age rating on ``item`` or its series/parent ancestors.

    Ratings are usually applied to the top-level series/album, while episodes, seasons and
    tracks keep the default ``0``.  Parents must therefore be considered so a child item can
    never bypass the parental limit configured for the viewer.
    """

    rating = int(getattr(item, "age_rating", 0) or 0)
    seen: set[str] = {str(item.id)}
    pending: list[str] = []
    for ancestor_id in (getattr(item, "parent_id", None), getattr(item, "series_id", None)):
        if ancestor_id and str(ancestor_id) not in seen:
            pending.append(str(ancestor_id))
    # Walk both the parent chain and the series link (episodes have a season parent and a series
    # pointer), so a rating placed on a season or on a parent item is inherited as well.
    while pending:
        next_id = pending.pop(0)
        if next_id in seen:
            continue
        seen.add(next_id)
        ancestor = await db.get(MediaItem, next_id)
        if ancestor is None:
            continue
        rating = max(rating, int(ancestor.age_rating or 0))
        for following in (ancestor.parent_id, ancestor.series_id):
            if following and str(following) not in seen:
                pending.append(str(following))
    return rating


def age_allowed(
    item: MediaItem | None, user: Any, *, public_only: bool = False, rating: int | None = None
) -> bool:
    if item is None:
        return False
    effective = int(getattr(item, "age_rating", 0) or 0) if rating is None else max(0, rating)
    if public_only:
        return effective == 0 or effective <= 6
    limit = parental_limit(user)
    return limit == 0 or effective <= limit


async def visible_library_ids(db: AsyncSession, user: Any, *, public_only: bool = False) -> set[str] | None:
    """Set of accessible library ids, or ``None`` when every library is visible."""

    if not public_only and is_admin(user):
        return None
    libraries = (await db.execute(select(Library))).scalars().all()
    return {lib.id for lib in libraries if can_access_library(lib, user, public_only=public_only)}


async def item_accessible(
    db: AsyncSession, item: MediaItem | None, user: Any, *, public_only: bool = False
) -> bool:
    if item is None or item.deleted_at is not None:
        return False
    if item.library_id:
        library = await db.get(Library, item.library_id)
        if library is None:
            return False
        if not can_access_library(library, user, public_only=public_only):
            return False
    effective = await effective_age_rating(db, item)
    return age_allowed(item, user, public_only=public_only, rating=effective)


async def accessible_item_conditions(db: AsyncSession, user: Any, *, public_only: bool = False) -> list[Any]:
    """SQL conditions equivalent to :func:`item_accessible` for list and search queries.

    Applying the visibility, deletion and inherited-rating rules once in SQL avoids the
    per-item ``item_accessible`` round trips that previously dominated history, favorites,
    collections and search responses.
    """

    conditions: list[Any] = [MediaItem.deleted_at.is_(None)]
    visible = await visible_library_ids(db, user, public_only=public_only)
    if visible is not None:
        if visible:
            conditions.append(or_(MediaItem.library_id.is_(None), MediaItem.library_id.in_(visible)))
        else:
            conditions.append(MediaItem.library_id.is_(None))
    age_filter = age_condition(user, public_only=public_only)
    if age_filter is not None:
        conditions.append(age_filter)
    return conditions


async def filter_accessible_items(
    db: AsyncSession,
    items: Sequence[MediaItem],
    user: Any,
    *,
    public_only: bool = False,
) -> list[MediaItem]:
    """Filter already-loaded items consistently with :func:`item_accessible`.

    Preserves input order while replacing per-item ancestor walks with one visibility query
    and one inherited-rating query.
    """

    candidates = [item for item in items if item is not None and item.deleted_at is None]
    if not candidates:
        return []
    visible = await visible_library_ids(db, user, public_only=public_only)
    if visible is not None:
        candidates = [item for item in candidates if not item.library_id or item.library_id in visible]
        if not candidates:
            return []
    age_filter = age_condition(user, public_only=public_only)
    if age_filter is not None:
        allowed_ids: set[str] = set()
        ids = [item.id for item in candidates]
        for start in range(0, len(ids), 400):
            chunk = ids[start : start + 400]
            rows = (
                (await db.execute(select(MediaItem.id).where(MediaItem.id.in_(chunk), age_filter)))
                .scalars()
                .all()
            )
            allowed_ids.update(str(item_id) for item_id in rows)
        candidates = [item for item in candidates if item.id in allowed_ids]
    return candidates


def _effective_age_condition(limit: int):
    """SQL condition matching ``effective_age_rating(item) <= limit``.

    A recursive CTE propagates each ancestor's rating down both ``parent_id`` and
    ``series_id`` links, so list/count queries cannot diverge from the per-item
    ``item_accessible`` check when a season/series carries the rating while its
    children keep the default ``0``.
    """

    max_depth = 32
    tree = (
        select(
            MediaItem.id.label("id"),
            MediaItem.age_rating.label("rating"),
            literal(0).label("depth"),
        )
        .select_from(MediaItem)
        .cte("age_tree", recursive=True)
    )
    descendant = (
        select(
            MediaItem.id.label("id"),
            case(
                (tree.c.rating > MediaItem.age_rating, tree.c.rating),
                else_=MediaItem.age_rating,
            ).label("rating"),
            (tree.c.depth + 1).label("depth"),
        )
        .select_from(MediaItem)
        .join(tree, or_(MediaItem.parent_id == tree.c.id, MediaItem.series_id == tree.c.id))
        .where(tree.c.depth < max_depth)
    )
    tree = tree.union_all(descendant)
    allowed_ids = select(tree.c.id).group_by(tree.c.id).having(func.max(tree.c.rating) <= limit)
    return MediaItem.id.in_(allowed_ids)


def age_condition(user: Any, *, public_only: bool = False):
    """SQLAlchemy condition limiting items by the viewer's parental setting (or ``None``).

    Uses the same inherited (series/season) rating rules as :func:`item_accessible`.
    """

    if public_only:
        return _effective_age_condition(6)
    limit = parental_limit(user)
    return _effective_age_condition(limit) if limit > 0 else None
