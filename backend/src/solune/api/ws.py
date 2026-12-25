"""Realtime channel: one-time tickets and WebSocket event stream."""

from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..models import User
from .deps import CtxDep, CurrentUser

router = APIRouter(tags=["realtime"])


@router.post("/ws/ticket")
async def create_ws_ticket(ctx: CtxDep, user: CurrentUser) -> dict[str, object]:
    return {"ticket": ctx.ws.issue_ticket(user.id, is_admin=user.role == "admin"), "expiresIn": 60}


@router.websocket("/ws")
async def ws_events(websocket: WebSocket) -> None:
    ctx = websocket.app.state.ctx
    ticket = websocket.query_params.get("ticket")
    info = ctx.ws.consume_ticket_info(ticket) if ticket else None
    if not info:
        await websocket.close(code=4401)
        return
    user_id, _ticket_is_admin = info
    async with ctx.sessionmaker() as session:
        user = await session.get(User, user_id)
    if user is None or user.disabled:
        await websocket.close(code=4401)
        return
    # Re-read the current role so a demoted/disabled admin cannot keep the ticket's flag.
    await ctx.ws.connect(websocket, user_id, is_admin=user.role == "admin")
    try:
        while True:
            message = await websocket.receive_text()
            if message.strip().lower() == "ping":
                await websocket.send_text('{"type":"pong"}')
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        ctx.ws.disconnect(websocket)
