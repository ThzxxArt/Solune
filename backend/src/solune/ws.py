"""WebSocket hub: one-time tickets and fan-out of kernel events to connected clients."""

from __future__ import annotations

import asyncio
import contextlib
import json
import secrets
import time
from typing import Any

import structlog
from fastapi import WebSocket

logger = structlog.get_logger("solune.ws")

FORWARD_EVENTS = {
    "job.updated",
    "library.scanned",
    "item.imported",
    "item.metadata.updated",
    "playback.started",
    "playback.stopped",
    "playback.sync",
    "plugin.updated",
}


class WsHub:
    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._owners: dict[WebSocket, str] = {}
        self._tickets: dict[str, tuple[str, float]] = {}

    # -- tickets ------------------------------------------------------------------

    def _purge(self) -> None:
        now = time.monotonic()
        for key in [k for k, (_, exp) in self._tickets.items() if exp < now]:
            self._tickets.pop(key, None)

    def issue_ticket(self, user_id: str) -> str:
        self._purge()
        ticket = secrets.token_urlsafe(24)
        self._tickets[ticket] = (user_id, time.monotonic() + 60.0)
        return ticket

    def consume_ticket(self, ticket: str) -> str | None:
        self._purge()
        item = self._tickets.pop(ticket, None)
        if item is None:
            return None
        user_id, expires = item
        if expires < time.monotonic():
            return None
        return user_id

    # -- connections ----------------------------------------------------------------

    async def connect(self, ws: WebSocket, user_id: str | None = None) -> None:
        await ws.accept()
        self._connections.add(ws)
        if user_id:
            self._owners[ws] = user_id

    def disconnect(self, ws: WebSocket) -> None:
        self._connections.discard(ws)
        self._owners.pop(ws, None)

    def bind_events(self, events: Any) -> None:
        events.subscribe_all(self._on_event)

    async def _on_event(self, event_type: str, payload: dict[str, Any]) -> None:
        if event_type not in FORWARD_EVENTS or not self._connections:
            return
        message = json.dumps(
            {"type": "event", "event": event_type, "payload": payload},
            ensure_ascii=False,
            default=str,
        )
        dead: list[WebSocket] = []
        for ws in list(self._connections):
            owner = self._owners.get(ws)
            target_user = payload.get("userId")
            if owner is not None and target_user is not None and str(target_user) != owner:
                continue
            try:
                await asyncio.wait_for(ws.send_text(message), timeout=2.0)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._connections.discard(ws)
            self._owners.pop(ws, None)
            with contextlib.suppress(Exception):
                await ws.close()
