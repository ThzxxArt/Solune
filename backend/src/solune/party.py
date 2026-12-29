"""一起看 (Watch Party): in-memory sync rooms with host-controlled playback and chat."""

from __future__ import annotations

import asyncio
import contextlib
import json
import secrets
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import structlog

logger = structlog.get_logger("solune.party")

MAX_CHAT_HISTORY = 60
MAX_CHAT_LENGTH = 400
MAX_ROOMS = 1000
MAX_ROOMS_PER_USER = 20
ROOM_IDLE_SECONDS = 1800


class PartyCapacityError(RuntimeError):
    """Raised when too many watch-party rooms are kept in memory."""


@dataclass
class PartyMember:
    user_id: str
    name: str
    is_host: bool = False
    joined_at: float = field(default_factory=time.time)
    websocket: Any = None
    # A user may have multiple tabs/devices connected to the same room.
    sockets: set[Any] = field(default_factory=set, repr=False)

    def public(self) -> dict[str, Any]:
        return {"userId": self.user_id, "name": self.name, "isHost": self.is_host}


@dataclass
class PartyRoom:
    id: str
    item_id: str
    host_id: str
    position_ms: int = 0
    paused: bool = True
    updated_at: float = field(default_factory=time.time)
    created_at: float = field(default_factory=time.time)
    members: dict[str, PartyMember] = field(default_factory=dict)
    chats: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=MAX_CHAT_HISTORY))


class PartyManager:
    """Owns all watch-party rooms (single-process, in-memory)."""

    def __init__(self) -> None:
        self._rooms: dict[str, PartyRoom] = {}

    # -- room lifecycle ---------------------------------------------------------

    def _new_room_id(self) -> str:
        for _ in range(20):
            room_id = secrets.token_hex(3).upper()
            if room_id not in self._rooms:
                return room_id
        return secrets.token_hex(4).upper()

    def create(self, *, user_id: str, name: str, item_id: str) -> PartyRoom:
        self.cleanup()
        if len(self._rooms) >= MAX_ROOMS:
            raise PartyCapacityError("放映厅数量已达上限，请稍后再试")
        owned = sum(1 for room in self._rooms.values() if room.host_id == user_id)
        if owned >= MAX_ROOMS_PER_USER:
            raise PartyCapacityError("你创建的放映厅数量已达上限，请先关闭部分放映厅")
        room_id = self._new_room_id()
        room = PartyRoom(id=room_id, item_id=item_id, host_id=user_id)
        room.members[user_id] = PartyMember(user_id=user_id, name=name, is_host=True)
        self._rooms[room_id] = room
        return room

    def get(self, room_id: str) -> PartyRoom | None:
        return self._rooms.get(room_id.upper())

    def close(self, room_id: str) -> bool:
        return self._rooms.pop(room_id.upper(), None) is not None

    @staticmethod
    def _member_sockets(member: PartyMember) -> set[Any]:
        sockets = set(member.sockets)
        if member.websocket is not None:
            sockets.add(member.websocket)
        return sockets

    def member_socket_count(self, room_id: str, user_id: str) -> int:
        room = self.get(room_id)
        if room is None:
            return 0
        member = room.members.get(user_id)
        return len(self._member_sockets(member)) if member is not None else 0

    def cleanup(self, max_idle: float = ROOM_IDLE_SECONDS) -> int:
        """Drop empty rooms that have been idle for a while."""

        now = time.time()
        removed = 0
        for room_id in list(self._rooms):
            room = self._rooms[room_id]
            connected = any(self._member_sockets(member) for member in room.members.values())
            if not connected and now - room.updated_at > max_idle and now - room.created_at > max_idle:
                self._rooms.pop(room_id, None)
                removed += 1
        return removed

    # -- membership ----------------------------------------------------------------

    def join(self, room_id: str, *, user_id: str, name: str) -> PartyRoom | None:
        room = self.get(room_id)
        if room is None:
            return None
        existing = room.members.get(user_id)
        if existing is None:
            room.members[user_id] = PartyMember(user_id=user_id, name=name)
        else:
            existing.name = name
        room.updated_at = time.time()
        return room

    def attach(self, room_id: str, *, user_id: str, name: str, websocket: Any) -> PartyRoom | None:
        room = self.join(room_id, user_id=user_id, name=name)
        if room is None:
            return None
        member = room.members[user_id]
        if websocket is not None:
            member.sockets.add(websocket)
            member.websocket = websocket
        return room

    def detach(self, room_id: str, user_id: str, *, websocket: Any = None) -> PartyRoom | None:
        """Mark one socket (or the whole member when omitted) as gone; promote a new host if needed."""

        room = self.get(room_id)
        if room is None:
            return None
        member = room.members.get(user_id)
        if member is None:
            return room
        if websocket is not None:
            tracked = websocket in member.sockets
            if not tracked and member.websocket is not websocket:
                # Ignore stale/unknown detach calls so they can never remove a live member.
                return room
            member.sockets.discard(websocket)
            if member.websocket is websocket:
                member.websocket = next(iter(member.sockets), None)
            if member.sockets or member.websocket is not None:
                room.updated_at = time.time()
                return room
        else:
            # Legacy call: remove the whole membership regardless of live sockets.
            member.sockets.clear()
            member.websocket = None
        if member.is_host:
            others = [m for m in room.members.values() if m.user_id != user_id]
            if others:
                # Promote the earliest joined connected member (or the earliest member overall).
                connected = sorted(
                    [m for m in others if self._member_sockets(m)],
                    key=lambda m: m.joined_at,
                )
                pool = connected or sorted(others, key=lambda m: m.joined_at)
                new_host = pool[0]
                room.members.pop(user_id, None)
                new_host.is_host = True
                room.host_id = new_host.user_id
            else:
                room.members.pop(user_id, None)
                self._rooms.pop(room.id, None)
                return None
        else:
            room.members.pop(user_id, None)
        room.updated_at = time.time()
        return room

    def members_public(self, room: PartyRoom) -> list[dict[str, Any]]:
        ordered = sorted(room.members.values(), key=lambda m: (not m.is_host, m.joined_at))
        return [member.public() for member in ordered]

    # -- playback state ------------------------------------------------------------

    @staticmethod
    def current_position(room: PartyRoom, now: float | None = None) -> int:
        if room.paused:
            return room.position_ms
        now = time.time() if now is None else now
        return room.position_ms + int(max(0.0, now - room.updated_at) * 1000)

    def apply_control(
        self, room_id: str, user_id: str, action: str, position_ms: int | None = None
    ) -> PartyRoom | None:
        """Apply a host playback command. Returns the updated room, or ``None`` if rejected."""

        room = self.get(room_id)
        if room is None or room.host_id != user_id:
            return None
        if action not in {"play", "pause", "seek"}:
            return None
        now = time.time()
        position = (
            self.current_position(room, now)
            if position_ms is None
            else max(0, min(604_800_000, int(position_ms)))
        )
        room.position_ms = position
        if action == "play":
            room.paused = False
        elif action == "pause":
            room.paused = True
        room.updated_at = now
        return room

    def sync_payload(self, room: PartyRoom, *, by: str | None = None) -> dict[str, Any]:
        now = time.time()
        payload: dict[str, Any] = {
            "type": "sync",
            "roomId": room.id,
            "itemId": room.item_id,
            "positionMs": self.current_position(room, now),
            "paused": room.paused,
            "at": int(now * 1000),
            "hostId": room.host_id,
        }
        if by:
            payload["by"] = by
        return payload

    def snapshot(self, room: PartyRoom) -> dict[str, Any]:
        now = time.time()
        return {
            "roomId": room.id,
            "itemId": room.item_id,
            "hostId": room.host_id,
            "positionMs": self.current_position(room, now),
            "paused": room.paused,
            "at": int(now * 1000),
            "members": self.members_public(room),
            "chats": list(room.chats),
        }

    # -- chat ---------------------------------------------------------------------

    def add_chat(self, room_id: str, user_id: str, text: str) -> dict[str, Any] | None:
        room = self.get(room_id)
        if room is None:
            return None
        member = room.members.get(user_id)
        if member is None:
            return None
        cleaned = " ".join(text.split())[:MAX_CHAT_LENGTH]
        if not cleaned:
            return None
        message = {
            "type": "chat",
            "userId": user_id,
            "name": member.name,
            "text": cleaned,
            "at": int(time.time() * 1000),
        }
        room.chats.append(message)
        room.updated_at = time.time()
        return message

    # -- broadcasting ---------------------------------------------------------------

    async def send_to(self, websocket: Any, message: dict[str, Any]) -> bool:
        try:
            await asyncio.wait_for(
                websocket.send_text(json.dumps(message, ensure_ascii=False)),
                timeout=2.0,
            )
            return True
        except Exception:
            return False

    async def _send_and_detach(
        self,
        room: PartyRoom,
        message: dict[str, Any],
        *,
        exclude: str | None = None,
    ) -> bool:
        """Send one message; detach failed sockets and report whether membership/host changed."""

        targets = [
            (member, websocket)
            for member in list(room.members.values())
            if member.user_id != exclude
            for websocket in self._member_sockets(member)
        ]
        if not targets:
            return False
        results = await asyncio.gather(
            *(self.send_to(websocket, message) for _member, websocket in targets),
            return_exceptions=True,
        )
        dead = [
            (member.user_id, websocket)
            for (member, websocket), ok in zip(targets, results, strict=False)
            if ok is not True
        ]
        if not dead:
            return False
        before_members = {member.user_id for member in room.members.values()}
        before_host = room.host_id
        for user_id, websocket in dead:
            with contextlib.suppress(Exception):
                self.detach(room.id, user_id, websocket=websocket)
        remaining_members = {member.user_id for member in room.members.values()}
        return remaining_members != before_members or room.host_id != before_host

    async def _notify_membership_change(self, room: PartyRoom) -> None:
        """Converge remaining clients on members + sync even if dead sockets cascade."""

        for _ in range(4):
            if room.id not in self._rooms:
                return
            changed = await self._send_and_detach(
                room,
                {"type": "members", "members": self.members_public(room), "hostId": room.host_id},
            )
            if room.id not in self._rooms:
                return
            if changed:
                # A members notification itself hit another dead socket; resend the new roster
                # before broadcasting playback state.
                continue
            changed = await self._send_and_detach(room, self.sync_payload(room))
            if room.id not in self._rooms:
                return
            if not changed:
                return

    async def broadcast(
        self,
        room: PartyRoom,
        message: dict[str, Any],
        *,
        exclude: str | None = None,
        _notify_membership: bool = True,
    ) -> None:
        changed = await self._send_and_detach(room, message, exclude=exclude)
        if not changed or not _notify_membership or room.id not in self._rooms:
            return
        # A dead socket may have removed a member or promoted a new host; remaining clients
        # need the authoritative member list and sync state instead of stale host metadata.
        await self._notify_membership_change(room)

    async def broadcast_members(self, room: PartyRoom) -> None:
        await self.broadcast(
            room, {"type": "members", "members": self.members_public(room), "hostId": room.host_id}
        )

    async def disconnect_user(self, user_id: str) -> int:
        """Close every live watch-party socket owned by ``user_id`` (disable / delete / password change)."""

        target = str(user_id)
        closed = 0
        to_close: list[Any] = []
        remaining_rooms: list[PartyRoom] = []
        for room in list(self._rooms.values()):
            member = room.members.get(target)
            if member is None:
                continue
            sockets = list(self._member_sockets(member))
            closed += len(sockets)
            to_close.extend(sockets)
            member.sockets.clear()
            member.websocket = None
            remaining = self.detach(room.id, target)
            if remaining is not None:
                remaining_rooms.append(remaining)
        # Close sockets even when the user was alone and detach() removed the room.
        for websocket in to_close:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(websocket.close(code=4401), timeout=1.0)
        for room in remaining_rooms:
            await self.broadcast_members(room)
            await self.broadcast(room, self.sync_payload(room))
        return closed
