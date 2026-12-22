"""片单 / 合集 (Collections): personal, ordered lists of media items."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Collection, CollectionItem, MediaItem, utcnow
from ..serializers import item_brief
from .deps import CurrentUser, DbDep, api_error

router = APIRouter(prefix="/me/collections", tags=["collections"])


class CollectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    isPublic: bool = False


class CollectionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    isPublic: bool | None = None


class CollectionItemAdd(BaseModel):
    itemId: str


async def _get_owned(db: AsyncSession, collection_id: str, user_id: str) -> Collection:
    collection = await db.get(Collection, collection_id)
    if collection is None or collection.user_id != user_id:
        raise api_error(404, "collection_not_found", "片单不存在")
    return collection


async def _payload(
    db: AsyncSession, collection: Collection, *, contains_item: str | None = None
) -> dict[str, Any]:
    rows = (
        await db.execute(
            select(CollectionItem, MediaItem)
            .join(MediaItem, MediaItem.id == CollectionItem.item_id)
            .where(CollectionItem.collection_id == collection.id, MediaItem.deleted_at.is_(None))
            .order_by(CollectionItem.position, CollectionItem.added_at)
        )
    ).all()
    items = [item for _link, item in rows]
    payload: dict[str, Any] = {
        "id": collection.id,
        "name": collection.name,
        "description": collection.description or "",
        "isPublic": bool(collection.is_public),
        "itemCount": len(items),
        "cover": next((item.poster or item.backdrop for item in items if item.poster or item.backdrop), None),
        "items": [item_brief(item) for item in items[:120]],
        "createdAt": collection.created_at.isoformat() if collection.created_at else None,
    }
    if contains_item is not None:
        payload["contains"] = any(item.id == contains_item for item in items)
    return payload


@router.get("")
async def list_collections(
    user: CurrentUser,
    db: DbDep,
    itemId: str | None = Query(default=None, description="同时标注每个片单是否包含该条目"),
) -> dict[str, Any]:
    collections = (
        (
            await db.execute(
                select(Collection).where(Collection.user_id == user.id).order_by(Collection.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    items = [await _payload(db, collection, contains_item=itemId) for collection in collections]
    return {"items": items, "total": len(items)}


@router.post("")
async def create_collection(body: CollectionCreate, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    name = body.name.strip()
    if not name:
        raise api_error(422, "invalid_name", "片单名称不能为空")
    collection = Collection(
        user_id=user.id,
        name=name[:120],
        description=(body.description or "").strip()[:2000],
        is_public=bool(body.isPublic),
        created_at=utcnow(),
    )
    db.add(collection)
    await db.commit()
    await db.refresh(collection)
    return {"collection": await _payload(db, collection)}


@router.get("/{collection_id}")
async def get_collection(collection_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    collection = await _get_owned(db, collection_id, user.id)
    return {"collection": await _payload(db, collection)}


@router.patch("/{collection_id}")
async def update_collection(
    collection_id: str, body: CollectionUpdate, user: CurrentUser, db: DbDep
) -> dict[str, Any]:
    collection = await _get_owned(db, collection_id, user.id)
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise api_error(422, "invalid_name", "片单名称不能为空")
        collection.name = name[:120]
    if body.description is not None:
        collection.description = body.description.strip()[:2000]
    if body.isPublic is not None:
        collection.is_public = bool(body.isPublic)
    await db.commit()
    await db.refresh(collection)
    return {"collection": await _payload(db, collection)}


@router.delete("/{collection_id}")
async def delete_collection(collection_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    collection = await _get_owned(db, collection_id, user.id)
    await db.execute(delete(CollectionItem).where(CollectionItem.collection_id == collection.id))
    await db.delete(collection)
    await db.commit()
    return {"ok": True}


@router.post("/{collection_id}/items")
async def add_collection_item(
    collection_id: str, body: CollectionItemAdd, user: CurrentUser, db: DbDep
) -> dict[str, Any]:
    collection = await _get_owned(db, collection_id, user.id)
    item = await db.get(MediaItem, body.itemId)
    if item is None or item.deleted_at is not None:
        raise api_error(404, "not_found", "条目不存在")
    existing = await db.get(CollectionItem, (collection.id, item.id))
    if existing is None:
        max_position = (
            await db.execute(
                select(func.coalesce(func.max(CollectionItem.position), -1)).where(
                    CollectionItem.collection_id == collection.id
                )
            )
        ).scalar_one()
        db.add(
            CollectionItem(
                collection_id=collection.id,
                item_id=item.id,
                position=int(max_position or -1) + 1,
                added_at=utcnow(),
            )
        )
        await db.commit()
    return {"collection": await _payload(db, collection)}


@router.delete("/{collection_id}/items/{item_id}")
async def remove_collection_item(
    collection_id: str, item_id: str, user: CurrentUser, db: DbDep
) -> dict[str, Any]:
    collection = await _get_owned(db, collection_id, user.id)
    await db.execute(
        delete(CollectionItem).where(
            CollectionItem.collection_id == collection.id, CollectionItem.item_id == item_id
        )
    )
    await db.commit()
    return {"collection": await _payload(db, collection)}
