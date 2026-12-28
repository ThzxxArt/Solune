"""v0.1.24 batching, provider concurrency and state-consistency regression tests."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

import pytest
from conftest import make_image
from sqlalchemy import event

import solune.cast as cast_module
from solune.api.admin import _admin_library_payloads
from solune.api.library import library_payloads
from solune.api.subtitles import SubtitleTranslateRequest, translate_subtitle
from solune.cast import CastService
from solune.metadata import MetadataService
from solune.models import (
    Job,
    Library,
    LibraryPath,
    MediaFile,
    MediaItem,
    MediaStream,
    PlaybackSession,
    User,
    new_id,
)
from solune.party import PartyManager
from solune_plugin_sdk import MetadataCandidate, MetadataQuery, Registration


class QueryCounter:
    """Count SQL statements executed on an AsyncEngine while inside the context."""

    def __init__(self, engine) -> None:
        self.engine = engine
        self.count = 0

    def _before(self, *_args, **_kwargs) -> None:
        self.count += 1

    def __enter__(self) -> QueryCounter:
        event.listen(self.engine.sync_engine, "before_cursor_execute", self._before)
        return self

    def __exit__(self, *_exc) -> None:
        event.remove(self.engine.sync_engine, "before_cursor_execute", self._before)


def test_library_payloads_batch_counts_and_covers(admin_client) -> None:
    tc = admin_client
    ctx = tc.app.state.ctx

    async def seed(start: int, count: int) -> list[str]:
        ids: list[str] = []
        async with ctx.sessionmaker() as session:
            for index in range(start, start + count):
                library = Library(
                    id=new_id(),
                    name=f"批量电影库 {index}",
                    kind="movie",
                    visibility="public",
                    allowed_user_ids=[],
                    sort_order=index,
                )
                session.add(library)
                for item_index in range(2):
                    session.add(
                        MediaItem(
                            id=new_id(),
                            library_id=library.id,
                            kind="movie",
                            title=f"电影 {index}-{item_index}",
                            poster=f"{index + 1:024x}" if item_index == 0 else None,
                            status="ready",
                        )
                    )
                ids.append(library.id)
            await session.commit()
        return ids

    tc.portal.call(seed, 0, 1)
    with QueryCounter(ctx.engine) as libraries_baseline:
        first_libraries = tc.get("/api/v1/libraries")
    assert first_libraries.status_code == 200
    first_payload = first_libraries.json()["items"]
    assert len(first_payload) == 1
    assert first_payload[0]["itemCount"] == 2
    assert first_payload[0]["cover"] == f"{1:024x}"

    with QueryCounter(ctx.engine) as home_baseline:
        first_home = tc.get("/api/v1/me/home")
    assert first_home.status_code == 200
    assert len(first_home.json()["libraries"]) == 1

    tc.portal.call(seed, 1, 5)
    with QueryCounter(ctx.engine) as libraries_expanded:
        second_libraries = tc.get("/api/v1/libraries")
    assert second_libraries.status_code == 200
    # Counts and covers are fetched in O(1) queries regardless of library count.
    assert libraries_expanded.count == libraries_baseline.count
    items = second_libraries.json()["items"]
    assert [item["name"] for item in items] == [f"批量电影库 {index}" for index in range(6)]
    assert [item["itemCount"] for item in items] == [2] * 6
    assert [item["cover"] for item in items] == [f"{index + 1:024x}" for index in range(6)]

    with QueryCounter(ctx.engine) as home_expanded:
        second_home = tc.get("/api/v1/me/home")
    assert second_home.status_code == 200
    assert home_expanded.count == home_baseline.count
    home_libraries = second_home.json()["libraries"]
    assert len(home_libraries) == 6
    assert [item["itemCount"] for item in home_libraries] == [2] * 6


def test_library_payloads_preserve_age_filtering(admin_client) -> None:
    tc = admin_client
    ctx = tc.app.state.ctx

    async def seed() -> tuple[str, str]:
        async with ctx.sessionmaker() as session:
            library = Library(
                id=new_id(),
                name="分级电影库",
                kind="movie",
                visibility="public",
                allowed_user_ids=[],
                sort_order=0,
            )
            session.add(library)
            safe = MediaItem(
                id=new_id(),
                library_id=library.id,
                kind="movie",
                title="儿童电影",
                age_rating=0,
                poster="a" * 24,
                status="ready",
            )
            adult = MediaItem(
                id=new_id(),
                library_id=library.id,
                kind="movie",
                title="成人电影",
                age_rating=18,
                poster="b" * 24,
                status="ready",
            )
            session.add_all([safe, adult])
            await session.commit()
            return library.id, adult.id

    library_id, adult_id = tc.portal.call(seed)
    created = tc.post(
        "/api/v1/admin/users",
        json={"username": "kid", "password": "kid-password-123", "displayName": "孩子"},
    )
    assert created.status_code == 200
    login = tc.post("/api/v1/auth/login", json={"username": "kid", "password": "kid-password-123"})
    token = login.json()["accessToken"]
    headers = {"Authorization": f"Bearer {token}"}
    patched = tc.patch(
        "/api/v1/auth/me",
        headers=headers,
        json={"preferences": {"parentalMaxAge": 12}},
    )
    assert patched.status_code == 200
    payload = tc.get("/api/v1/libraries", headers=headers).json()["items"][0]
    assert payload["id"] == library_id
    assert payload["itemCount"] == 1
    assert payload["cover"] == "a" * 24
    assert tc.get(f"/api/v1/items/{adult_id}", headers=headers).status_code == 404


def test_admin_library_payloads_and_overview_batch(admin_client) -> None:
    tc = admin_client
    ctx = tc.app.state.ctx
    admin_id = tc.get("/api/v1/auth/me").json()["user"]["id"]

    async def seed(start: int, count: int) -> list[dict[str, str]]:
        created: list[dict[str, str]] = []
        async with ctx.sessionmaker() as session:
            for index in range(start, start + count):
                library = Library(
                    id=new_id(),
                    name=f"后台电影库 {index}",
                    kind="movie",
                    visibility="public",
                    allowed_user_ids=[],
                    sort_order=index,
                )
                session.add(library)
                await session.flush()
                session.add(
                    LibraryPath(
                        id=new_id(),
                        library_id=library.id,
                        storage_id="local",
                        root_path=f"/srv/media/library-{index}",
                        exclude=[],
                    )
                )
                item = MediaItem(
                    id=new_id(),
                    library_id=library.id,
                    kind="movie",
                    title=f"后台电影 {index}",
                    status="ready",
                )
                session.add(item)
                await session.flush()
                media_file = MediaFile(
                    id=new_id(),
                    item_id=item.id,
                    storage_id="local",
                    root_path=f"/srv/media/library-{index}",
                    rel_path=f"movie-{index}.mkv",
                    size=1024,
                    mtime=1.0,
                )
                session.add(media_file)
                await session.flush()
                session.add(
                    PlaybackSession(
                        id=new_id(),
                        user_id=admin_id,
                        item_id=item.id,
                        file_id=media_file.id,
                        mode="direct",
                        token=new_id(),
                        status="active",
                    )
                )
                if index == 0:
                    session.add(
                        Job(
                            id=new_id(),
                            type="scan.library",
                            queue="scan",
                            status="pending",
                            payload={"libraryId": library.id, "full": False},
                        )
                    )
                await session.flush()
                created.append({"library_id": library.id, "item_id": item.id, "file_id": media_file.id})
            await session.commit()
        return created

    tc.portal.call(seed, 0, 1)
    with QueryCounter(ctx.engine) as libraries_baseline:
        first = tc.get("/api/v1/admin/libraries")
    assert first.status_code == 200
    with QueryCounter(ctx.engine) as overview_baseline:
        first_overview = tc.get("/api/v1/admin/overview")
    assert first_overview.status_code == 200
    first_overview_data = first_overview.json()
    assert first_overview_data["itemsByLibrary"][0]["count"] == 1
    assert first_overview_data["activeSessions"][0]["userName"] == "管理员"
    assert first_overview_data["activeSessions"][0]["title"] == "后台电影 0"

    seeded = tc.portal.call(seed, 1, 4)
    with QueryCounter(ctx.engine) as libraries_expanded:
        second = tc.get("/api/v1/admin/libraries")
    assert second.status_code == 200
    assert libraries_expanded.count == libraries_baseline.count
    library_items = second.json()["items"]
    assert len(library_items) == 5
    assert [entry["itemCount"] for entry in library_items] == [1] * 5
    assert [entry["fileCount"] for entry in library_items] == [1] * 5
    assert all(len(entry["paths"]) == 1 for entry in library_items)
    assert library_items[0]["scanJob"] is not None
    assert all(entry["scanJob"] is None for entry in library_items[1:])
    assert any(entry["id"] == seeded[0]["library_id"] for entry in library_items)

    with QueryCounter(ctx.engine) as overview_expanded:
        second_overview = tc.get("/api/v1/admin/overview")
    assert second_overview.status_code == 200
    assert overview_expanded.count == overview_baseline.count
    overview_data = second_overview.json()
    assert [entry["count"] for entry in overview_data["itemsByLibrary"]] == [1] * 5
    assert len(overview_data["activeSessions"]) == 5
    assert {entry["userName"] for entry in overview_data["activeSessions"]} == {"管理员"}
    assert {entry["title"] for entry in overview_data["activeSessions"]} == {
        f"后台电影 {index}" for index in range(5)
    }


def test_library_and_admin_item_search_is_case_insensitive(admin_client) -> None:
    tc = admin_client
    ctx = tc.app.state.ctx

    async def seed() -> str:
        async with ctx.sessionmaker() as session:
            library = Library(
                id=new_id(),
                name="检索库",
                kind="movie",
                visibility="public",
                allowed_user_ids=[],
            )
            session.add(library)
            item = MediaItem(
                id=new_id(),
                library_id=library.id,
                kind="movie",
                title="The Matrix",
                original_title="Matrix Original",
                aliases=["Sci-Fi Classic"],
                status="ready",
            )
            session.add(item)
            await session.commit()
            return library.id

    library_id = tc.portal.call(seed)
    matched = tc.get(f"/api/v1/libraries/{library_id}/items", params={"q": "THE MATRIX"})
    assert matched.status_code == 200
    assert [item["title"] for item in matched.json()["items"]] == ["The Matrix"]
    alias_match = tc.get(f"/api/v1/libraries/{library_id}/items", params={"q": "sci-fi"})
    assert [item["title"] for item in alias_match.json()["items"]] == ["The Matrix"]
    admin_match = tc.get("/api/v1/admin/items", params={"q": "matrix"})
    assert admin_match.status_code == 200
    assert [item["title"] for item in admin_match.json()["items"]] == ["The Matrix"]


@pytest.mark.asyncio
async def test_provider_searches_run_concurrently(bare_ctx) -> None:
    ctx = bare_ctx
    async with ctx.sessionmaker() as session:
        library = Library(id=new_id(), name="并发库", kind="movie", visibility="public", allowed_user_ids=[])
        session.add(library)
        item = MediaItem(
            id=new_id(), library_id=library.id, kind="movie", title="Concurrent Movie", status="ready"
        )
        session.add(item)
        await session.commit()
        item_id = item.id

    state = {"active": 0, "max": 0, "meta_active": 0, "meta_max": 0, "danmaku_active": 0, "danmaku_max": 0}

    class SlowSubtitleProvider:
        def __init__(self, result_id: str, downloads: int, *, fail: bool = False) -> None:
            self.result_id = result_id
            self.downloads = downloads
            self.fail = fail

        async def search(self, context: dict[str, Any]) -> list[dict[str, Any]]:
            if self.fail:
                raise RuntimeError("provider failed")
            state["active"] += 1
            state["max"] = max(state["max"], state["active"])
            try:
                await asyncio.sleep(0.05)
            finally:
                state["active"] -= 1
            return [
                {
                    "id": self.result_id,
                    "title": self.result_id,
                    "downloads": self.downloads,
                    "format": "srt",
                }
            ]

        async def download(self, result_id: str, payload: dict[str, Any]) -> dict[str, Any]:
            raise RuntimeError("not used")

    for name, impl, priority in (
        ("sub-a", SlowSubtitleProvider("sub-a", 5), 90),
        ("sub-b", SlowSubtitleProvider("sub-b", 99), 80),
        ("sub-broken", SlowSubtitleProvider("broken", 1, fail=True), 70),
    ):
        ctx.registry.add(
            Registration(
                point="subtitle.provider", name=name, impl=impl, plugin_id="test.v0123", priority=priority
            )
        )
    async with ctx.sessionmaker() as session:
        item = await session.get(MediaItem, item_id)
        assert item is not None
        subtitle_result = await ctx.subtitle_search.search(session, item, query="Concurrent")
    assert state["max"] >= 2
    assert [entry["id"] for entry in subtitle_result["items"]] == ["sub-b", "sub-a"]
    assert subtitle_result["providers"] == ["sub-a", "sub-b"]

    class SlowDanmakuProvider:
        def __init__(self, text: str) -> None:
            self.text = text

        async def fetch_comments(self, context: dict[str, Any]) -> list[dict[str, Any]]:
            state["danmaku_active"] += 1
            state["danmaku_max"] = max(state["danmaku_max"], state["danmaku_active"])
            try:
                await asyncio.sleep(0.05)
            finally:
                state["danmaku_active"] -= 1
            return [{"time": 1.0, "text": self.text, "mode": 1, "color": 0xFFFFFF}]

    for name, impl, priority in (
        ("dan-a", SlowDanmakuProvider("first"), 90),
        ("dan-b", SlowDanmakuProvider("second"), 80),
    ):
        ctx.registry.add(
            Registration(
                point="danmaku.provider", name=name, impl=impl, plugin_id="test.v0123", priority=priority
            )
        )
    assert state["max"] >= 2
    async with ctx.sessionmaker() as session:
        item = await session.get(MediaItem, item_id)
        assert item is not None
        danmaku_result = await ctx.danmaku.fetch(session, item)
    assert state["danmaku_max"] >= 2
    assert [comment["text"] for comment in danmaku_result["comments"]] == ["first", "second"]
    assert danmaku_result["providers"] == ["dan-a", "dan-b"]

    class SlowMetadataProvider:
        def __init__(self, external_id: str) -> None:
            self.external_id = external_id

        async def search(self, query: MetadataQuery) -> list[MetadataCandidate]:
            state["meta_active"] += 1
            state["meta_max"] = max(state["meta_max"], state["meta_active"])
            try:
                await asyncio.sleep(0.05)
            finally:
                state["meta_active"] -= 1
            return [
                MetadataCandidate(
                    provider="test",
                    external_id=self.external_id,
                    title=query.title,
                    year=query.year,
                )
            ]

        async def fetch(self, candidate: MetadataCandidate) -> None:
            raise RuntimeError("not used")

    for name, impl, priority in (
        ("meta-a", SlowMetadataProvider("meta-a"), 90),
        ("meta-b", SlowMetadataProvider("meta-b"), 80),
    ):
        ctx.registry.add(
            Registration(
                point="metadata.provider",
                name=name,
                impl=impl,
                meta={"kinds": ["movie"]},
                plugin_id="test.v0123",
                priority=priority,
            )
        )
    metadata = MetadataService(ctx)
    candidates = await metadata.search(MetadataQuery(title="Concurrent Movie", kind="movie", year=2024))
    assert state["meta_max"] >= 2
    assert [candidate.external_id for candidate in candidates] == ["meta-a", "meta-b"]


@pytest.mark.asyncio
async def test_cast_discover_fetches_descriptions_concurrently(bare_ctx, monkeypatch) -> None:
    ctx = bare_ctx
    state = {"active": 0, "max": 0}

    def description(name: str, udn: str) -> str:
        return (
            "<root><device>"
            f"<friendlyName>{name}</friendlyName>"
            f"<UDN>uuid:{udn}</UDN>"
            "</device><serviceList><service>"
            "<serviceType>urn:schemas-upnp-org:service:AVTransport:1</serviceType>"
            "<controlURL>/avtransport/control</controlURL>"
            "</service></serviceList></root>"
        )

    class FakeResponse:
        status_code = 200
        headers: dict[str, str] = {}

        def __init__(self, text: str) -> None:
            self.text = text

    class FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *args: Any) -> bool:
            return False

        async def get(self, location: str) -> FakeResponse:
            state["active"] += 1
            state["max"] = max(state["max"], state["active"])
            try:
                await asyncio.sleep(0.05)
            finally:
                state["active"] -= 1
            if location.endswith("/a.xml"):
                return FakeResponse(description("客厅电视", "renderer-a"))
            return FakeResponse(description("卧室电视", "renderer-b"))

    monkeypatch.setattr(
        cast_module,
        "_ssdp_discover",
        lambda timeout: ["http://192.168.1.10:1234/a.xml", "http://192.168.1.11:1234/b.xml"],
    )
    monkeypatch.setattr(cast_module.httpx, "AsyncClient", FakeClient)
    service = CastService(ctx)
    found = await service.discover(force=True, timeout=0.01)
    assert state["max"] >= 2
    assert [device.id for device in found] == ["renderer-a", "renderer-b"]
    assert [device.name for device in found] == ["客厅电视", "卧室电视"]


@pytest.mark.asyncio
async def test_party_broadcast_dead_socket_updates_members_and_host() -> None:
    class FakeSocket:
        def __init__(self, *, fail: bool = False) -> None:
            self.fail = fail
            self.sent: list[dict[str, Any]] = []

        async def send_text(self, payload: str) -> None:
            if self.fail:
                raise RuntimeError("socket closed")
            self.sent.append(json.loads(payload))

    party = PartyManager()
    room = party.create(user_id="host", name="房主", item_id="item-1")
    host_socket = FakeSocket(fail=True)
    guest_socket = FakeSocket()
    party.attach(room.id, user_id="host", name="房主", websocket=host_socket)
    party.attach(room.id, user_id="guest", name="访客", websocket=guest_socket)

    await party.broadcast(room, {"type": "chat", "userId": "guest", "text": "hello"})

    assert party.get(room.id) is not None
    assert room.host_id == "guest"
    guest = room.members["guest"]
    assert guest.is_host is True
    assert "host" not in room.members
    types = [message["type"] for message in guest_socket.sent]
    assert types == ["chat", "members", "sync"]
    members_message = guest_socket.sent[1]
    assert members_message["hostId"] == "guest"
    assert [member["userId"] for member in members_message["members"]] == ["guest"]
    assert guest_socket.sent[2]["hostId"] == "guest"

    # A failed broadcast from a non-host guest also informs remaining clients.
    room2 = party.create(user_id="host", name="房主", item_id="item-2")
    host_ws = FakeSocket()
    dead_guest_ws = FakeSocket(fail=True)
    party.attach(room2.id, user_id="host", name="房主", websocket=host_ws)
    party.attach(room2.id, user_id="guest", name="访客", websocket=dead_guest_ws)
    await party.broadcast(room2, {"type": "chat", "userId": "guest", "text": "bye"})
    assert [message["type"] for message in host_ws.sent] == ["chat", "members", "sync"]
    assert [member["userId"] for member in host_ws.sent[1]["members"]] == ["host"]
    assert "guest" not in room2.members

    # A room whose only socket is dead is removed without raising.
    room3 = party.create(user_id="solo", name="独行者", item_id="item-3")
    party.attach(room3.id, user_id="solo", name="独行者", websocket=FakeSocket(fail=True))
    await party.broadcast(room3, {"type": "chat", "text": "alone"})
    assert party.get(room3.id) is None


def test_translate_subtitle_concurrent_requests_share_one_provider_call(admin_client) -> None:
    tc = admin_client
    ctx = tc.app.state.ctx
    admin_id = tc.get("/api/v1/auth/me").json()["user"]["id"]
    subtitle_root = tc.tmp_path / "translate-root"  # type: ignore[attr-defined]
    subtitle_root.mkdir(parents=True, exist_ok=True)
    subtitle_file = subtitle_root / "movie.srt"
    subtitle_file.write_text("1\n00:00:00,000 --> 00:00:01,500\n第一条字幕\n", encoding="utf-8")

    async def seed() -> tuple[str, str]:
        async with ctx.sessionmaker() as session:
            item = MediaItem(id=new_id(), kind="movie", title="翻译电影", status="ready")
            session.add(item)
            await session.flush()
            media_file = MediaFile(
                id=new_id(),
                item_id=item.id,
                storage_id="local",
                root_path=str(subtitle_root),
                rel_path=subtitle_file.name,
                size=subtitle_file.stat().st_size,
                mtime=subtitle_file.stat().st_mtime,
                fingerprint="subtitle-test",
            )
            session.add(media_file)
            await session.flush()
            stream = MediaStream(
                id=new_id(),
                file_id=media_file.id,
                idx=1,
                kind="subtitle",
                codec="srt",
                format="srt",
                language="zh-Hans",
                is_external=True,
                path=str(subtitle_file),
            )
            session.add(stream)
            await session.commit()
            return item.id, stream.id

    _item_id, stream_id = tc.portal.call(seed)
    calls = {"count": 0}

    class SlowTranslator:
        async def translate_vtt(self, vtt: str, target_language: str) -> str:
            calls["count"] += 1
            await asyncio.sleep(0.08)
            return f"WEBVTT\n\n00:00:00.000 --> 00:00:01.500\nTranslated #{calls['count']}\n"

    ctx.registry.add(
        Registration(
            point="subtitle.processor", name="slow-ai", impl=SlowTranslator(), plugin_id="test.v0123"
        )
    )

    async def translate_once() -> dict[str, Any]:
        async with ctx.sessionmaker() as session:
            user = await session.get(User, admin_id)
            assert user is not None
            return await translate_subtitle(
                stream_id,
                SubtitleTranslateRequest(targetLanguage="en"),
                user,
                ctx,
                session,
            )

    async def run_concurrent() -> list[dict[str, Any]]:
        return list(await asyncio.gather(translate_once(), translate_once()))

    results = tc.portal.call(run_concurrent)
    assert calls["count"] == 1
    assert sorted(result["cached"] for result in results) == [False, True]
    assert sorted(result["provider"] for result in results) == ["cache", "slow-ai"]
    assert all("Translated #1" in result["vtt"] for result in results)

    cache_dir = ctx.settings.cache_dir / "subtitles" / "translated"
    old_cache = sorted(cache_dir.glob(f"{stream_id}_en_*.vtt"))
    assert len(old_cache) == 1

    subtitle_file.write_text("1\n00:00:00,000 --> 00:00:01,500\n更新后的第二条字幕\n", encoding="utf-8")
    updated = tc.portal.call(translate_once)
    assert calls["count"] == 2
    assert updated["cached"] is False
    assert updated["provider"] == "slow-ai"
    new_cache = sorted(cache_dir.glob(f"{stream_id}_en_*.vtt"))
    assert len(new_cache) == 1
    assert new_cache[0] != old_cache[0]
    assert not old_cache[0].exists()


def test_photo_variant_reuses_latest_stamp_under_lock(tmp_path: Path) -> None:
    from solune.images import ImageService

    source = tmp_path / "photo.jpg"
    make_image(source, size=(80, 60), color=(10, 20, 30))
    service = ImageService(tmp_path / "images", tmp_path / "photos")
    original = service._photo_target
    calls = {"count": 0, "old": None}

    def swapped(file_id: str, source_path: Path, size: str) -> Path | None:
        calls["count"] += 1
        target = original(file_id, source_path, size)
        if calls["count"] == 1:
            calls["old"] = target
            # Simulate the file changing between the fast-path stat and generation.
            make_image(source_path, size=(90, 70), color=(40, 50, 60))
            stat = source_path.stat()
            os.utime(source_path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
        return target

    service._photo_target = swapped  # type: ignore[method-assign]
    result = service.photo_variant("file-1", source, "sm")
    assert result is not None and result.exists()
    assert calls["old"] is not None
    assert result != calls["old"]
    assert result == original("file-1", source, "sm")
    assert not calls["old"].exists()


def test_library_batch_helpers_return_shaped_payloads(admin_client) -> None:
    tc = admin_client
    ctx = tc.app.state.ctx
    admin_id = tc.get("/api/v1/auth/me").json()["user"]["id"]

    async def check() -> None:
        async with ctx.sessionmaker() as session:
            library = Library(
                id=new_id(),
                name="空库",
                kind="movie",
                visibility="public",
                allowed_user_ids=[],
            )
            session.add(library)
            await session.commit()
            user = await session.get(User, admin_id)
            assert user is not None
            assert await library_payloads(ctx, session, []) == {}
            user_payloads = await library_payloads(ctx, session, [library], user)
            assert user_payloads[library.id]["itemCount"] == 0
            assert user_payloads[library.id]["cover"] is None
            assert await _admin_library_payloads(ctx, session, []) == {}
            admin_payloads = await _admin_library_payloads(ctx, session, [library])
            payload = admin_payloads[library.id]
            assert payload["itemCount"] == 0
            assert payload["fileCount"] == 0
            assert payload["paths"] == []
            assert payload["visibility"] == "public"

    tc.portal.call(check)
