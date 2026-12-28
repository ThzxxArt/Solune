"""M2 features: collections, skip marks, watch party (manager + WebSocket), hardware, notify plugin."""

from __future__ import annotations

import time

import pytest
from conftest import create_user_and_login

from solune.hardware import HardwareInfo, detect_hardware, parse_h264_encoders, pick_candidate
from solune.party import PartyManager
from solune_plugin_sdk import PluginContext

# --------------------------------------------------------------------------- #
# Collections (片单)
# --------------------------------------------------------------------------- #


def test_collections_crud_and_items(admin_client, movie_library):
    tc = admin_client
    item = movie_library["item"]

    empty = tc.get("/api/v1/me/collections").json()
    assert empty == {"items": [], "total": 0}

    created = tc.post(
        "/api/v1/me/collections", json={"name": "  周末重温  ", "description": " 必看 ", "isPublic": True}
    )
    assert created.status_code == 200
    collection = created.json()["collection"]
    assert collection["name"] == "周末重温"
    assert collection["description"] == "必看"
    assert collection["isPublic"] is True
    assert collection["itemCount"] == 0
    assert collection["cover"] is None
    cid = collection["id"]

    # whitespace-only names are rejected
    assert tc.post("/api/v1/me/collections", json={"name": "   "}).json()["error"]["code"] == "invalid_name"
    assert tc.post("/api/v1/me/collections", json={"name": ""}).status_code == 422

    # add item (idempotent)
    added = tc.post(f"/api/v1/me/collections/{cid}/items", json={"itemId": item["id"]})
    assert added.status_code == 200
    body = added.json()["collection"]
    assert body["itemCount"] == 1
    assert body["items"][0]["id"] == item["id"]
    assert body["cover"] == (item["poster"] or item["backdrop"])
    again = tc.post(f"/api/v1/me/collections/{cid}/items", json={"itemId": item["id"]}).json()["collection"]
    assert again["itemCount"] == 1

    # contains annotation in list + detail
    listing = tc.get("/api/v1/me/collections", params={"itemId": item["id"]}).json()
    assert listing["total"] == 1 and listing["items"][0]["contains"] is True
    other = tc.get("/api/v1/me/collections", params={"itemId": "not-an-item"}).json()
    assert other["items"][0]["contains"] is False
    detail = tc.get(f"/api/v1/me/collections/{cid}").json()["collection"]
    assert detail["itemCount"] == 1

    # patch
    patched = tc.patch(
        f"/api/v1/me/collections/{cid}", json={"name": "重看清单", "description": "新描述", "isPublic": False}
    )
    assert patched.status_code == 200
    assert patched.json()["collection"]["name"] == "重看清单"
    assert patched.json()["collection"]["isPublic"] is False
    assert (
        tc.patch(f"/api/v1/me/collections/{cid}", json={"name": "  "}).json()["error"]["code"]
        == "invalid_name"
    )

    # adding a nonexistent item
    missing = tc.post(f"/api/v1/me/collections/{cid}/items", json={"itemId": "nope"})
    assert missing.status_code == 404

    # remove item
    removed = tc.delete(f"/api/v1/me/collections/{cid}/items/{item['id']}")
    assert removed.status_code == 200
    assert removed.json()["collection"]["itemCount"] == 0

    # another user cannot read or mutate the collection
    guest = create_user_and_login(tc)
    assert tc.get(f"/api/v1/me/collections/{cid}", headers=guest["headers"]).status_code == 404
    assert (
        tc.patch(f"/api/v1/me/collections/{cid}", json={"name": "x"}, headers=guest["headers"]).status_code
        == 404
    )
    assert tc.delete(f"/api/v1/me/collections/{cid}", headers=guest["headers"]).status_code == 404
    assert (
        tc.post(
            f"/api/v1/me/collections/{cid}/items", json={"itemId": item["id"]}, headers=guest["headers"]
        ).status_code
        == 404
    )
    assert tc.get("/api/v1/me/collections", headers=guest["headers"]).json()["total"] == 0

    # delete collection
    assert tc.delete(f"/api/v1/me/collections/{cid}").json() == {"ok": True}
    assert tc.get(f"/api/v1/me/collections/{cid}").status_code == 404


# --------------------------------------------------------------------------- #
# Skip marks (片头 / 片尾)
# --------------------------------------------------------------------------- #


def test_skip_marks_movie_flow(admin_client, movie_library):
    tc = admin_client
    item = movie_library["item"]

    initial = tc.get(f"/api/v1/items/{item['id']}/skip-marks").json()
    assert initial == {
        "targetId": item["id"],
        "intro": None,
        "outro": None,
        "suggested": {"intro": None, "outro": None},
        "auto": {"intro": None, "outro": None},
    }

    saved = tc.put(f"/api/v1/items/{item['id']}/skip-marks/intro", json={"startMs": 1000, "endMs": 5000})
    assert saved.status_code == 200
    assert saved.json()["intro"] == {"startMs": 1000, "endMs": 5000}
    assert saved.json()["outro"] is None

    # upsert updates the same row
    updated = tc.put(
        f"/api/v1/items/{item['id']}/skip-marks/intro", json={"startMs": 1200, "endMs": 6000}
    ).json()
    assert updated["intro"] == {"startMs": 1200, "endMs": 6000}
    outro = tc.put(
        f"/api/v1/items/{item['id']}/skip-marks/outro", json={"startMs": 7000, "endMs": 9000}
    ).json()
    assert outro["outro"] == {"startMs": 7000, "endMs": 9000}

    # validation
    bad_kind = tc.put(f"/api/v1/items/{item['id']}/skip-marks/middle", json={"startMs": 0, "endMs": 10})
    assert bad_kind.status_code == 422 and bad_kind.json()["error"]["code"] == "invalid_kind"
    bad_range = tc.put(f"/api/v1/items/{item['id']}/skip-marks/intro", json={"startMs": 500, "endMs": 400})
    assert bad_range.status_code == 422 and bad_range.json()["error"]["code"] == "invalid_mark"
    assert tc.put("/api/v1/items/nope/skip-marks/intro", json={"startMs": 0, "endMs": 10}).status_code == 404
    assert tc.get("/api/v1/items/nope/skip-marks").status_code == 404
    assert tc.delete("/api/v1/items/nope/skip-marks/intro").status_code == 404
    assert tc.delete(f"/api/v1/items/{item['id']}/skip-marks/bogus").status_code == 422

    # marks are per user; another user sees them as community suggestions instead
    guest = create_user_and_login(tc)
    guest_view = tc.get(f"/api/v1/items/{item['id']}/skip-marks", headers=guest["headers"]).json()
    assert guest_view["intro"] is None and guest_view["outro"] is None
    assert guest_view["suggested"]["intro"] == {
        "startMs": 1200,
        "endMs": 6000,
        "count": 1,
        "source": "community",
    }
    assert (
        guest_view["suggested"]["outro"]["startMs"] == 7000 and guest_view["suggested"]["outro"]["count"] == 1
    )
    # the owner still gets the raw community view for other users in the future
    assert tc.get(f"/api/v1/items/{item['id']}/skip-marks").json()["suggested"] == {
        "intro": None,
        "outro": None,
    }

    # delete one kind, keep the other
    after_delete = tc.delete(f"/api/v1/items/{item['id']}/skip-marks/intro").json()
    assert after_delete["intro"] is None and after_delete["outro"] == {"startMs": 7000, "endMs": 9000}
    # deleting a missing mark is a no-op
    assert tc.delete(f"/api/v1/items/{item['id']}/skip-marks/intro").status_code == 200
    assert tc.delete(f"/api/v1/items/{item['id']}/skip-marks/outro").json()["outro"] is None


def test_skip_marks_episodes_inherit_series(admin_client, series_library):
    tc = admin_client
    series = series_library["series"]
    first_episode, second_episode = series_library["episodes"]

    saved = tc.put(
        f"/api/v1/items/{first_episode['id']}/skip-marks/intro", json={"startMs": 0, "endMs": 1500}
    ).json()
    # stored against the series, not the individual episode
    assert saved["targetId"] == series["id"]
    assert tc.get(f"/api/v1/items/{second_episode['id']}/skip-marks").json()["intro"] == {
        "startMs": 0,
        "endMs": 1500,
    }
    assert tc.get(f"/api/v1/items/{series['id']}/skip-marks").json()["intro"] == {"startMs": 0, "endMs": 1500}


# --------------------------------------------------------------------------- #
# Watch party — manager unit tests
# --------------------------------------------------------------------------- #


def test_party_manager_lifecycle_and_membership(monkeypatch):
    manager = PartyManager()
    room = manager.create(user_id="u1", name="房主", item_id="item-1")
    assert len(room.id) == 6
    assert manager.get(room.id.lower()) is room
    assert manager.get("NOPE") is None

    # join + snapshot
    joined = manager.join(room.id, user_id="u2", name="朋友")
    assert joined is room
    assert {m["userId"] for m in manager.members_public(room)} == {"u1", "u2"}
    # host is listed first
    assert manager.members_public(room)[0]["isHost"] is True
    # rejoining updates the display name
    manager.join(room.id, user_id="u2", name="新名字")
    assert next(m for m in manager.members_public(room) if m["userId"] == "u2")["name"] == "新名字"
    assert manager.join("NOPE", user_id="u3", name="x") is None

    snap = manager.snapshot(room)
    assert snap["roomId"] == room.id and snap["itemId"] == "item-1" and snap["paused"] is True
    assert snap["positionMs"] == 0 and snap["hostId"] == "u1"

    # detach a non-host member → removed; host unchanged
    room_b = manager.detach(room.id, "u2")
    assert room_b is room and [m["userId"] for m in manager.members_public(room)] == ["u1"]
    manager.detach(room.id, "u2")  # unknown member is a no-op

    # host leaving with another member remaining promotes the earliest member
    manager.join(room.id, user_id="u2", name="朋友")
    manager.join(room.id, user_id="u3", name="路人")
    room_c = manager.detach(room.id, "u1")
    assert room_c is room
    assert room.host_id == "u2"
    assert {m["userId"]: m["isHost"] for m in manager.members_public(room)} == {"u2": True, "u3": False}

    # host leaving with nobody else closes the room
    manager.detach(room.id, "u3")
    assert manager.detach(room.id, "u2") is None
    assert manager.get(room.id) is None
    assert manager.close(room.id) is False


def test_party_manager_control_and_time_progression(monkeypatch):
    manager = PartyManager()
    room = manager.create(user_id="host", name="房主", item_id="item-1")

    # only the host may control
    assert manager.apply_control(room.id, "guest", "play", 1000) is None
    assert manager.apply_control("NOPE", "host", "play", 0) is None
    assert manager.apply_control(room.id, "host", "dance", 0) is None

    fake_now = [1000.0]
    monkeypatch.setattr("solune.party.time.time", lambda: fake_now[0])

    room = manager.apply_control(room.id, "host", "play", 5000)
    assert room is not None and room.paused is False
    assert manager.current_position(room) == 5000
    fake_now[0] = 1003.5
    assert manager.current_position(room) == 8500
    payload = manager.sync_payload(room, by="房主")
    assert payload["type"] == "sync" and payload["paused"] is False and payload["positionMs"] == 8500
    assert payload["by"] == "房主" and payload["at"] == 1003500

    room = manager.apply_control(room.id, "host", "pause")
    assert room is not None and room.paused is True
    assert manager.current_position(room) == 8500
    fake_now[0] = 1010.0  # paused clock does not advance
    assert manager.current_position(room) == 8500

    room = manager.apply_control(room.id, "host", "seek", -50)
    assert room is not None and room.position_ms == 0 and room.paused is True
    room = manager.apply_control(room.id, "host", "seek", 4200)
    assert room is not None and room.position_ms == 4200


def test_party_manager_chat_and_cleanup(monkeypatch):
    manager = PartyManager()
    room = manager.create(user_id="u1", name="房主", item_id="i")
    assert manager.add_chat("NOPE", "u1", "hi") is None
    assert manager.add_chat(room.id, "stranger", "hi") is None
    assert manager.add_chat(room.id, "u1", "   ") is None

    message = manager.add_chat(room.id, "u1", "  你好   世界  ")
    assert message is not None and message["text"] == "你好 世界" and message["name"] == "房主"
    long_message = manager.add_chat(room.id, "u1", "x" * 600)
    assert long_message is not None and len(long_message["text"]) == 400
    assert len(room.chats) == 2

    # cleanup drops idle rooms with no live sockets
    fake_now = [time.time() + 4000]
    monkeypatch.setattr("solune.party.time.time", lambda: fake_now[0])
    room.created_at = fake_now[0] - 4000
    room.updated_at = fake_now[0] - 4000
    assert manager.cleanup() == 1
    assert manager.get(room.id) is None


class _FakeSocket:
    def __init__(self, fail: bool = False):
        self.sent: list[dict] = []
        self.fail = fail

    async def send_text(self, text: str) -> None:
        if self.fail:
            raise RuntimeError("socket closed")
        import json

        self.sent.append(json.loads(text))


@pytest.mark.asyncio
async def test_party_manager_broadcast_drops_dead_sockets():
    manager = PartyManager()
    room = manager.create(user_id="u1", name="房主", item_id="i")
    manager.join(room.id, user_id="u2", name="朋友")
    good = _FakeSocket()
    bad = _FakeSocket(fail=True)
    room.members["u1"].websocket = good
    room.members["u2"].websocket = bad

    await manager.broadcast(room, {"type": "chat", "text": "hi"})
    # the dead socket's owner is detached, and remaining clients receive updated membership/sync
    assert [message["type"] for message in good.sent] == ["chat", "members", "sync"]
    assert good.sent[0] == {"type": "chat", "text": "hi"}
    assert "u2" not in room.members

    await manager.broadcast(room, {"type": "x"}, exclude="u1")
    assert len(good.sent) == 3
    await manager.broadcast_members(room)
    assert good.sent[-1]["type"] == "members"
    assert await manager.send_to(_FakeSocket(), {"type": "ping"}) is True
    assert await manager.send_to(_FakeSocket(fail=True), {"type": "ping"}) is False


# --------------------------------------------------------------------------- #
# Watch party — REST + WebSocket end-to-end
# --------------------------------------------------------------------------- #


def test_party_rest_and_websocket_sync(admin_client, movie_library):
    tc = admin_client
    item = movie_library["item"]

    # unknown item
    assert tc.post("/api/v1/party", json={"itemId": "nope"}).status_code == 404
    created = tc.post("/api/v1/party", json={"itemId": item["id"]})
    assert created.status_code == 200
    room = created.json()["room"]
    room_id = room["roomId"]
    assert room["itemId"] == item["id"] and room["hostId"] and len(room["members"]) == 1

    info = tc.get(f"/api/v1/party/{room_id.lower()}").json()["room"]
    assert info["roomId"] == room_id
    assert tc.get("/api/v1/party/NOPE00").status_code == 404

    guest = create_user_and_login(tc)
    host_ticket = tc.post("/api/v1/ws/ticket").json()["ticket"]
    guest_ticket = tc.post("/api/v1/ws/ticket", headers=guest["headers"]).json()["ticket"]

    def recv_until(ws, wanted: str, limit: int = 12) -> dict:
        for _ in range(limit):
            message = ws.receive_json()
            if message.get("type") == wanted:
                return message
        raise AssertionError(f"did not receive {wanted!r}")

    with tc.websocket_connect(f"/api/v1/party/{room_id}/ws?ticket={host_ticket}") as host_ws:
        state = host_ws.receive_json()
        assert state["type"] == "state" and state["itemId"] == item["id"]
        recv_until(host_ws, "members")

        with tc.websocket_connect(f"/api/v1/party/{room_id}/ws?ticket={guest_ticket}") as guest_ws:
            guest_state = guest_ws.receive_json()
            assert guest_state["type"] == "state" and len(guest_state["members"]) == 2
            members = recv_until(guest_ws, "members")
            assert len(members["members"]) == 2
            host_members = recv_until(host_ws, "members")
            assert {m["name"] for m in host_members["members"]} == {"管理员", "访客"}

            # ping / pong
            host_ws.send_text("not-json")  # ignored
            host_ws.send_json({"type": "ping"})
            assert recv_until(host_ws, "pong")["type"] == "pong"

            # host controls playback → everyone gets sync
            host_ws.send_json({"type": "control", "action": "play", "positionMs": 1200})
            host_sync = recv_until(host_ws, "sync")
            guest_sync = recv_until(guest_ws, "sync")
            assert host_sync["paused"] is False and host_sync["positionMs"] >= 1200
            assert guest_sync["paused"] is False and guest_sync["positionMs"] >= 1200
            assert guest_sync["by"] == "管理员"

            host_ws.send_json({"type": "control", "action": "pause"})
            paused = recv_until(guest_ws, "sync")
            assert paused["paused"] is True and "positionMs" in paused
            recv_until(host_ws, "sync")

            # invalid action from host
            host_ws.send_json({"type": "control", "action": "rewind"})
            assert recv_until(host_ws, "error")["code"] == "invalid_action"

            # guest cannot control
            guest_ws.send_json({"type": "control", "action": "play", "positionMs": 0})
            err = recv_until(guest_ws, "error")
            assert err["code"] == "not_host"

            # guest can request a sync snapshot
            guest_ws.send_json({"type": "sync_request"})
            assert recv_until(guest_ws, "sync")["paused"] is True

            # chat from both sides
            host_ws.send_json({"type": "chat", "text": "欢迎来到放映厅"})
            assert recv_until(guest_ws, "chat")["text"] == "欢迎来到放映厅"
            recv_until(host_ws, "chat")
            guest_ws.send_json({"type": "chat", "text": "收到！"})
            chat = recv_until(host_ws, "chat")
            assert chat["text"] == "收到！" and chat["name"] == "访客"
            # empty chat / non-dict payloads are ignored
            guest_ws.send_json({"type": "chat", "text": "   "})
            guest_ws.send_json([1, 2])
            guest_ws.send_json({"type": "unknown"})

        # guest disconnected → host is notified with remaining members
        remaining = recv_until(host_ws, "members")
        assert len(remaining["members"]) == 1 and remaining["members"][0]["isHost"] is True
    # host disconnected → room eventually empty and removed from the manager
    ctx = tc.app.state.ctx
    assert ctx.party.get(room_id) is None or all(
        m.websocket is None for m in ctx.party.get(room_id).members.values()
    )


def test_party_ws_rejects_bad_tickets_and_rooms(admin_client, movie_library):
    tc = admin_client
    room_id = tc.post("/api/v1/party", json={"itemId": movie_library["item"]["id"]}).json()["room"]["roomId"]
    from starlette.websockets import WebSocketDisconnect

    with (
        pytest.raises(WebSocketDisconnect),
        tc.websocket_connect(f"/api/v1/party/{room_id}/ws?ticket=invalid"),
    ):
        pass
    with pytest.raises(WebSocketDisconnect), tc.websocket_connect(f"/api/v1/party/{room_id}/ws"):
        pass
    ticket = tc.post("/api/v1/ws/ticket").json()["ticket"]
    with (
        pytest.raises(WebSocketDisconnect),
        tc.websocket_connect(f"/api/v1/party/UNKNOWN/ws?ticket={ticket}"),
    ):
        pass


# --------------------------------------------------------------------------- #
# Hardware acceleration detection
# --------------------------------------------------------------------------- #


FFMPEG_ENCODERS = """Encoders:
 V..... = Video
 ------
 V....D libx264              libx264 H.264 / AVC / MPEG-4 AVC / MPEG-4 part 10
 V....D libopenh264          OpenH264 H.264
 V....D h264_nvenc           NVIDIA NVENC H.264 encoder
 V..... h264_qsv             H.264 video encoding via QSV
 V..... h264_amf             AMD AMF H.264 Encoder
 V..... h264_videotoolbox    VideoToolbox H.264 Encoder
 A....D aac                  AAC encoder
"""


def test_hardware_parser_and_pick():
    available = parse_h264_encoders(FFMPEG_ENCODERS)
    assert available == ["h264_nvenc", "h264_qsv", "h264_amf", "h264_videotoolbox"]
    assert parse_h264_encoders("nothing here") == []
    # "libx264" alone is not a hardware candidate
    assert parse_h264_encoders(" V....D libx264  libx264 H.264") == []

    assert pick_candidate(available, "auto") == ("nvenc", "h264_nvenc", "NVIDIA NVENC")
    assert pick_candidate(available, "QSV") == ("qsv", "h264_qsv", "Intel Quick Sync (QSV)")
    assert pick_candidate(available, "h264_amf")[1] == "h264_amf"
    assert pick_candidate(available, "videotoolbox")[1] == "h264_videotoolbox"
    assert pick_candidate(available, "none") is None
    assert pick_candidate([], "auto") is None
    assert pick_candidate(["h264_qsv"], "nvenc") is None

    info = HardwareInfo(
        encoder="h264_nvenc", name="NVIDIA NVENC", acceleration="nvenc", available_encoders=available
    )
    assert info.hardware is True
    assert info.to_dict()["encoder"] == "h264_nvenc" and info.to_dict()["hardware"] is True
    software = HardwareInfo()
    assert software.hardware is False and software.encoder == "libx264"


@pytest.mark.asyncio
async def test_detect_hardware_paths(monkeypatch):
    from solune.config import Settings

    settings = Settings(data_dir="/tmp/does-not-matter")

    # ffmpeg binary missing → software fallback silently
    async def no_binary(args, limit=20.0):
        return 127, ""

    monkeypatch.setattr("solune.hardware._run_quiet", no_binary)
    info = await detect_hardware(settings)
    assert info.encoder == "libx264" and info.available_encoders == []

    # hwaccel=none skips detection entirely
    none_settings = Settings(data_dir="/tmp/x", hwaccel="none")

    async def should_not_run(args, limit=20.0):
        raise AssertionError("should not probe when hwaccel=none")

    monkeypatch.setattr("solune.hardware._run_quiet", should_not_run)
    info = await detect_hardware(none_settings)
    assert info.encoder == "libx264"

    # encoders present + selftest passes → hardware encoder chosen
    async def with_encoders(args, limit=20.0):
        return 0, FFMPEG_ENCODERS

    async def selftest_ok(s, encoder):
        return True

    monkeypatch.setattr("solune.hardware._run_quiet", with_encoders)
    monkeypatch.setattr("solune.hardware.selftest_encoder", selftest_ok)
    info = await detect_hardware(settings)
    assert info.encoder == "h264_nvenc" and info.acceleration == "nvenc" and len(info.available_encoders) == 4

    # explicit preference picks that encoder
    qsv = await detect_hardware(Settings(data_dir="/tmp/x", hwaccel="qsv"))
    assert qsv.encoder == "h264_qsv" and qsv.acceleration == "qsv"

    # explicit preference that is not compiled in → software fallback
    only_nvenc = FFMPEG_ENCODERS.replace("h264_qsv", "x264_something")
    monkeypatch.setattr("solune.hardware._run_quiet", lambda args, limit=20.0: _const(0, only_nvenc))
    vtb = await detect_hardware(Settings(data_dir="/tmp/x", hwaccel="videotoolbox"))
    assert vtb.encoder == "h264_videotoolbox"

    # selftest failure → software fallback
    async def selftest_fail(s, encoder):
        return False

    monkeypatch.setattr("solune.hardware.selftest_encoder", selftest_fail)
    info = await detect_hardware(settings)
    assert info.encoder == "libx264" and info.acceleration == "none" and len(info.available_encoders) == 3

    # no hardware encoders in the build → software
    monkeypatch.setattr(
        "solune.hardware._run_quiet", lambda args, limit=20.0: _const(0, "Encoders:\n V..... libx264\n")
    )
    info = await detect_hardware(settings)
    assert info.encoder == "libx264"


async def _const(code: int, output: str):
    return code, output


# --------------------------------------------------------------------------- #
# Notification channel plugin (notify.webhook)
# --------------------------------------------------------------------------- #


class _FakeResponse:
    def __init__(self, status_code: int = 200):
        self.status_code = status_code


class _FakeHttp:
    def __init__(self, fail: bool = False, status_code: int = 200):
        self.calls: list[dict] = []
        self.fail = fail
        self.status_code = status_code

    async def post(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        if self.fail:
            raise RuntimeError("network down")
        return _FakeResponse(self.status_code)


class _FakeEvents:
    def __init__(self):
        self.subs: dict[str, list] = {}

    def subscribe(self, event_type, handler, plugin_id=None):
        self.subs.setdefault(event_type, []).append(handler)


class _FakeRegistry:
    def __init__(self):
        self.records: list = []

    def add(self, record):
        self.records.append(record)


class _FakeKV:
    async def get(self, key, default=None):
        return default

    async def set(self, key, value, ttl_seconds=None):
        return None


class _FakeLogger:
    def warning(self, *args, **kwargs):
        return None


class _FakeDB:
    async def execute(self, *args, **kwargs):
        return 0


def _fake_ctx(config: dict) -> tuple[PluginContext, _FakeEvents, _FakeRegistry, _FakeHttp]:
    events, registry, http = _FakeEvents(), _FakeRegistry(), _FakeHttp()
    ctx = PluginContext(
        plugin_id="notify.webhook",
        manifest={"plugin": {"id": "notify.webhook"}},
        config=config,
        logger=_FakeLogger(),
        registry=registry,
        events=events,
        tasks=None,
        db=_FakeDB(),
        http=http,
        kv=_FakeKV(),
    )
    return ctx, events, registry, http


@pytest.mark.asyncio
async def test_notify_webhook_plugin_delivers_events():
    from solune_notify_webhook import NotifyWebhookPlugin, parse_events

    assert parse_events("") == ["item.imported", "library.scanned"]
    assert parse_events(None) == ["item.imported", "library.scanned"]
    assert parse_events("item.imported, bogus, library.scanned, item.imported") == [
        "item.imported",
        "library.scanned",
    ]
    assert parse_events("*") == [
        "item.imported",
        "item.metadata.updated",
        "library.scanned",
        "watchlist.new_episode",
    ]

    plugin = NotifyWebhookPlugin()
    ctx, events, registry, http = _fake_ctx(
        {"url": "https://hooks.example.com/solune", "events": "item.imported,library.scanned"}
    )
    await plugin.setup(ctx)

    assert set(events.subs) == {"item.imported", "library.scanned"}
    assert registry.records[0].point == "notification.channel" and registry.records[0].name == "webhook"

    # delivering an event posts JSON with the event name and payload
    await events.subs["item.imported"][0]({"itemId": "abc"})
    assert len(http.calls) == 1
    call = http.calls[0]
    assert call["url"] == "https://hooks.example.com/solune"
    assert call["json"] == {"source": "solune", "event": "item.imported", "payload": {"itemId": "abc"}}
    assert call["timeout"] == 8.0
    channel = registry.records[0].impl
    assert channel.deliveries == 1

    # empty URL → skipped without calling HTTP
    ctx2, events2, _registry2, http2 = _fake_ctx({"url": "  ", "events": "item.imported"})
    await plugin.setup(ctx2)
    await events2.subs["item.imported"][0]({"x": 1})
    assert http2.calls == []

    # HTTP errors and network failures are swallowed
    ctx3, events3, registry3, http3 = _fake_ctx(
        {"url": "https://hooks.example.com/x", "events": "item.imported"}
    )
    http3.status_code = 500
    await plugin.setup(ctx3)
    await events3.subs["item.imported"][0]({"x": 1})
    assert registry3.records[0].impl.deliveries == 1
    sent = await registry3.records[0].impl.send("item.imported", {})
    assert sent is False

    ctx4, events4, registry4, http4 = _fake_ctx(
        {"url": "https://hooks.example.com/x", "events": "item.imported"}
    )
    http4.fail = True
    await plugin.setup(ctx4)
    await events4.subs["item.imported"][0]({"x": 1})
    assert registry4.records[0].impl.deliveries == 0


def test_notify_webhook_manifest_is_discovered_by_runtime(admin_client):
    tc = admin_client
    items = tc.get("/api/v1/admin/plugins").json()["items"]
    plugin = next(p for p in items if p["id"] == "notify.webhook")
    assert plugin["status"] == "running"
    assert plugin["permissions"]["net.outbound"] == ["*"]
    assert any(cap["point"] == "notification.channel" for cap in plugin["capabilities"])
    extensions = tc.get("/api/v1/admin/plugins").json()["extensions"]
    assert any(e["point"] == "notification.channel" and e["pluginId"] == "notify.webhook" for e in extensions)
