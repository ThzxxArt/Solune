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


def age_allowed(item: MediaItem | None, user: Any, *, public_only: bool = False) -> bool:
    if item is None:
        return False
    rating = int(getattr(item, "age_rating", 0) or 0)
    if public_only:
        return rating == 0 or rating <= 6
    limit = parental_limit(user)
    return limit == 0 or rating <= limit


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
        if not can_access_library(library, user, public_only=public_only):
            return False
    return age_allowed(item, user, public_only=public_only)


def age_condition(user: Any, *, public_only: bool = False):
    """SQLAlchemy condition limiting items by the viewer's parental setting (or ``None``)."""

    if public_only:
        return MediaItem.age_rating <= 6
    limit = parental_limit(user)
    return MediaItem.age_rating <= limit if limit > 0 else None
