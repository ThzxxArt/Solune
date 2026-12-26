"""Casting endpoints: discover DLNA renderers and send playback URLs to them."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..access import item_accessible
from ..models import MediaItem
from .deps import CtxDep, CurrentUser, DbDep, api_error

router = APIRouter(prefix="/cast", tags=["cast"])


def _safe_cast_url(raw: str) -> str | None:
    value = str(raw or "").strip()
    if not value or len(value) > 2048:
        return None
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 or ch == "\\" for ch in value):
        return None
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    if port is not None and not 1 <= port <= 65535:
        return None
    return value


class CastPlayRequest(BaseModel):
    itemId: str = Field(min_length=1, max_length=36)
    deviceId: str = Field(min_length=1, max_length=128)
    url: str = Field(min_length=4, max_length=2048)
    title: str | None = Field(default=None, max_length=256)
    mime: str = Field(
        default="video/mp4", max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9.+-]*/[A-Za-z0-9.+-]+$"
    )


class CastControlRequest(BaseModel):
    deviceId: str = Field(min_length=1, max_length=128)
    action: str = Field(pattern="^(play|pause|stop)$")


@router.get("/devices")
async def cast_devices(user: CurrentUser, ctx: CtxDep, refresh: bool = False) -> dict[str, Any]:
    devices = await ctx.cast.discover(force=refresh)
    return {"items": [device.to_dict() for device in devices], "total": len(devices)}


@router.post("/play")
async def cast_play(body: CastPlayRequest, user: CurrentUser, ctx: CtxDep, db: DbDep) -> dict[str, Any]:
    item = await db.get(MediaItem, body.itemId)
    if item is None or item.deleted_at is not None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "条目不存在")
    cast_url = _safe_cast_url(body.url)
    if cast_url is None:
        raise api_error(422, "invalid_url", "投屏地址必须是完整的 http(s) URL")
    try:
        result = await ctx.cast.play(
            body.deviceId, url=cast_url, title=body.title or item.title, mime=body.mime
        )
    except LookupError as exc:
        raise api_error(404, "cast_device_not_found", str(exc)) from None
    if not result.get("ok"):
        raise api_error(502, "cast_failed", "投屏设备未接受播放指令")
    return result


@router.post("/control")
async def cast_control(body: CastControlRequest, user: CurrentUser, ctx: CtxDep) -> dict[str, Any]:
    try:
        result = await ctx.cast.control(body.deviceId, body.action)
    except LookupError as exc:
        raise api_error(404, "cast_device_not_found", str(exc)) from None
    except ValueError as exc:
        raise api_error(422, "invalid_action", str(exc)) from None
    if not result.get("ok"):
        raise api_error(502, "cast_failed", "投屏设备未响应控制指令")
    return result
