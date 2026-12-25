"""v0.1.7 kernel and built-in plugin regression tests."""

from __future__ import annotations

import asyncio
import os
import socket
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import (
    create_library_via_api,
    create_user_and_login,
    get_item,
    make_image,
    make_mp3,
    make_video,
    top_items,
    wait_job,
)

from solune_plugin_sdk import MetadataCandidate, MetadataQuery, MetadataResult


class FakeResponse:
    def __init__(self, payload: Any = None, status_code: int = 200, *, content: bytes | None = None):
        self._payload = payload
        self.status_code = status_code
        self.content = content if content is not None else b""
        self.text = ""

    def json(self) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeHttp:
    def __init__(self, handler):
        self.handler = handler
        self.calls: list[dict[str, Any]] = []

    @staticmethod
    def is_allowed(url: str) -> bool:
        return True

    async def get(self, url: str, **kwargs: Any):
        self.calls.append({"method": "GET", "url": url, **kwargs})
        result = self.handler(url, kwargs)
        if isinstance(result, Exception):
            raise result
        return result

    async def post(self, url: str, **kwargs: Any):
        self.calls.append({"method": "POST", "url": url, **kwargs})
        result = self.handler(url, kwargs)
        if isinstance(result, Exception):
            raise result
        return result


class FakeKv:
    def __init__(self) -> None:
        self.store: dict[str, Any] = {}

    async def get(self, key: str, default: Any = None) -> Any:
        return self.store.get(key, default)

    async def set(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        self.store[key] = value


class FakeLogger:
    def __init__(self) -> None:
        self.warnings: list[str] = []

    def warning(self, message: str = "", **kwargs: Any) -> None:
        self.warnings.append(message)


def fake_ctx(config: dict[str, Any] | None = None, handler=None) -> SimpleNamespace:
    return SimpleNamespace(
        config=config or {},
        http=FakeHttp(handler or (lambda url, kw: FakeResponse({}))),
        kv=FakeKv(),
        logger=FakeLogger(),
    )


async def _add_registration(ctx: Any, record: Any) -> None:
    ctx.registry.add(record)


async def _remove_plugin(ctx: Any, plugin_id: str) -> None:
    ctx.registry.remove_plugin(plugin_id)


async def _create_stream(sessionmaker: Any, fields: dict[str, Any]) -> str:
    from solune.models import MediaStream

    async with sessionmaker() as session:
        row = MediaStream(**fields)
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return row.id


async def _wait_queue_job(queue: Any, job_id: str, timeout: float = 6.0):  # noqa: ASYNC109
    deadline = asyncio.get_running_loop().time() + timeout
    last = None
    while asyncio.get_running_loop().time() < deadline:
        last = await queue.get(job_id)
        if last is not None and last.status in {"succeeded", "failed", "cancelled"}:
            return last
        await asyncio.sleep(0.02)
    raise AssertionError(f"job {job_id} did not finish: {last}")


# --------------------------------------------------------------------------- #
# Access control, playback selection and sharing permissions
# --------------------------------------------------------------------------- #


def test_season_rating_is_inherited_by_episodes_and_playback_selection(admin_client, ffmpeg_available):
    tc = admin_client
    if not ffmpeg_available:
        pytest.skip("ffmpeg is required")
    root = tc.tmp_path / "season-age-series"  # type: ignore[attr-defined]
    show = root / "分级测试剧"
    make_video(show / "Season 1" / "分级测试剧.S01E01.1080p.mkv", duration=1.0)
    make_video(show / "Season 2" / "分级测试剧.S02E01.1080p.mkv", duration=1.0)
    library, result = create_library_via_api(tc, "分级季测试库", "series", root)
    assert result["failed"] == 0
    series = get_item(tc, top_items(tc, library["id"])[0]["id"])
    seasons = {child["seasonNumber"]: child for child in series["children"]}
    season_one = get_item(tc, seasons[1]["id"])
    season_two = get_item(tc, seasons[2]["id"])
    episode_one = season_one["children"][0]["id"]
    episode_two = season_two["children"][0]["id"]

    # Only the season carries an 18+ rating; episodes themselves stay at 0.
    assert tc.patch(f"/api/v1/admin/items/{seasons[1]['id']}", json={"ageRating": 18}).status_code == 200
    guest = create_user_and_login(tc, "season_guest", "season-guest-pass-1")
    headers = guest["headers"]
    assert (
        tc.patch("/api/v1/auth/me", headers=headers, json={"preferences": {"parentalMaxAge": 12}}).status_code
        == 200
    )

    assert tc.get(f"/api/v1/items/{episode_one}", headers=headers).status_code == 404
    assert tc.get(f"/api/v1/items/{seasons[1]['id']}", headers=headers).status_code == 404
    assert tc.get(f"/api/v1/items/{episode_two}", headers=headers).status_code == 200

    # Clicking play on the series skips the blocked season instead of selecting a 404 target.
    decision = tc.post(
        "/api/v1/playback/decide", headers=headers, json={"itemId": series["id"], "capabilities": {}}
    )
    assert decision.status_code == 200, decision.text
    assert decision.json()["itemId"] == episode_two
    # The next-episode hint must not point into the blocked season either.
    first_episode = tc.post(
        "/api/v1/playback/decide", headers=headers, json={"itemId": episode_two, "capabilities": {}}
    ).json()
    assert first_episode.get("next") is None or first_episode["next"]["id"] != episode_one

    # Raising the limit restores access through the inherited season rating.
    tc.patch("/api/v1/auth/me", headers=headers, json={"preferences": {"parentalMaxAge": 18}})
    assert tc.get(f"/api/v1/items/{episode_one}", headers=headers).status_code == 200


def test_collection_editor_cannot_change_public_visibility(admin_client):
    tc = admin_client
    guest = create_user_and_login(tc, "collection_editor", "editor-pass-12345")
    created = tc.post("/api/v1/me/collections", json={"name": "共享权限片单"}).json()["collection"]
    assert (
        tc.post(
            f"/api/v1/me/collections/{created['id']}/collaborators",
            json={"username": "collection_editor"},
        ).status_code
        == 200
    )
    forbidden = tc.patch(
        f"/api/v1/me/collections/{created['id']}",
        headers=guest["headers"],
        json={"isPublic": True},
    )
    assert forbidden.status_code == 403 and forbidden.json()["error"]["code"] == "forbidden"
    assert tc.get(f"/api/v1/me/collections/{created['id']}").json()["collection"]["isPublic"] is False
    # Editors still may rename/describe the collection they collaborate on.
    renamed = tc.patch(
        f"/api/v1/me/collections/{created['id']}",
        headers=guest["headers"],
        json={"name": "协作者改名", "description": "可编辑描述"},
    )
    assert renamed.status_code == 200 and renamed.json()["collection"]["name"] == "协作者改名"
    assert tc.patch(f"/api/v1/me/collections/{created['id']}", json={"isPublic": True}).status_code == 200


def test_auth_cookie_secure_header_and_whitespace_api_key_name(admin_client, tmp_path):
    from solune.config import Settings

    tc = admin_client
    login = tc.post(
        "/api/v1/auth/login",
        headers={"X-Forwarded-Proto": "https, http"},
        json={"username": "admin", "password": "solune-admin-123"},
    )
    assert login.status_code == 200, login.text
    cookies = "; ".join(login.headers.get_list("set-cookie")).lower()
    assert "secure" in cookies
    blank = tc.post("/api/v1/auth/me/api-keys", json={"name": "   "})
    assert blank.status_code == 422 and blank.json()["error"]["code"] == "invalid_name"
    assert Settings(data_dir=tmp_path / "data", base_path=" /solune/ ").base_path == "/solune"
    with pytest.raises(ValueError):
        Settings(data_dir=tmp_path / "data", base_path='/bad"<')
    with pytest.raises(ValueError):
        Settings(data_dir=tmp_path / "data", base_path="/a/../b")


def test_subtitle_access_is_checked_before_bitmap_format_rejection(admin_client, movie_library):
    tc = admin_client
    ctx = tc.app.state.ctx
    item = tc.get(f"/api/v1/items/{movie_library['item']['id']}").json()["item"]
    file_id = item["files"][0]["id"]
    stream_id = tc.portal.call(  # type: ignore[attr-defined]
        _create_stream,
        ctx.sessionmaker,
        {
            "file_id": file_id,
            "idx": 0,
            "kind": "subtitle",
            "codec": "hdmv_pgs_subtitle",
            "format": "pgs",
            "is_external": True,
            "path": "/tmp/bitmap.sup",
            "title": "PGS",
        },
    )
    guest = create_user_and_login(tc, "bitmap_guest", "bitmap-guest-pass-1")
    assert tc.patch(f"/api/v1/admin/items/{item['id']}", json={"ageRating": 18}).status_code == 200
    tc.patch("/api/v1/auth/me", headers=guest["headers"], json={"preferences": {"parentalMaxAge": 12}})
    # Unauthorized viewers must get 404, not a 422 revealing that a bitmap subtitle exists.
    assert tc.get(f"/api/v1/media/subtitles/{stream_id}", headers=guest["headers"]).status_code == 404
    admin = tc.get(f"/api/v1/media/subtitles/{stream_id}")
    assert admin.status_code == 422 and admin.json()["error"]["code"] == "subtitle_unsupported"


def test_ssdp_discovery_socket_failure_returns_empty(monkeypatch, tmp_path):
    from solune.cast import CastService
    from solune.config import Settings

    def broken_socket(*_args: Any, **_kwargs: Any):
        raise OSError("network unavailable")

    fake_socket = SimpleNamespace(
        socket=broken_socket,
        AF_INET=socket.AF_INET,
        SOCK_DGRAM=socket.SOCK_DGRAM,
        IPPROTO_UDP=socket.IPPROTO_UDP,
    )
    monkeypatch.setattr("solune.cast.socket", fake_socket)
    service = CastService(SimpleNamespace(settings=Settings(data_dir=tmp_path / "cast", cast_enabled=True)))
    assert asyncio.run(service.discover(force=True)) == []


# --------------------------------------------------------------------------- #
# Events, party, jobs, plugin runtime and storage guards
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_event_bus_dispatches_handlers_concurrently():
    from solune.events import EventBus

    bus = EventBus()
    slow_started = asyncio.Event()
    release = asyncio.Event()
    fast_done = asyncio.Event()

    async def slow(_payload):
        slow_started.set()
        await release.wait()

    async def fast(_payload):
        fast_done.set()

    bus.subscribe("concurrent.test", slow)
    bus.subscribe("concurrent.test", fast)
    bus.start()
    try:
        bus.publish("concurrent.test", {})
        await asyncio.wait_for(slow_started.wait(), timeout=1.0)
        await asyncio.wait_for(fast_done.wait(), timeout=0.5)
    finally:
        release.set()
        await bus.drain()
        await bus.stop()


@pytest.mark.asyncio
async def test_party_broadcast_does_not_serialize_slow_socket():
    from solune.party import PartyManager

    manager = PartyManager()
    room = manager.create(user_id="host", name="Host", item_id="item-1")
    slow_started = asyncio.Event()
    release = asyncio.Event()
    received: list[str] = []
    fast_done = asyncio.Event()

    class SlowSocket:
        async def send_text(self, _text: str) -> None:
            slow_started.set()
            await release.wait()

    class FastSocket:
        async def send_text(self, text: str) -> None:
            received.append(text)
            fast_done.set()

    manager.attach(room.id, user_id="guest", name="Guest", websocket=FastSocket())
    host = room.members["host"]
    host.websocket = SlowSocket()
    task = asyncio.create_task(manager.broadcast(room, {"type": "chat", "text": "hello"}))
    try:
        await asyncio.wait_for(slow_started.wait(), timeout=1.0)
        await asyncio.wait_for(fast_done.wait(), timeout=0.5)
        assert received
    finally:
        release.set()
        await task


@pytest.mark.asyncio
async def test_job_cancel_wins_when_handler_finishes_normally_and_retry_clears_result(bare_ctx):
    queue = bare_ctx.jobs
    started = asyncio.Event()
    release = asyncio.Event()

    async def ignores_cancel(_payload, progress):
        started.set()
        await release.wait()
        return {"ok": True}

    queue.tasks.register("t.v017.cancel", ignores_cancel)
    await queue.start()
    try:
        job = await queue.submit("t.v017.cancel", {})
        await asyncio.wait_for(started.wait(), timeout=2.0)
        assert await queue.cancel(job.id) is True
        release.set()
        done = await _wait_queue_job(queue, job.id)
        assert done.status == "cancelled" and done.message == "已取消" and done.result == {}

        calls = {"n": 0}

        async def flaky(_payload, progress):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("first attempt")
            return {"recovered": True}

        queue.tasks.register("t.v017.retry", flaky)
        bad = await queue.submit("t.v017.retry", {}, max_attempts=1)
        failed = await _wait_queue_job(queue, bad.id)
        assert failed.status == "failed"
        retried = await queue.retry(bad.id)
        assert retried is not None and retried.result == {} and retried.error is None
        success = await _wait_queue_job(queue, bad.id)
        assert success.status == "succeeded" and success.result == {"recovered": True}
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_plugin_db_references_update_or_and_kv_expiry_cleanup(bare_ctx):
    from solune.models import KvCache
    from solune.plugins.runtime import PluginDB, PluginKV

    db = PluginDB("v017.guard", bare_ctx.sessionmaker)
    await db.execute("CREATE TABLE IF NOT EXISTS {p}notes (id INTEGER PRIMARY KEY, title TEXT)")
    await db.execute("INSERT INTO {p}notes (id, title) VALUES (1, 'old')")
    assert await db.execute("UPDATE OR REPLACE {p}notes SET title = 'new' WHERE id = 1") == 1
    assert await db.fetch_one("SELECT title FROM {p}notes WHERE id = 1") == {"title": "new"}
    assert db._prepare(
        "CREATE TABLE {p}child (id INTEGER PRIMARY KEY, note_id INTEGER REFERENCES {p}notes(id))"
    )
    with pytest.raises(PermissionError):
        db._prepare("CREATE TABLE {p}bad (id INTEGER REFERENCES users(id))")
    with pytest.raises(PermissionError):
        db._prepare("SELECT * FROM {p}notes n JOIN users u ON u.id = n.id")

    kv = PluginKV("v017.kv", bare_ctx.sessionmaker)
    await kv.set("expired", "value", ttl_seconds=-1)
    assert await kv.get("expired", "fallback") == "fallback"
    async with bare_ctx.sessionmaker() as session:
        assert await session.get(KvCache, kv._key("expired")) is None


@pytest.mark.asyncio
async def test_runtime_start_all_surfaces_broken_builtin_plugin_error(bare_ctx, monkeypatch):
    from solune.plugins.runtime import DiscoveredPlugin

    manifest = {
        "plugin": {
            "id": "broken.v017",
            "name": "Broken builtin",
            "version": "0.1.0",
            "solune_api": ">=1.0,<2.0",
        },
        "capabilities": [],
    }
    discovered = DiscoveredPlugin(
        manifest=manifest,
        source="builtin",
        entry="broken-v017",
        path=None,
        obj=None,
        error="import failed: boom",
    )
    monkeypatch.setattr(bare_ctx.runtime, "discover", lambda: {"broken.v017": discovered})
    await bare_ctx.runtime.start_all(None)
    state = bare_ctx.runtime.states["broken.v017"]
    assert state.status == "error" and "import failed" in (state.error or "")
    listed = await bare_ctx.runtime.list_plugins()
    entry = next(item for item in listed if item["id"] == "broken.v017")
    assert entry["status"] == "error" and "import failed" in (entry["error"] or "")


# --------------------------------------------------------------------------- #
# Scanner, metadata, subtitles and search
# --------------------------------------------------------------------------- #


def test_scan_refreshes_changed_image_dimensions_and_video_duration(
    admin_client, movie_library, ffmpeg_available
):
    tc = admin_client
    root = tc.tmp_path / "refresh-photos"  # type: ignore[attr-defined]
    photo = root / "相册" / "01.jpg"
    make_image(photo, size=(80, 60), color=(10, 20, 30))
    library, result = create_library_via_api(tc, "图片刷新库", "photo", root)
    assert result["failed"] == 0
    album = get_item(tc, top_items(tc, library["id"])[0]["id"])
    image_id = album["children"][0]["id"]
    assert get_item(tc, image_id)["extra"]["width"] == 80
    make_image(photo, size=(140, 90), color=(200, 100, 40))
    stat = photo.stat()
    os.utime(photo, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))
    scan = tc.post(f"/api/v1/admin/libraries/{library['id']}/scan", json={}).json()
    assert wait_job(tc, scan["jobId"])["status"] == "succeeded"
    refreshed = get_item(tc, image_id)
    assert refreshed["extra"]["width"] == 140 and refreshed["extra"]["height"] == 90
    assert len(get_item(tc, album["id"])["children"]) == 1

    if not ffmpeg_available:
        return
    movie = movie_library["item"]
    video = movie_library["folder"] / "测试电影.2024.1080p.mp4"
    initial_duration = get_item(tc, movie["id"])["durationMs"]
    assert initial_duration > 0
    make_video(video, duration=3.0)
    stat = video.stat()
    os.utime(video, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000_000))
    scan = tc.post(f"/api/v1/admin/libraries/{movie_library['library']['id']}/scan", json={}).json()
    assert wait_job(tc, scan["jobId"])["status"] == "succeeded"
    updated = get_item(tc, movie["id"])
    assert updated["durationMs"] >= 2500
    assert len(updated["files"]) == 1


def test_scan_music_multidisc_album_artist_and_order(admin_client, ffmpeg_available):
    tc = admin_client
    if not ffmpeg_available:
        pytest.skip("ffmpeg is required")
    from mutagen.id3 import ID3, TPE2, TPOS

    root = tc.tmp_path / "multidisc-music"  # type: ignore[attr-defined]
    first = root / "群星" / "精选集" / "Disc 1" / "01 第一首.mp3"
    second = root / "群星" / "精选集" / "Disc 2" / "01 第二首.mp3"
    make_mp3(first, title="第一首", artist="歌手甲", album="精选集", track=1)
    make_mp3(second, title="第二首", artist="歌手乙", album="精选集", track=1)
    for path, disc in ((first, "1/2"), (second, "2/2")):
        tags = ID3(str(path))
        tags.add(TPE2(encoding=3, text="群星"))
        tags.add(TPOS(encoding=3, text=disc))
        tags.save(str(path))

    from solune.probe import read_audio_tags

    tags = read_audio_tags(first)
    assert tags["album_artist"] == "群星" and tags["disc"] == 1

    library, result = create_library_via_api(tc, "多碟音乐库", "music", root)
    assert result["failed"] == 0
    albums = top_items(tc, library["id"])
    assert len(albums) == 1 and albums[0]["title"] == "精选集"
    album = get_item(tc, albums[0]["id"])
    assert album["extra"]["artist"] == "群星"
    assert [track["title"] for track in album["children"]] == ["第一首", "第二首"]
    assert [track["extra"]["disc"] for track in album["children"]] == [1, 2]


@pytest.mark.asyncio
async def test_search_ascii_multiword_like_fallback(bare_ctx):
    from solune.models import MediaItem
    from solune.search import SearchService

    async with bare_ctx.sessionmaker() as session:
        item = MediaItem(kind="movie", title="Hello World", sort_title="hello world", status="ready")
        session.add(item)
        await session.commit()
        await session.refresh(item)
    async with bare_ctx.sessionmaker() as session:
        ids = await SearchService().search_ids(session, "hello   world")
        assert item.id in ids


def test_nfo_thumb_urls_for_poster_and_episode_still(tmp_path):
    from solune_metadata_nfo import NfoProvider, parse_nfo

    parsed = parse_nfo("<movie><title>封面电影</title><thumb>https://img.test/poster.jpg</thumb></movie>")
    assert parsed["thumb"] == "https://img.test/poster.jpg"

    movie_dir = tmp_path / "封面电影 (2024)"
    movie_dir.mkdir()
    movie_video = movie_dir / "封面电影.2024.mp4"
    movie_video.write_bytes(b"x")
    (movie_dir / "movie.nfo").write_text(
        "<movie><title>封面电影</title><thumb>https://img.test/poster.jpg</thumb></movie>",
        encoding="utf-8",
    )
    provider = NfoProvider(None)  # type: ignore[arg-type]
    query = MetadataQuery(
        title="封面电影", kind="movie", extra={"_files": [str(movie_video)], "_dirs": [str(movie_dir)]}
    )
    movie_candidate = asyncio.run(provider.search(query))[0]
    movie_result = asyncio.run(provider.fetch(movie_candidate))
    assert movie_result is not None
    assert movie_result.poster_data is None and movie_result.poster_url == "https://img.test/poster.jpg"

    show_dir = tmp_path / "剧集"
    season_dir = show_dir / "Season 1"
    season_dir.mkdir(parents=True)
    episode_video = season_dir / "剧集.S01E01.mkv"
    episode_video.write_bytes(b"x")
    (show_dir / "tvshow.nfo").write_text("<tvshow><title>剧集</title></tvshow>", encoding="utf-8")
    (season_dir / "剧集.S01E01.nfo").write_text(
        "<episodedetails><title>第一集</title><season>1</season><episode>1</episode>"
        "<thumb>https://img.test/still.jpg</thumb></episodedetails>",
        encoding="utf-8",
    )
    tv_query = MetadataQuery(
        title="剧集", kind="series", extra={"_files": [str(episode_video)], "_dirs": [str(season_dir)]}
    )
    tv_candidate = asyncio.run(provider.search(tv_query))[0]
    tv_result = asyncio.run(provider.fetch(tv_candidate))
    assert tv_result is not None and len(tv_result.episodes) == 1
    assert tv_result.episodes[0].title == "第一集"
    assert tv_result.episodes[0].still_url == "https://img.test/still.jpg"


def test_metadata_enrich_falls_back_to_lower_provider_and_prefers_nfo_rating(admin_client, movie_library):
    tc = admin_client
    ctx = tc.app.state.ctx
    item_id = movie_library["item"]["id"]

    class FailingProvider:
        name = "failing"

        async def search(self, query: MetadataQuery):
            return [MetadataCandidate(provider="failing", external_id="f1", title="测试电影", year=2024)]

        async def fetch(self, candidate: MetadataCandidate):
            raise RuntimeError("primary provider fetch failed")

    class WorkingProvider:
        name = "working"

        async def search(self, query: MetadataQuery):
            return [MetadataCandidate(provider="working", external_id="w1", title="测试电影", year=2024)]

        async def fetch(self, candidate: MetadataCandidate):
            return MetadataResult(
                provider="working",
                external_id="w1",
                title="测试电影",
                year=2024,
                overview="来自备用源",
                ratings={"nfo": 7.2, "tmdb": 8.6},
            )

    from solune.plugins.registry import Registration

    failing = Registration(
        point="metadata.provider",
        name="failing",
        impl=FailingProvider(),
        meta={"kinds": ["movie", "series"], "languages": ["*"]},
        plugin_id="test.v017.fail",
        priority=95,
    )
    working = Registration(
        point="metadata.provider",
        name="working",
        impl=WorkingProvider(),
        meta={"kinds": ["movie", "series"], "languages": ["*"]},
        plugin_id="test.v017.work",
        priority=80,
    )
    tc.portal.call(_add_registration, ctx, failing)  # type: ignore[attr-defined]
    tc.portal.call(_add_registration, ctx, working)  # type: ignore[attr-defined]
    try:
        response = tc.post(f"/api/v1/admin/items/{item_id}/enrich")
        assert response.status_code == 200, response.text
        assert response.json()["outcome"] == "applied"
        detail = get_item(tc, item_id)
        assert detail["overview"] == "来自备用源"
        assert detail["ratings"] == {"nfo": 7.2, "tmdb": 8.6}
        assert detail["rating"] == 7.2  # NFO has the highest rating priority
        assert detail["externalIds"]["working"] == "w1"
    finally:
        tc.portal.call(_remove_plugin, ctx, "test.v017.fail")  # type: ignore[attr-defined]
        tc.portal.call(_remove_plugin, ctx, "test.v017.work")  # type: ignore[attr-defined]


def test_scan_series_year_distinguishes_same_title_remakes(admin_client, ffmpeg_available):
    tc = admin_client
    if not ffmpeg_available:
        pytest.skip("ffmpeg is required")
    root = tc.tmp_path / "remake-series"  # type: ignore[attr-defined]
    make_video(root / "Show (2020)" / "Show.S01E01.1080p.mkv", duration=1.0)
    make_video(root / "Show (2024)" / "Show.S01E01.1080p.mkv", duration=1.0)
    library, result = create_library_via_api(tc, "翻拍剧集库", "series", root)
    assert result["failed"] == 0
    tops = top_items(tc, library["id"])
    assert len(tops) == 2
    assert {entry["year"] for entry in tops} == {2020, 2024}
    assert all(entry["title"] == "Show" for entry in tops)


def test_translation_cache_invalidates_when_subtitle_content_changes(admin_client, movie_library):
    tc = admin_client
    ctx = tc.app.state.ctx
    item = tc.get(f"/api/v1/items/{movie_library['item']['id']}").json()["item"]
    file_id = item["files"][0]["id"]
    subtitle = tc.tmp_path / "translated.srt"  # type: ignore[attr-defined]
    subtitle.write_text("1\n00:00:00,100 --> 00:00:01,300\n你好\n", encoding="utf-8")
    stream_id = tc.portal.call(  # type: ignore[attr-defined]
        _create_stream,
        ctx.sessionmaker,
        {
            "file_id": file_id,
            "idx": 0,
            "kind": "subtitle",
            "codec": "srt",
            "format": "srt",
            "is_external": True,
            "path": str(subtitle),
            "language": "zh-Hans",
            "title": "外挂字幕",
        },
    )
    calls = {"n": 0}

    class Translator:
        async def translate_vtt(self, _vtt: str, language: str) -> str:
            calls["n"] += 1
            return f"WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nT{calls['n']}-{language}\n"

    from solune.plugins.registry import Registration

    registration = Registration(
        point="subtitle.processor",
        name="fake-translate",
        impl=Translator(),
        meta={},
        plugin_id="test.v017.translate",
        priority=90,
    )
    tc.portal.call(_add_registration, ctx, registration)  # type: ignore[attr-defined]
    try:
        first = tc.post(
            f"/api/v1/media/subtitles/{stream_id}/translate", json={"targetLanguage": "en"}
        ).json()
        assert first["provider"] == "fake-translate" and first["cached"] is False
        assert "T1-en" in first["vtt"] and calls["n"] == 1
        second = tc.post(
            f"/api/v1/media/subtitles/{stream_id}/translate", json={"targetLanguage": "en"}
        ).json()
        assert second["provider"] == "cache" and second["cached"] is True and calls["n"] == 1

        subtitle.write_text("1\n00:00:00,100 --> 00:00:01,300\n更新字幕\n", encoding="utf-8")
        stat = subtitle.stat()
        os.utime(subtitle, ns=(stat.st_atime_ns, stat.st_mtime_ns + 3_000_000_000))
        third = tc.post(
            f"/api/v1/media/subtitles/{stream_id}/translate", json={"targetLanguage": "en"}
        ).json()
        assert third["provider"] == "fake-translate" and third["cached"] is False
        assert "T2-en" in third["vtt"] and calls["n"] == 2
        cached_files = list(
            (ctx.settings.cache_dir / "subtitles" / "translated").glob(f"{stream_id}_en_*.vtt")
        )
        assert len(cached_files) == 1
    finally:
        tc.portal.call(_remove_plugin, ctx, "test.v017.translate")  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- #
# Built-in plugin unit hardening
# --------------------------------------------------------------------------- #


def test_tmdb_fetch_cache_and_config_whitespace_stripping():
    from solune_metadata_tmdb import TmdbProvider

    def handler(url: str, kwargs: dict[str, Any]):
        assert url.startswith("https://tmdb.test/movie/5")
        return FakeResponse({"id": 5, "title": "缓存电影", "release_date": "2024-01-01"})

    ctx = fake_ctx({"api_key": "k", "base_url": "  https://tmdb.test/  "}, handler)
    provider = TmdbProvider(ctx)
    candidate = MetadataCandidate(external_id="5", payload={"media_type": "movie"})
    first = asyncio.run(provider.fetch(candidate))
    second = asyncio.run(provider.fetch(candidate))
    assert first is not None and second is not None
    assert first.title == "缓存电影" and second.title == "缓存电影"
    assert len(ctx.http.calls) == 1


def test_ai_normalization_and_assrt_result_index_fallback():
    from solune_ai_openai import normalize_interpretation
    from solune_subtitles_assrt import AssrtProvider

    normalized = normalize_interpretation(
        {
            "keywords": ["科幻", "科幻", " ", "太空"],
            "kinds": ["movie", "movie", "bad"],
            "genres": ["冒险", "冒险"],
            "explanation": "说" * 700,
        }
    )
    assert normalized["keywords"] == ["科幻", "太空"]
    assert normalized["kinds"] == ["movie"] and normalized["genres"] == ["冒险"]
    assert len(normalized["explanation"]) == 500

    def handler(url: str, kwargs: dict[str, Any]):
        if url.endswith("/sub/detail"):
            return FakeResponse(
                {
                    "sub": {
                        "subs": [
                            {
                                "id": 9,
                                "filelist": [
                                    {"url": "https://assrt.test/a.srt", "f": "a.srt"},
                                    {"url": "https://assrt.test/b.srt", "f": "b.srt"},
                                ],
                            }
                        ]
                    }
                }
            )
        if url.endswith("/b.srt"):
            return FakeResponse(content=b"B-SUBTITLE")
        return FakeResponse(status_code=404, content=b"")

    provider = AssrtProvider(
        fake_ctx({"enabled": True, "token": "t", "base_url": " https://assrt.test/v1 "}, handler)
    )
    downloaded = asyncio.run(provider.download("9:1", {}))
    assert downloaded["filename"] == "b.srt" and downloaded["content"] == b"B-SUBTITLE"
