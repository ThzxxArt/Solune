"""Library visibility and parental-rating helpers shared by user-facing APIs."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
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


def age_condition(user: Any, *, public_only: bool = False):
    """SQLAlchemy condition limiting items by the viewer's parental setting (or ``None``)."""

    if public_only:
        return MediaItem.age_rating <= 6
    limit = parental_limit(user)
    return MediaItem.age_rating <= limit if limit > 0 else None
