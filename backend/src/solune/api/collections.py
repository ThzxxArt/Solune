"""片单 / 合集 (Collections): personal or collaborative lists, sharing and import/export."""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..access import accessible_item_conditions, filter_accessible_items
from ..db import upsert_row
from ..models import Collection, CollectionCollaborator, CollectionItem, MediaItem, User, utcnow
from ..serializers import iso, item_brief
from .deps import CurrentUser, DbDep, api_error

router = APIRouter(prefix="/me/collections", tags=["collections"])
shared_router = APIRouter(prefix="/shared", tags=["collections"])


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


class CollaboratorAdd(BaseModel):
    username: str = Field(min_length=1, max_length=64)


class ImportItem(BaseModel):
    itemId: str | None = None
    title: str = Field(min_length=1, max_length=512)
    kind: str | None = None
    year: int | None = None


class CollectionImport(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    items: list[ImportItem] = Field(default_factory=list, max_length=10000)


async def _role(db: AsyncSession, collection: Collection, user: User) -> str | None:
    if collection.user_id == user.id:
        return "owner"
    link = await db.get(CollectionCollaborator, (collection.id, user.id))
    return "editor" if link is not None else None


async def _get_accessible(
    db: AsyncSession, collection_id: str, user: User, *, owner_only: bool = False
) -> tuple[Collection, str]:
    collection = await db.get(Collection, collection_id)
    if collection is None:
        raise api_error(404, "collection_not_found", "片单不存在")
    role = await _role(db, collection, user)
    if role is None or (owner_only and role != "owner"):
        if role is not None and owner_only:
            raise api_error(403, "forbidden", "只有片单创建者可以执行该操作")
        raise api_error(404, "collection_not_found", "片单不存在")
    return collection, role


def _assemble_payload(
    collection: Collection,
    items: list[MediaItem],
    collaborators: list[dict[str, Any]],
    owner: User | None,
    *,
    contains_item: str | None = None,
    include_secret: bool = False,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": collection.id,
        "name": collection.name,
        "description": collection.description or "",
        "isPublic": bool(collection.is_public),
        "shared": bool(collection.share_token),
        "itemCount": len(items),
        "cover": next((item.poster or item.backdrop for item in items if item.poster or item.backdrop), None),
        "items": [item_brief(item) for item in items],
        "createdAt": iso(collection.created_at),
        "owner": {
            "id": collection.user_id,
            "username": owner.username if owner else "",
            "displayName": owner.display_name if owner else "",
        },
        "collaborators": collaborators,
    }
    if include_secret:
        payload["shareToken"] = collection.share_token
        if collection.share_token:
            payload["sharePath"] = f"/shared/collections/{collection.share_token}"
    if contains_item is not None:
        payload["contains"] = any(item.id == contains_item for item in items)
    return payload


async def _payload(
    db: AsyncSession,
    collection: Collection,
    *,
    contains_item: str | None = None,
    viewer: User | None = None,
    public_only: bool = False,
    include_secret: bool = False,
) -> dict[str, Any]:
    rows = (
        await db.execute(
            select(CollectionItem, MediaItem)
            .join(MediaItem, MediaItem.id == CollectionItem.item_id)
            .where(CollectionItem.collection_id == collection.id, MediaItem.deleted_at.is_(None))
            .order_by(CollectionItem.position, CollectionItem.added_at)
        )
    ).all()
    visible = await filter_accessible_items(
        db, [item for _link, item in rows], viewer, public_only=public_only
    )
    collaborators = (
        await db.execute(
            select(User.id, User.username, User.display_name)
            .join(CollectionCollaborator, CollectionCollaborator.user_id == User.id)
            .where(CollectionCollaborator.collection_id == collection.id)
            .order_by(CollectionCollaborator.added_at)
        )
    ).all()
    owner = await db.get(User, collection.user_id)
    return _assemble_payload(
        collection,
        list(visible),
        [{"id": row[0], "username": row[1], "displayName": row[2]} for row in collaborators],
        owner,
        contains_item=contains_item,
        include_secret=include_secret,
    )


async def _list_collection_payloads(
    db: AsyncSession,
    collections: list[Collection],
    *,
    user: User,
    contains_item: str | None = None,
) -> list[dict[str, Any]]:
    """Assemble many collection payloads with a constant number of queries."""

    if not collections:
        return []
    collection_ids = [collection.id for collection in collections]
    links: list[tuple[str, MediaItem]] = []
    for start in range(0, len(collection_ids), 400):
        chunk = collection_ids[start : start + 400]
        rows = (
            await db.execute(
                select(CollectionItem.collection_id, MediaItem)
                .join(MediaItem, MediaItem.id == CollectionItem.item_id)
                .where(CollectionItem.collection_id.in_(chunk), MediaItem.deleted_at.is_(None))
                .order_by(CollectionItem.position, CollectionItem.added_at)
            )
        ).all()
        links.extend((str(row[0]), row[1]) for row in rows)
    items_by_id = {item.id: item for _collection_id, item in links}
    accessible_ids = {item.id for item in await filter_accessible_items(db, list(items_by_id.values()), user)}
    items_by_collection: dict[str, list[MediaItem]] = {}
    for collection_id, item in links:
        if item.id in accessible_ids:
            items_by_collection.setdefault(collection_id, []).append(item)
    collaborators_by_collection: dict[str, list[dict[str, Any]]] = {}
    for start in range(0, len(collection_ids), 400):
        chunk = collection_ids[start : start + 400]
        rows = (
            await db.execute(
                select(CollectionCollaborator.collection_id, User.id, User.username, User.display_name)
                .join(User, User.id == CollectionCollaborator.user_id)
                .where(CollectionCollaborator.collection_id.in_(chunk))
                .order_by(CollectionCollaborator.added_at)
            )
        ).all()
        for row in rows:
            collaborators_by_collection.setdefault(str(row[0]), []).append(
                {"id": row[1], "username": row[2], "displayName": row[3]}
            )
    owner_ids = sorted({collection.user_id for collection in collections})
    owners: dict[str, User] = {}
    for start in range(0, len(owner_ids), 400):
        chunk = owner_ids[start : start + 400]
        for owner in (await db.execute(select(User).where(User.id.in_(chunk)))).scalars().all():
            owners[owner.id] = owner
    payloads: list[dict[str, Any]] = []
    for collection in collections:
        payload = _assemble_payload(
            collection,
            items_by_collection.get(collection.id, []),
            collaborators_by_collection.get(collection.id, []),
            owners.get(collection.user_id),
            contains_item=contains_item,
            include_secret=collection.user_id == user.id,
        )
        payload["role"] = "owner" if collection.user_id == user.id else "editor"
        payloads.append(payload)
    return payloads


@router.get("")
async def list_collections(
    user: CurrentUser,
    db: DbDep,
    itemId: str | None = Query(default=None, description="同时标注每个片单是否包含该条目"),
) -> dict[str, Any]:
    owned = (await db.execute(select(Collection).where(Collection.user_id == user.id))).scalars().all()
    shared_ids = (
        (
            await db.execute(
                select(CollectionCollaborator.collection_id).where(CollectionCollaborator.user_id == user.id)
            )
        )
        .scalars()
        .all()
    )
    shared = (
        (await db.execute(select(Collection).where(Collection.id.in_(shared_ids)))).scalars().all()
        if shared_ids
        else []
    )
    by_id = {collection.id: collection for collection in [*owned, *shared]}
    collections = sorted(by_id.values(), key=lambda c: c.created_at or utcnow(), reverse=True)
    items = await _list_collection_payloads(db, collections, user=user, contains_item=itemId)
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
    payload = await _payload(db, collection, viewer=user, include_secret=True)
    payload["role"] = "owner"
    return {"collection": payload}


@router.post("/import")
async def import_collection(body: CollectionImport, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    name = body.name.strip()
    if not name:
        raise api_error(422, "invalid_name", "片单名称不能为空")
    collection = Collection(
        user_id=user.id,
        name=name[:120],
        description=(body.description or "").strip()[:2000],
        created_at=utcnow(),
    )
    db.add(collection)
    await db.flush()
    matched = 0
    seen_items: set[str] = set()
    access_conditions = await accessible_item_conditions(db, user)

    explicit_ids = list(dict.fromkeys(entry.itemId for entry in body.items if entry.itemId))
    items_by_id: dict[str, MediaItem] = {}
    for start in range(0, len(explicit_ids), 400):
        chunk = explicit_ids[start : start + 400]
        rows = (
            (await db.execute(select(MediaItem).where(MediaItem.id.in_(chunk), *access_conditions)))
            .scalars()
            .all()
        )
        for item in rows:
            items_by_id[item.id] = item

    # Batch the title fallback too: a 10k-item import must not issue 10k SELECTs.
    needed_titles: list[str] = []
    seen_titles: set[str] = set()
    for entry in body.items:
        if entry.itemId and entry.itemId in items_by_id:
            continue
        title_key = entry.title.strip().lower()
        if title_key not in seen_titles:
            seen_titles.add(title_key)
            needed_titles.append(title_key)
    title_candidates: dict[str, list[MediaItem]] = {}
    for start in range(0, len(needed_titles), 400):
        chunk = needed_titles[start : start + 400]
        rows = (
            await db.execute(
                select(MediaItem, func.lower(MediaItem.title))
                .where(func.lower(MediaItem.title).in_(chunk), *access_conditions)
                .order_by(MediaItem.created_at)
            )
        ).all()
        for item, lowered in rows:
            title_candidates.setdefault(str(lowered or ""), []).append(item)

    for position, entry in enumerate(body.items):
        item: MediaItem | None = None
        if entry.itemId:
            item = items_by_id.get(entry.itemId)
        if item is None:
            for candidate in title_candidates.get(entry.title.strip().lower(), []):
                if entry.kind and candidate.kind != entry.kind:
                    continue
                if entry.year and candidate.year != entry.year:
                    continue
                item = candidate
                break
        if item is None or item.id in seen_items:
            continue
        seen_items.add(item.id)
        db.add(
            CollectionItem(collection_id=collection.id, item_id=item.id, position=position, added_at=utcnow())
        )
        matched += 1
    await db.commit()
    await db.refresh(collection)
    payload = await _payload(db, collection, viewer=user, include_secret=True)
    payload["role"] = "owner"
    return {"collection": payload, "matched": matched, "itemsTotal": len(body.items)}


@router.get("/{collection_id}")
async def get_collection(collection_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    collection, role = await _get_accessible(db, collection_id, user)
    payload = await _payload(db, collection, viewer=user, include_secret=role == "owner")
    payload["role"] = role
    return {"collection": payload}


@router.patch("/{collection_id}")
async def update_collection(
    collection_id: str, body: CollectionUpdate, user: CurrentUser, db: DbDep
) -> dict[str, Any]:
    collection, role = await _get_accessible(db, collection_id, user)
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise api_error(422, "invalid_name", "片单名称不能为空")
        collection.name = name[:120]
    if body.description is not None:
        collection.description = body.description.strip()[:2000]
    if body.isPublic is not None:
        if role != "owner":
            raise api_error(403, "forbidden", "只有片单创建者可以修改分享状态")
        collection.is_public = bool(body.isPublic)
        if not collection.is_public:
            # Turning a collection private must revoke any previously issued share link.
            collection.share_token = None
    await db.commit()
    await db.refresh(collection)
    payload = await _payload(db, collection, viewer=user, include_secret=role == "owner")
    payload["role"] = role
    return {"collection": payload}


@router.delete("/{collection_id}")
async def delete_collection(collection_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    collection, _role_name = await _get_accessible(db, collection_id, user, owner_only=True)
    await db.execute(delete(CollectionItem).where(CollectionItem.collection_id == collection.id))
    await db.execute(
        delete(CollectionCollaborator).where(CollectionCollaborator.collection_id == collection.id)
    )
    await db.delete(collection)
    await db.commit()
    return {"ok": True}


@router.post("/{collection_id}/items")
async def add_collection_item(
    collection_id: str, body: CollectionItemAdd, user: CurrentUser, db: DbDep
) -> dict[str, Any]:
    collection, role = await _get_accessible(db, collection_id, user)
    item = (
        (
            await db.execute(
                select(MediaItem).where(
                    MediaItem.id == body.itemId, *(await accessible_item_conditions(db, user))
                )
            )
        )
        .scalars()
        .first()
    )
    if item is None:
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
        # Atomic DO NOTHING avoids primary-key errors when two tabs add the same item concurrently.
        await upsert_row(
            db,
            CollectionItem,
            {
                "collection_id": collection.id,
                "item_id": item.id,
                "position": int(max_position) + 1,
                "added_at": utcnow(),
            },
            index_elements=[CollectionItem.collection_id, CollectionItem.item_id],
            update_columns=[],
        )
        await db.commit()
    payload = await _payload(db, collection, viewer=user, include_secret=role == "owner")
    payload["role"] = role
    return {"collection": payload}


@router.delete("/{collection_id}/items/{item_id}")
async def remove_collection_item(
    collection_id: str, item_id: str, user: CurrentUser, db: DbDep
) -> dict[str, Any]:
    collection, role = await _get_accessible(db, collection_id, user)
    await db.execute(
        delete(CollectionItem).where(
            CollectionItem.collection_id == collection.id, CollectionItem.item_id == item_id
        )
    )
    await db.commit()
    payload = await _payload(db, collection, viewer=user, include_secret=role == "owner")
    payload["role"] = role
    return {"collection": payload}


@router.post("/{collection_id}/share")
async def enable_share(collection_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    collection, _role_name = await _get_accessible(db, collection_id, user, owner_only=True)
    # Always mint a fresh token so re-issuing a share link invalidates the previous URL.
    collection.share_token = secrets.token_urlsafe(12)
    collection.is_public = True
    await db.commit()
    await db.refresh(collection)
    return {
        "ok": True,
        "shareToken": collection.share_token,
        "sharePath": f"/shared/collections/{collection.share_token}",
        "collection": await _payload(db, collection, viewer=user, include_secret=True),
    }


@router.delete("/{collection_id}/share")
async def disable_share(collection_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    collection, _role_name = await _get_accessible(db, collection_id, user, owner_only=True)
    collection.share_token = None
    collection.is_public = False
    await db.commit()
    await db.refresh(collection)
    return {"ok": True, "collection": await _payload(db, collection, viewer=user, include_secret=True)}


@router.get("/{collection_id}/export")
async def export_collection(collection_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    collection, _role = await _get_accessible(db, collection_id, user)
    payload = await _payload(db, collection, viewer=user)
    return {
        "format": "solune.collection",
        "version": 1,
        "name": payload["name"],
        "description": payload["description"],
        "exportedAt": utcnow().isoformat(),
        "items": [
            {
                "itemId": item["id"],
                "title": item["title"],
                "kind": item["kind"],
                "year": item.get("year"),
            }
            for item in payload["items"]
        ],
    }


@router.get("/{collection_id}/collaborators")
async def list_collaborators(collection_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    collection, _role = await _get_accessible(db, collection_id, user)
    payload = await _payload(db, collection, viewer=user)
    return {"items": payload["collaborators"], "total": len(payload["collaborators"])}


@router.post("/{collection_id}/collaborators")
async def add_collaborator(
    collection_id: str, body: CollaboratorAdd, user: CurrentUser, db: DbDep
) -> dict[str, Any]:
    collection, _role_name = await _get_accessible(db, collection_id, user, owner_only=True)
    target = (
        (await db.execute(select(User).where(func.lower(User.username) == body.username.strip().lower())))
        .scalars()
        .first()
    )
    if target is None:
        raise api_error(404, "user_not_found", "用户不存在")
    if target.id == collection.user_id:
        raise api_error(422, "invalid_collaborator", "创建者已在片单中")
    if target.disabled:
        raise api_error(422, "invalid_collaborator", "已禁用的用户不能作为协作者")
    await upsert_row(
        db,
        CollectionCollaborator,
        {"collection_id": collection.id, "user_id": target.id, "added_at": utcnow()},
        index_elements=[CollectionCollaborator.collection_id, CollectionCollaborator.user_id],
        update_columns=[],
    )
    await db.commit()
    payload = await _payload(db, collection, viewer=user)
    return {"collection": payload, "collaborators": payload["collaborators"]}


@router.delete("/{collection_id}/collaborators/{user_id}")
async def remove_collaborator(
    collection_id: str, user_id: str, user: CurrentUser, db: DbDep
) -> dict[str, Any]:
    collection, _role_name = await _get_accessible(db, collection_id, user, owner_only=True)
    await db.execute(
        delete(CollectionCollaborator).where(
            CollectionCollaborator.collection_id == collection.id,
            CollectionCollaborator.user_id == user_id,
        )
    )
    await db.commit()
    payload = await _payload(db, collection, viewer=user)
    return {"collection": payload, "collaborators": payload["collaborators"]}


@shared_router.get("/collections/{token}")
async def view_shared_collection(token: str, db: DbDep) -> dict[str, Any]:
    collection = (
        (await db.execute(select(Collection).where(Collection.share_token == token))).scalars().first()
    )
    if collection is None or not collection.share_token or not collection.is_public:
        raise api_error(404, "collection_not_found", "分享的片单不存在或已关闭分享")
    payload = await _payload(db, collection, public_only=True)
    payload.pop("shareToken", None)
    payload.pop("collaborators", None)
    return {"collection": payload}
