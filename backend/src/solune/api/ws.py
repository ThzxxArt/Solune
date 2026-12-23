"""Realtime channel: one-time tickets and WebSocket event stream."""

from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from .deps import CtxDep, CurrentUser

router = APIRouter(tags=["realtime"])


@router.post("/ws/ticket")
async def create_ws_ticket(ctx: CtxDep, user: CurrentUser) -> dict[str, object]:
    return {"ticket": ctx.ws.issue_ticket(user.id), "expiresIn": 60}


@router.websocket("/ws")
async def ws_events(websocket: WebSocket) -> None:
    ctx = websocket.app.state.ctx
    ticket = websocket.query_params.get("ticket")
    user_id = ctx.ws.consume_ticket(ticket) if ticket else None
    if not user_id:
        await websocket.close(code=4401)
        return
    await ctx.ws.connect(websocket, user_id)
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
