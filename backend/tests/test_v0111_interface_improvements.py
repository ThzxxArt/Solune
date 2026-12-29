"""v0.1.11 interface, reliability and plugin regression tests."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import create_user_and_login, get_item

from solune_plugin_sdk import MetadataCandidate, MetadataQuery


class FakeResponse:
    def __init__(
        self,
        payload: Any = None,
        status_code: int = 200,
        *,
        content: bytes | None = None,
    ):
        self._payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload) if payload is not None else ""
        self.content = content if content is not None else self.text.encode("utf-8")

    def json(self) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeHttp:
    def __init__(self, handler):
        self.handler = handler
        self.calls: list[dict[str, Any]] = []

    async def get(self, url: str, **kwargs: Any):
        self.calls.append({"method": "GET", "url": url, **kwargs})
        result = self.handler("GET", url, kwargs)
        if isinstance(result, Exception):
            raise result
        return result

    async def post(self, url: str, **kwargs: Any):
        self.calls.append({"method": "POST", "url": url, **kwargs})
        result = self.handler("POST", url, kwargs)
        if isinstance(result, Exception):
            raise result
        return result


class FakeKv:
    def __init__(self) -> None:
        self.store: dict[str, Any] = {}

    async def get(self, key: str, default: Any = None) -> Any:
        return self.store.get(key, default)

    async def set(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        _ = ttl_seconds
        self.store[key] = value


class FakeLogger:
    def __init__(self) -> None:
        self.warnings: list[str] = []

    def warning(self, message: str = "", **_kwargs: Any) -> None:
        self.warnings.append(message)


def plugin_ctx(config: dict[str, Any] | None, handler=None) -> SimpleNamespace:
    return SimpleNamespace(
        config=config or {},
        http=FakeHttp(handler or (lambda method, url, kw: FakeResponse({}))),
        kv=FakeKv(),
        logger=FakeLogger(),
    )


# --------------------------------------------------------------------------- #
# Preferences, users, libraries, storages, items and audit filters
# --------------------------------------------------------------------------- #


def test_preferences_validation_and_allowed_user_checks(admin_client):
    tc = admin_client
    guest = create_user_and_login(tc, "pref_guest", "pref-guest-pass-1")
    guest_id = guest["user"]["id"]
    headers = guest["headers"]

    for bad in (
        {"theme": "neon"},
        {"language": "fr"},
        {"tvMode": "yes"},
        {"parentalMaxAge": 22},
        {"parentalMaxAge": True},
        {"unexpected": 1},
        {"theme": "dark", **{f"k{i}": i for i in range(16)}},
    ):
        response = tc.patch("/api/v1/auth/me", headers=headers, json={"preferences": bad})
        assert response.status_code == 422, (bad, response.text)
        assert response.json()["error"]["code"] == "invalid_preferences"

    valid = tc.patch(
        "/api/v1/auth/me",
        headers=headers,
        json={
            "preferences": {
                "theme": "light",
                "language": "en",
                "tvMode": True,
                "parentalMaxAge": 12,
                "onboardingDone": True,
            }
        },
    )
    assert valid.status_code == 200, valid.text
    prefs = valid.json()["user"]["preferences"]
    assert prefs["theme"] == "light" and prefs["language"] == "en"
    assert prefs["parentalMaxAge"] == 12 and prefs["tvMode"] is True

    bad_admin = tc.patch(f"/api/v1/admin/users/{guest_id}", json={"preferences": {"language": "fr"}})
    assert bad_admin.status_code == 422
    assert bad_admin.json()["error"]["code"] == "invalid_preferences"
    ok_admin = tc.patch(f"/api/v1/admin/users/{guest_id}", json={"preferences": {"theme": "dark"}})
    assert ok_admin.status_code == 200
    assert ok_admin.json()["user"]["preferences"]["theme"] == "dark"
    # Existing preferences are merged, not wiped by a partial update.
    assert ok_admin.json()["user"]["preferences"]["language"] == "en"

    root = tc.tmp_path / "allowed-user-library"  # type: ignore[attr-defined]
    root.mkdir()
    missing = tc.post(
        "/api/v1/admin/libraries",
        json={
            "name": "白名单库",
            "kind": "movie",
            "paths": [{"rootPath": str(root)}],
            "visibility": "restricted",
            "allowedUserIds": ["missing-user-id"],
        },
    )
    assert missing.status_code == 422 and missing.json()["error"]["code"] == "invalid_user"
    created = tc.post(
        "/api/v1/admin/libraries",
        json={
            "name": "白名单库",
            "kind": "movie",
            "paths": [{"rootPath": str(root)}],
            "visibility": "restricted",
            "allowedUserIds": [guest_id, guest_id],
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["library"]["allowedUserIds"] == [guest_id]
    library_id = created.json()["library"]["id"]
    invalid_update = tc.patch(
        f"/api/v1/admin/libraries/{library_id}", json={"allowedUserIds": ["missing-user-id"]}
    )
    assert invalid_update.status_code == 422


def test_storage_validation_and_existing_paths_with_disabled_storage(admin_client):
    tc = admin_client
    local_disabled = tc.patch("/api/v1/admin/storages/local", json={"enabled": False})
    assert local_disabled.status_code == 422
    assert local_disabled.json()["error"]["code"] == "local_storage_protected"
    blank_storage = tc.patch("/api/v1/admin/storages/local", json={"name": "   "})
    assert blank_storage.status_code == 422
    assert blank_storage.json()["error"]["code"] == "invalid_name"

    first = tc.tmp_path / "storage-one"  # type: ignore[attr-defined]
    second = tc.tmp_path / "storage-two"  # type: ignore[attr-defined]
    first.mkdir()
    second.mkdir()
    storage = tc.post(
        "/api/v1/admin/storages",
        json={"pluginId": "local", "name": "副本地存储", "config": {}, "enabled": True},
    )
    assert storage.status_code == 200, storage.text
    storage_id = storage.json()["storage"]["id"]

    created = tc.post(
        "/api/v1/admin/libraries",
        json={
            "name": "停用存储库",
            "kind": "movie",
            "paths": [{"rootPath": str(first), "storageId": storage_id}],
        },
    )
    assert created.status_code == 200, created.text
    library_id = created.json()["library"]["id"]
    assert tc.patch(f"/api/v1/admin/storages/{storage_id}", json={"enabled": False}).status_code == 200

    # Keeping an existing path is still allowed after its storage was disabled.
    kept = tc.patch(
        f"/api/v1/admin/libraries/{library_id}",
        json={"paths": [{"rootPath": str(first), "storageId": storage_id}]},
    )
    assert kept.status_code == 200, kept.text
    # Adding a new path on a disabled storage is rejected.
    added = tc.patch(
        f"/api/v1/admin/libraries/{library_id}",
        json={
            "paths": [
                {"rootPath": str(first), "storageId": storage_id},
                {"rootPath": str(second), "storageId": storage_id},
            ]
        },
    )
    assert added.status_code == 422
    assert added.json()["error"]["code"] == "invalid_path"


def test_admin_item_kind_lock_audit_filters_and_overview_stats(admin_client):
    from sqlalchemy import select

    from solune.models import MediaItem, Storage

    tc = admin_client
    ctx = tc.app.state.ctx
    admin_id = tc.get("/api/v1/auth/me").json()["user"]["id"]
    created_user = tc.post(
        "/api/v1/admin/users",
        json={"username": "audit_target", "password": "audit-pass-123", "displayName": "审计目标"},
    )
    assert created_user.status_code == 200, created_user.text

    async def seed() -> tuple[str, str, str]:
        async with ctx.sessionmaker() as session:
            movie = MediaItem(kind="movie", title="筛选电影", status="ready")
            series = MediaItem(kind="series", title="筛选剧集", status="ready")
            storage = Storage(
                id="v0111-disabled-storage",
                plugin_id="storage.webdav",
                name="停用远程存储",
                config={"url": "https://dav.invalid/root"},
                enabled=False,
            )
            session.add_all([movie, series, storage])
            await session.commit()
            return movie.id, series.id, storage.id

    movie_id, series_id, _storage_id = tc.portal.call(seed)

    movies = tc.get("/api/v1/admin/items", params={"kind": "movie", "q": "筛选"}).json()
    assert {row["id"] for row in movies["items"]} == {movie_id}
    series = tc.get("/api/v1/admin/items", params={"kind": "series", "q": "筛选"}).json()
    assert {row["id"] for row in series["items"]} == {series_id}

    invalid_lock = tc.patch(f"/api/v1/admin/items/{movie_id}", json={"locked": ["title", "bogus"]})
    assert invalid_lock.status_code == 422
    assert invalid_lock.json()["error"]["code"] == "invalid_locked"
    updated = tc.patch(
        f"/api/v1/admin/items/{movie_id}",
        json={"locked": ["title", "year"], "overview": "x" * 50001},
    )
    assert updated.status_code == 422  # overview length cap
    updated = tc.patch(
        f"/api/v1/admin/items/{movie_id}",
        json={
            "locked": ["title"],
            "overview": "简介",
            "genres": [" 科幻 ", "科幻", "", "  "],
            "tags": [" tag ", "tag"],
        },
    )
    assert updated.status_code == 200, updated.text
    item = updated.json()["item"]
    assert item["locked"] == ["title"]
    assert item["genres"] == ["科幻"] and item["tags"] == ["tag"]

    logs = tc.get("/api/v1/admin/audit-logs", params={"action": "user.create", "actor_id": admin_id}).json()
    assert logs["total"] >= 1
    assert all(row["action"] == "user.create" and row["actorId"] == admin_id for row in logs["items"])
    empty = tc.get("/api/v1/admin/audit-logs", params={"actor_id": "missing-actor"}).json()
    assert empty["total"] == 0 and empty["items"] == []

    overview = tc.get("/api/v1/admin/overview").json()
    assert isinstance(overview["stats"]["activeJobs"], int)
    assert isinstance(overview["activeSessionsTotal"], int)
    assert overview["stats"]["activeJobs"] >= 0

    async def active_storage_count() -> int:
        async with ctx.sessionmaker() as session:
            rows = (await session.execute(select(Storage))).scalars().all()
            return len(rows)

    assert tc.portal.call(active_storage_count) >= 1


def test_library_payload_excludes_soft_deleted_items(admin_client, movie_library):
    from solune.models import MediaItem

    tc = admin_client
    ctx = tc.app.state.ctx
    library_id = movie_library["library"]["id"]
    item_id = movie_library["item"]["id"]

    async def soft_delete() -> None:
        async with ctx.sessionmaker() as session:
            item = await session.get(MediaItem, item_id)
            assert item is not None
            item.deleted_at = item.created_at
            await session.commit()

    tc.portal.call(soft_delete)
    listed = tc.get("/api/v1/admin/libraries").json()["items"]
    target = next(row for row in listed if row["id"] == library_id)
    assert target["itemCount"] == 0
    assert target["fileCount"] == 0
    assert target["kind"] == "movie"


def test_admin_disable_and_password_change_cleanup_ws_and_party(admin_client, monkeypatch):
    tc = admin_client
    guest = create_user_and_login(tc, "realtime_guest", "realtime-guest-pass-1")
    guest_id = guest["user"]["id"]
    ctx = tc.app.state.ctx
    calls: list[tuple[str, str]] = []

    async def fake_ws(user_id: str) -> int:
        calls.append(("ws", user_id))
        return 1

    async def fake_party(user_id: str) -> int:
        calls.append(("party", user_id))
        return 1

    monkeypatch.setattr(ctx.ws, "disconnect_user", fake_ws)
    monkeypatch.setattr(ctx.party, "disconnect_user", fake_party)

    changed = tc.post(
        "/api/v1/auth/me/password",
        headers=guest["headers"],
        json={"currentPassword": "realtime-guest-pass-1", "newPassword": "realtime-guest-pass-2"},
    )
    assert changed.status_code == 200, changed.text
    assert ("ws", guest_id) in calls and ("party", guest_id) in calls

    calls.clear()
    disabled = tc.patch(f"/api/v1/admin/users/{guest_id}", json={"disabled": True})
    assert disabled.status_code == 200
    assert ("ws", guest_id) in calls and ("party", guest_id) in calls


@pytest.mark.asyncio
async def test_ws_admin_events_only_reach_admin_and_party_disconnect_promotes_host():
    from solune.party import PartyManager
    from solune.ws import WsHub

    class HubSocket:
        def __init__(self) -> None:
            self.sent: list[dict[str, Any]] = []
            self.closed: list[int | None] = []

        async def accept(self) -> None:
            return None

        async def send_text(self, message: str) -> None:
            self.sent.append(json.loads(message))

        async def close(self, code: int | None = None) -> None:
            self.closed.append(code)

    hub = WsHub()
    admin, regular, anonymous = HubSocket(), HubSocket(), HubSocket()
    await hub.connect(admin, "admin-1", is_admin=True)  # type: ignore[arg-type]
    await hub.connect(regular, "user-1")  # type: ignore[arg-type]
    await hub.connect(anonymous)  # type: ignore[arg-type]
    await hub._on_event("job.updated", {"status": "running"})
    assert len(admin.sent) == 1
    assert regular.sent == [] and anonymous.sent == []

    await hub._on_event("playback.started", {"userId": "user-1"})
    assert len(regular.sent) == 1 and len(admin.sent) == 1 and anonymous.sent == []
    assert await hub.disconnect_user("user-1") == 1
    assert regular.closed == [4401]

    class PartySocket:
        def __init__(self) -> None:
            self.sent: list[dict[str, Any]] = []
            self.closed: list[int | None] = []

        async def send_text(self, message: str) -> None:
            self.sent.append(json.loads(message))

        async def close(self, code: int | None = None) -> None:
            self.closed.append(code)

    manager = PartyManager()
    room = manager.create(user_id="u1", name="Host", item_id="item-1")
    host_one, host_two, guest = PartySocket(), PartySocket(), PartySocket()
    manager.attach(room.id, user_id="u1", name="Host", websocket=host_one)
    manager.attach(room.id, user_id="u1", name="Host", websocket=host_two)
    manager.attach(room.id, user_id="u2", name="Guest", websocket=guest)
    closed = await manager.disconnect_user("u1")
    assert closed == 2
    assert host_one.closed == [4401] and host_two.closed == [4401]
    assert "u1" not in room.members and room.host_id == "u2"
    assert any(message["type"] == "members" for message in guest.sent)
    assert any(message["type"] == "sync" for message in guest.sent)
    assert host_one.sent == [] and host_two.sent == []


# --------------------------------------------------------------------------- #
# Collections, playback and media HLS
# --------------------------------------------------------------------------- #


def test_collection_collaborators_are_idempotent_and_reject_disabled_users(admin_client):
    tc = admin_client
    create_user_and_login(tc, "collab_user", "collab-user-pass-1")
    disabled = create_user_and_login(tc, "disabled_collab", "disabled-collab-pass-1")
    disabled_id = disabled["user"]["id"]
    assert tc.patch(f"/api/v1/admin/users/{disabled_id}", json={"disabled": True}).status_code == 200

    collection = tc.post("/api/v1/me/collections", json={"name": "协作者测试"}).json()["collection"]
    cid = collection["id"]
    first = tc.post(f"/api/v1/me/collections/{cid}/collaborators", json={"username": "collab_user"})
    assert first.status_code == 200, first.text
    second = tc.post(f"/api/v1/me/collections/{cid}/collaborators", json={"username": "COLLAB_USER"})
    assert second.status_code == 200, second.text
    collaborators = tc.get(f"/api/v1/me/collections/{cid}/collaborators").json()
    assert collaborators["total"] == 1
    assert collaborators["items"][0]["username"] == "collab_user"

    rejected = tc.post(f"/api/v1/me/collections/{cid}/collaborators", json={"username": "disabled_collab"})
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "invalid_collaborator"


def test_playback_transcode_failure_returns_503_and_hls_rejects_disabled_owner(
    admin_client, movie_library, monkeypatch
):
    from solune.models import PlaybackSession

    tc = admin_client
    ctx = tc.app.state.ctx
    item = get_item(tc, movie_library["item"]["id"])
    file_id = item["files"][0]["id"]
    item_id = item["id"]

    async def broken_create_session(**_kwargs):
        raise RuntimeError("transcoder unavailable")

    monkeypatch.setattr(ctx.transcode, "create_session", broken_create_session)
    decision = tc.post(
        "/api/v1/playback/decide",
        json={
            "itemId": item_id,
            "capabilities": {
                "containers": ["webm"],
                "videoCodecs": ["vp9"],
                "audioCodecs": ["opus"],
                "hls": True,
            },
            "preferences": {},
        },
    )
    assert decision.status_code == 503
    assert decision.json()["error"]["code"] == "transcode_failed"

    guest = create_user_and_login(tc, "hls_guest", "hls-guest-pass-1")
    guest_id = guest["user"]["id"]
    hls_dir = ctx.settings.transcodes_dir / "v0111-hls-session"
    hls_dir.mkdir(parents=True, exist_ok=True)
    (hls_dir / "index.m3u8").write_text("#EXTM3U\n", encoding="utf-8")

    async def seed_session() -> None:
        async with ctx.sessionmaker() as session:
            session.add(
                PlaybackSession(
                    id="v0111-hls-session",
                    user_id=guest_id,
                    item_id=item_id,
                    file_id=file_id,
                    mode="transcode",
                    profile_id="720p",
                    token="hls-token",
                    hls_dir=str(hls_dir),
                    status="active",
                )
            )
            await session.commit()

    tc.portal.call(seed_session)
    url = "/api/v1/media/hls/v0111-hls-session/hls-token/index.m3u8"
    assert tc.get(url, headers=guest["headers"]).status_code == 200
    assert tc.patch(f"/api/v1/admin/users/{guest_id}", json={"disabled": True}).status_code == 200
    assert tc.get(url, headers=guest["headers"]).status_code == 404
    # A direct public lookup without a valid session token also stays hidden.
    assert tc.get("/api/v1/media/hls/v0111-hls-session/bad/index.m3u8").status_code == 404


# --------------------------------------------------------------------------- #
# Search assistant
# --------------------------------------------------------------------------- #


def test_assistant_search_reports_true_total_and_accepts_keywordless_interpretation(admin_client):
    from solune.models import Library, MediaItem
    from solune.plugins.registry import Registration

    tc = admin_client
    ctx = tc.app.state.ctx

    async def seed() -> None:
        async with ctx.sessionmaker() as session:
            library = Library(name="助手搜索库", kind="movie", visibility="public")
            session.add(library)
            await session.flush()
            for index in range(3):
                row = MediaItem(
                    library_id=library.id,
                    kind="movie",
                    title=f"机器人助手 {index}",
                    year=2020,
                    status="ready",
                )
                session.add(row)
                await session.flush()
                await ctx.search.index_item(session, row)
            await session.commit()

    tc.portal.call(seed)

    class KeywordlessAssistant:
        async def interpret(self, _query: str) -> dict[str, Any]:
            # No ``keywords`` key: only genre/year fields, which must still be accepted.
            return {"genres": [], "yearFrom": 1990, "yearTo": 2030}

    ctx.registry.add(
        Registration(
            point="search.assistant",
            name="v0111-keywordless",
            impl=KeywordlessAssistant(),
            plugin_id="v0111.assistant",
        )
    )
    response = tc.post("/api/v1/search/assistant", json={"q": "机器人助手", "limit": 2})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["interpretation"]["provider"] == "v0111-keywordless"
    assert len(data["items"]) == 2
    assert data["total"] == 3
    assert data["hasMore"] is True

    exact = tc.post("/api/v1/search/assistant", json={"q": "机器人助手", "limit": 50}).json()
    assert exact["total"] == 3 and exact["hasMore"] is False


# --------------------------------------------------------------------------- #
# Plugin and kernel unit regressions
# --------------------------------------------------------------------------- #


def test_metadata_year_runtime_rating_bounds(tmp_path):
    from solune.models import MediaItem
    from solune.serializers import _public_ratings
    from solune_plugin_sdk import MetadataResult

    ratings = _public_ratings(
        {
            "imdb": "8.25",
            "tmdb": "7",
            "bad": "nope",
            "bool": True,
            "none": None,
            "nan": float("nan"),
            "inf": float("inf"),
        }
    )
    assert ratings == {"imdb": 8.2, "tmdb": 7.0}

    import asyncio

    from solune.config import Settings
    from solune.context import AppContext

    settings = Settings(
        data_dir=tmp_path / "meta-data",
        web_dist=tmp_path / "no-web",
        admin_dist=tmp_path / "no-admin",
        secret_key="meta-test-secret-key-for-solune-unit-tests-0123456789",
    )
    settings.ensure_dirs()

    async def run() -> None:
        ctx = AppContext.create(settings)
        try:
            from solune.db import ensure_fts
            from solune.migrations_runner import run_migrations

            await run_migrations(settings.migration_db_url())
            await ensure_fts(ctx.engine)
            async with ctx.sessionmaker() as session:
                item = MediaItem(
                    kind="movie",
                    title="旧标题",
                    status="needs_review",
                    ratings={},
                    genres=[],
                    tags=[],
                    countries=[],
                    locked=[],
                    extra={},
                )
                session.add(item)
                await session.commit()
                await session.refresh(item)
                result = MetadataResult(
                    provider="unit",
                    external_id="v0111-bounds",
                    title="新标题",
                    year=1200,
                    premiere_date="1700-01-01",
                    runtime_ms=30 * 24 * 3600 * 1000,
                    ratings={"imdb": "8.4", "bad": True, "nan": float("nan")},
                    age_rating=99,
                )
                await ctx.metadata.apply_result(session, item, result)
                await session.commit()
                refreshed = await session.get(MediaItem, item.id)
                assert refreshed is not None
                assert refreshed.year is None
                assert refreshed.duration_ms == 0
                assert refreshed.ratings == {"imdb": 8.4}
                assert refreshed.rating_value == 8.4
                assert refreshed.age_rating == 21
        finally:
            await ctx.engine.dispose()

    asyncio.run(run())


def test_dandanplay_color_malformed_rows_and_error_propagation():
    from solune_danmaku_dandanplay import DandanplayProvider, parse_comments, pick_episode

    comments = parse_comments(
        {
            "comments": [
                {"p": "1.5,1,#abc,7", "m": "短色值"},
                {"p": "broken", "m": "应被丢弃"},
                {"p": "2.0,9,16777215,7", "m": "模式归一"},
                {"p": "3.0,1,16777215,7", "m": "   "},
                {"t": 4.0, "mode": 1, "color": "#f0a", "text": "旧格式"},
            ]
        }
    )
    assert [(row["time"], row["color"], row["text"]) for row in comments] == [
        (1.5, 0xAABBCC, "短色值"),
        (2.0, 0xFFFFFF, "模式归一"),
        (4.0, 0xFF00AA, "旧格式"),
    ]
    assert comments[1]["mode"] == 1

    payload = {
        "animes": [
            {
                "animeTitle": "目标动画",
                "episodes": [{"episodeId": 10, "episodeTitle": "第1集"}],
            },
            {
                "animeTitle": "其他动画",
                "episodes": [
                    {"episodeId": 20, "episodeTitle": "第1集"},
                    {"episodeId": 21, "episodeTitle": "第2集"},
                ],
            },
        ]
    }
    # Positional fallback must stay inside the best-matching group instead of borrowing another show.
    assert pick_episode(payload, {"title": "目标动画", "episodeNumber": 2}) is None
    assert pick_episode(payload, {"title": "目标动画", "episodeNumber": 1}) == "10"

    config = {"enabled": True, "base_url": "https://danmu.test", "app_id": "a", "app_secret": "b"}
    unavailable = DandanplayProvider(plugin_ctx(config, lambda *_: FakeResponse(None, status_code=503)))
    with pytest.raises(RuntimeError):
        asyncio.run(unavailable.fetch_comments({"title": "x"}))
    malformed = DandanplayProvider(plugin_ctx(config, lambda *_: FakeResponse(ValueError("bad json"))))
    with pytest.raises(RuntimeError):
        asyncio.run(malformed.fetch_comments({"title": "x"}))


def test_nfo_case_insensitive_and_xml_repair(tmp_path):
    from solune_metadata_nfo import NfoProvider, parse_nfo

    repaired = parse_nfo("<movie><title>A & B\x01</title><year>2020</year></movie>")
    assert repaired["title"] == "A & B" and repaired["year"] == 2020
    assert parse_nfo("<movie><title>broken") == {}

    show_dir = tmp_path / "Show"
    show_dir.mkdir()
    (show_dir / "TVSHOW.NFO").write_text(
        "<tvshow><title>Show &amp; Tell</title><year>2021</year></tvshow>", encoding="utf-8"
    )
    provider = NfoProvider(plugin_ctx({}))
    candidates = asyncio.run(
        provider.search(MetadataQuery(title="Show", kind="series", extra={"_dirs": [str(show_dir)]}))
    )
    assert len(candidates) == 1
    assert candidates[0].title == "Show & Tell" and candidates[0].year == 2021

    movie_dir = tmp_path / "Movie"
    movie_dir.mkdir()
    (movie_dir / "MOVIE.NFO").write_text("<movie><title>Movie & More</title></movie>", encoding="utf-8")
    movie_candidates = asyncio.run(
        provider.search(MetadataQuery(title="Movie", kind="movie", extra={"_dirs": [str(movie_dir)]}))
    )
    assert len(movie_candidates) == 1
    assert movie_candidates[0].title == "Movie & More"


def test_tmdb_keywords_release_dates_and_append_to_response():
    from solune_metadata_tmdb import TmdbProvider, map_age_rating

    assert (
        map_age_rating(
            {
                "release_dates": {
                    "results": [
                        {
                            "iso_3166_1": "US",
                            "release_dates": [{"certification": "R"}],
                        }
                    ]
                }
            }
        )
        == 18
    )
    assert map_age_rating({"content_ratings": {"results": [{"iso_3166_1": "US", "rating": "TV-14"}]}}) == 12

    payload = {
        "id": 1399,
        "name": "测试剧",
        "first_air_date": "2020-01-01",
        "keywords": {"results": [{"name": "奇幻"}, {"name": "冒险"}]},
        "content_ratings": {"results": [{"iso_3166_1": "US", "rating": "TV-MA"}]},
    }
    ctx = plugin_ctx({"api_key": "key"}, lambda *_: FakeResponse(payload))

    async def run():
        provider = TmdbProvider(ctx)
        candidate = MetadataCandidate(
            provider="tmdb",
            external_id="1399",
            title="测试剧",
            payload={"media_type": "tv"},
        )
        return await provider.fetch(candidate)

    result = asyncio.run(run())
    assert result is not None
    assert result.extra["keywords"] == ["奇幻", "冒险"]
    assert result.age_rating == 18
    params = ctx.http.calls[0]["params"]
    assert params["append_to_response"] == "credits,external_ids,images,keywords,content_ratings"
    assert "language" in params

    movie_ctx = plugin_ctx({"api_key": "key"}, lambda *_: FakeResponse({}))
    asyncio.run(
        TmdbProvider(movie_ctx).fetch(
            MetadataCandidate(
                provider="tmdb",
                external_id="1",
                title="电影",
                payload={"media_type": "movie"},
            )
        )
    )
    assert "release_dates" in movie_ctx.http.calls[0]["params"]["append_to_response"]


def test_opensubtitles_login_and_401_retry():
    from solune_subtitles_opensubtitles import OpenSubtitlesProvider

    login_count = 0
    download_calls: list[dict[str, Any]] = []

    def handler(method: str, url: str, kwargs: dict[str, Any]):
        nonlocal login_count
        if method == "POST" and url.endswith("/login"):
            login_count += 1
            assert kwargs["json"] == {"username": "user", "password": "pass"}
            return FakeResponse({"token": f"jwt-{login_count}"})
        if method == "POST" and url.endswith("/download"):
            download_calls.append(kwargs)
            auth = kwargs["headers"].get("Authorization")
            if auth == "Bearer jwt-1":
                return FakeResponse(None, status_code=401)
            return FakeResponse({"link": "/downloads/sub.srt", "file_name": "movie.srt"})
        if method == "GET" and url.endswith("/downloads/sub.srt"):
            return FakeResponse(content=b"1\n00:00:00,000 --> 00:00:01,000\nhi\n")
        return FakeResponse({}, status_code=404)

    ctx = plugin_ctx(
        {
            "enabled": True,
            "api_key": "key",
            "username": "user",
            "password": "pass",
            "base_url": "https://subs.test/api/v1",
        },
        handler,
    )
    result = asyncio.run(
        OpenSubtitlesProvider(ctx).download(
            "42", {"file_id": 42, "language": "zh-CN", "release": "Movie.2020"}
        )
    )
    assert login_count == 2
    assert [call["headers"].get("Authorization") for call in download_calls] == [
        "Bearer jwt-1",
        "Bearer jwt-2",
    ]
    assert result["content"].startswith(b"1\n")
    assert result["filename"] == "movie.srt"
    assert [value for key, value in ctx.kv.store.items() if key.startswith("opensubtitles:jwt:")] == ["jwt-2"]


def test_marketplace_hex_signature_semver_tolerance_and_string_mirrors():
    import time

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    from solune.config import Settings
    from solune.marketplace import (
        MarketError,
        MarketplaceService,
        _decode_b64_or_hex,
        verify_signature,
    )

    key = Ed25519PrivateKey.generate()
    public_bytes = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    public_hex = public_bytes.hex()
    sha = "a" * 64
    entry = {"id": "demo.plugin", "version": "1.2.3", "sha256": sha}
    signature = key.sign(b"demo.plugin:1.2.3:" + sha.encode())
    entry["signature"] = signature.hex()
    verify_signature(entry, public_hex)
    entry["signature"] = __import__("base64").b64encode(signature).decode()
    verify_signature(entry, __import__("base64").b64encode(public_bytes).decode())
    with pytest.raises(MarketError):
        verify_signature({**entry, "signature": "00"}, public_hex)
    with pytest.raises(MarketError):
        _decode_b64_or_hex("", 32)

    ctx = SimpleNamespace(
        settings=Settings(
            data_dir=Path("/tmp/v0111-market-test"),
            market_urls=[],
            market_mirrors=[],
            market_public_key="",
            market_allow_unsigned=True,
        ),
        runtime=SimpleNamespace(states={}),
    )
    service = MarketplaceService(ctx)  # type: ignore[arg-type]
    service._index = {
        "name": "测试市场",
        "plugins": [
            {"id": "p1", "version": "bad-version", "download_url": "https://example.invalid/bad.zip"},
            {"id": "p1", "version": "1.0.0", "download_url": "https://example.invalid/ok.zip"},
            {"id": "p2", "version": "not-semver"},
        ],
    }
    service._fetched_at = time.monotonic()
    service._index_source = "unit"
    listed = asyncio.run(service.list_plugins())
    assert [row["id"] for row in listed["plugins"]] == ["p1"]
    assert listed["plugins"][0]["version"] == "1.0.0"
    assert listed["plugins"][0]["availableVersions"] == ["1.0.0"]
    assert (
        MarketplaceService._pick_entry(
            [{"id": "p1", "version": "bad"}, {"id": "p1", "version": "1.0.0"}],
            "p1",
            None,
        )["version"]
        == "1.0.0"
    )
    with pytest.raises(MarketError):
        MarketplaceService._pick_entry([{"id": "p1", "version": "bad"}], "p1", None)


def test_remote_cache_backend_rejects_bad_downloads_and_unsafe_paths(tmp_path):
    from solune_plugin_sdk.storage import RemoteCacheBackend, RemoteFile

    class FakeRemote(RemoteCacheBackend):
        def __init__(self, root: Path) -> None:
            super().__init__({}, cache_root=root, storage_id="v0111")
            self.files: list[RemoteFile] = []

        def list_remote(self, root_path: str) -> list[RemoteFile]:
            return list(self.files)

        def remote_exists(self, root_path: str) -> bool:
            return True

        def download_remote(self, remote_id: str, root_path: str, rel_path: str, local_path: Path) -> None:
            if rel_path.endswith("bad.mp4"):
                local_path.write_bytes(b"123")
            else:
                local_path.write_bytes(b"data")

    backend = FakeRemote(tmp_path / "cache")
    backend.files = [
        RemoteFile("ok.mp4", "1", 4, 1.0),
        RemoteFile("bad.mp4", "2", 2, 1.0),
        RemoteFile("../escape.mp4", "3", 4, 1.0),
    ]
    walked = list(backend.walk("/", {"mp4"}))
    assert [found.rel_path for found in walked] == ["ok.mp4"]
    assert "bad.mp4" in backend.last_walk_failures
    with pytest.raises(ValueError):
        backend._cache_path("/", "../escape.mp4")

    key = f"{backend._root_hash('/')}:bad.mp4"
    backend._manifest[key] = {"remote_id": "2", "size": 2, "mtime": 1.0}
    with pytest.raises(RuntimeError):
        backend.resolve("/", "bad.mp4")


def test_embedded_subtitle_cache_uses_file_stamp_and_assistant_accepts_other_fields(tmp_path):
    from solune.api.media import _file_stamp
    from solune.models import MediaFile
    from solune.plugins.registry import ExtensionRegistry, Registration
    from solune.subtitles_online import AssistantService

    first = MediaFile(
        id="f1",
        item_id="i1",
        storage_id="local",
        root_path="/media",
        rel_path="a.mkv",
        size=100,
        mtime=1700000000.1,
    )
    second = MediaFile(
        id="f1",
        item_id="i1",
        storage_id="local",
        root_path="/media",
        rel_path="a.mkv",
        size=100,
        mtime=1700000000.2,
    )
    assert _file_stamp(first) != _file_stamp(second)
    third = MediaFile(
        id="f1",
        item_id="i1",
        storage_id="local",
        root_path="/media",
        rel_path="a.mkv",
        size=101,
        mtime=1700000000.1,
    )
    assert _file_stamp(first) != _file_stamp(third)

    class GenresOnly:
        async def interpret(self, _query: str) -> dict[str, Any]:
            return {"genres": ["动画", " 科幻 "], "yearFrom": "2024"}

    registry = ExtensionRegistry()
    registry.add(
        Registration(
            point="search.assistant",
            name="genres-only",
            impl=GenresOnly(),
            plugin_id="v0111.genres",
        )
    )
    result = asyncio.run(AssistantService(SimpleNamespace(registry=registry)).interpret("test"))
    assert result["provider"] == "genres-only"
    assert result["genres"] == ["动画", "科幻"]
    assert result["keywords"] == []
    assert result["yearFrom"] == 2024
