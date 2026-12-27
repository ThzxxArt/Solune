"""一起看 (Watch Party) REST + WebSocket endpoints."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from ..access import item_accessible
from ..models import MediaItem, User
from ..party import PartyCapacityError
from .deps import CtxDep, CurrentUser, DbDep, api_error

router = APIRouter(tags=["party"])


class PartyCreate(BaseModel):
    itemId: str


@router.post("/party")
async def create_party(body: PartyCreate, ctx: CtxDep, db: DbDep, user: CurrentUser) -> dict[str, Any]:
    item = await db.get(MediaItem, body.itemId)
    if item is None or item.deleted_at is not None or not await item_accessible(db, item, user):
        raise api_error(404, "not_found", "条目不存在")
    name = user.display_name or user.username
    try:
        room = ctx.party.create(user_id=user.id, name=name, item_id=item.id)
    except PartyCapacityError as exc:
        raise api_error(429, "party_capacity", str(exc)) from None
    return {"room": ctx.party.snapshot(room)}


@router.get("/party/{room_id}")
async def get_party(room_id: str, ctx: CtxDep, db: DbDep, user: CurrentUser) -> dict[str, Any]:
    room = ctx.party.get(room_id)
    if room is None:
        raise api_error(404, "room_not_found", "放映厅不存在或已结束")
    item = await db.get(MediaItem, room.item_id)
    if item is None or not await item_accessible(db, item, user):
        raise api_error(404, "room_not_found", "放映厅不存在或已结束")
    return {"room": ctx.party.snapshot(room)}


@router.websocket("/party/{room_id}/ws")
async def party_socket(websocket: WebSocket, room_id: str) -> None:
    ctx = websocket.app.state.ctx
    ticket = websocket.query_params.get("ticket")
    user_id = ctx.ws.consume_ticket(ticket) if ticket else None
    if not user_id:
        await websocket.close(code=4401)
        return
    room = ctx.party.get(room_id)
    if room is None:
        await websocket.close(code=4404)
        return
    async with ctx.sessionmaker() as session:
        user = await session.get(User, user_id)
        item = await session.get(MediaItem, room.item_id)
        allowed = (
            user is not None
            and not user.disabled
            and item is not None
            and await item_accessible(session, item, user)
        )
    if user is None or user.disabled:
        await websocket.close(code=4401)
        return
    if not allowed:
        await websocket.close(code=4403)
        return
    display_name = user.display_name or user.username

    await websocket.accept()
    room = ctx.party.attach(room.id, user_id=user_id, name=display_name, websocket=websocket)
    if room is None:
        await websocket.close(code=4404)
        return
    party = ctx.party
    await party.send_to(websocket, {"type": "state", **party.snapshot(room)})
    await party.broadcast_members(room)

    try:
        while True:
            raw = await websocket.receive_text()
            if len(raw) > 32768:
                await party.send_to(
                    websocket, {"type": "error", "code": "message_too_large", "message": "消息过长"}
                )
                continue
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            msg_type = message.get("type")
            if msg_type == "ping":
                await party.send_to(websocket, {"type": "pong"})
            elif msg_type == "control":
                action = str(message.get("action") or "")
                raw_position = message.get("positionMs")
                try:
                    position = int(raw_position) if raw_position is not None else None
                except (TypeError, ValueError):
                    position = None
                if action not in {"play", "pause", "seek"}:
                    await party.send_to(
                        websocket, {"type": "error", "code": "invalid_action", "message": "不支持的控制指令"}
                    )
                    continue
                updated = party.apply_control(room.id, user_id, action, position)
                if updated is None:
                    await party.send_to(
                        websocket,
                        {"type": "error", "code": "not_host", "message": "只有房主可以控制播放进度"},
                    )
                else:
                    await party.broadcast(updated, party.sync_payload(updated, by=display_name))
            elif msg_type == "chat":
                chat = party.add_chat(room.id, user_id, str(message.get("text") or ""))
                if chat is not None:
                    await party.broadcast(room, chat)
            elif msg_type == "sync_request":
                await party.send_to(websocket, party.sync_payload(room))
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        current = party.get(room.id)
        member = current.members.get(user_id) if current is not None else None
        if current is not None and member is not None:
            remaining = party.detach(room.id, user_id, websocket=websocket)
            if remaining is not None and party.member_socket_count(remaining.id, user_id) == 0:
                await party.broadcast_members(remaining)
                await party.broadcast(remaining, party.sync_payload(remaining))
