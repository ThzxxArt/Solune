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
    ADMIN_EVENTS = {"job.updated", "library.scanned", "item.imported", "item.metadata.updated"}
    MAX_TICKETS = 1024

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._owners: dict[WebSocket, str] = {}
        self._admins: set[WebSocket] = set()
        self._tickets: dict[str, tuple[str, bool, float]] = {}

    # -- tickets ------------------------------------------------------------------

    def _purge(self) -> None:
        now = time.monotonic()
        for key in [k for k, (_, _, exp) in self._tickets.items() if exp < now]:
            self._tickets.pop(key, None)

    def issue_ticket(self, user_id: str, *, is_admin: bool = False) -> str:
        self._purge()
        while len(self._tickets) >= self.MAX_TICKETS:
            self._tickets.pop(next(iter(self._tickets)))
        ticket = secrets.token_urlsafe(24)
        self._tickets[ticket] = (user_id, bool(is_admin), time.monotonic() + 60.0)
        return ticket

    def consume_ticket_info(self, ticket: str) -> tuple[str, bool] | None:
        self._purge()
        item = self._tickets.pop(ticket, None)
        if item is None:
            return None
        user_id, is_admin, expires = item
        if expires < time.monotonic():
            return None
        return user_id, is_admin

    def consume_ticket(self, ticket: str) -> str | None:
        info = self.consume_ticket_info(ticket)
        return info[0] if info is not None else None

    # -- connections ----------------------------------------------------------------

    async def connect(self, ws: WebSocket, user_id: str | None = None, *, is_admin: bool = False) -> None:
        await ws.accept()
        self._connections.add(ws)
        if user_id:
            self._owners[ws] = user_id
            if is_admin:
                self._admins.add(ws)

    async def disconnect_user(self, user_id: str) -> int:
        """Close all live sockets and pending tickets for a user (disable / role change)."""

        target = str(user_id)
        sockets = [ws for ws in list(self._connections) if self._owners.get(ws) == target]
        for ws in sockets:
            self._connections.discard(ws)
            self._owners.pop(ws, None)
            self._admins.discard(ws)
        for ticket in [key for key, value in self._tickets.items() if value[0] == target]:
            self._tickets.pop(ticket, None)
        for ws in sockets:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(ws.close(code=4401), timeout=1.0)
        return len(sockets)

    def disconnect(self, ws: WebSocket) -> None:
        self._connections.discard(ws)
        self._owners.pop(ws, None)
        self._admins.discard(ws)

    def bind_events(self, events: Any) -> None:
        events.subscribe_all(self._on_event)

    async def _on_event(self, event_type: str, payload: dict[str, Any]) -> None:
        if event_type not in FORWARD_EVENTS or not self._connections:
            return
        admin_only = event_type in self.ADMIN_EVENTS
        target_user = payload.get("userId")
        message = json.dumps(
            {"type": "event", "event": event_type, "payload": payload},
            ensure_ascii=False,
            default=str,
        )
        targets: list[WebSocket] = []
        for ws in list(self._connections):
            owner = self._owners.get(ws)
            if admin_only and ws not in self._admins:
                continue
            if target_user is not None and (owner is None or str(target_user) != owner):
                continue
            targets.append(ws)

        async def _send(ws: WebSocket) -> None:
            await asyncio.wait_for(ws.send_text(message), timeout=2.0)

        results = await asyncio.gather(*(_send(ws) for ws in targets), return_exceptions=True)
        dead = [ws for ws, result in zip(targets, results, strict=False) if isinstance(result, BaseException)]
        for ws in dead:
            self._connections.discard(ws)
            self._owners.pop(ws, None)
            self._admins.discard(ws)
            with contextlib.suppress(Exception):
                await ws.close()
