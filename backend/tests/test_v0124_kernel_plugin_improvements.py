"""v0.1.25 batching, concurrency and state-consistency regression tests."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import make_image, make_video, top_items, wait_job
from sqlalchemy import event, text

from solune.kinds import kind_for_library
from solune.models import (
    Library,
    MediaFile,
    MediaItem,
    PlaybackSession,
    Subscription,
    User,
    new_id,
)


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


# --------------------------------------------------------------------------- #
# Storage plugins
# --------------------------------------------------------------------------- #


def test_cloud115_duplicate_page_fails_closed() -> None:
    from solune_storage_cloud import Cloud115Adapter

    class Response:
        status_code = 200

        def __init__(self, payload: dict[str, Any]) -> None:
            self.payload = payload

        def json(self) -> dict[str, Any]:
            return self.payload

    full_page = [{"fid": f"f{index}", "n": f"file-{index}.mp4", "s": 1} for index in range(1000)]

    class Client:
        def __init__(self) -> None:
            self.calls = 0

        def get(self, _url: str, **_kwargs: Any) -> Response:
            self.calls += 1
            # Every page returns the same full page: provider ignored offset and repeated page 1.
            return Response({"state": True, "data": {"list": full_page}})

    client = Client()
    adapter = Cloud115Adapter({"cookie": "c=1", "base_url": "https://115.test"}, client=client)
    with pytest.raises(RuntimeError, match="115 目录分页重复"):
        adapter._list_folder("0")
    assert client.calls == 2

    class EmptyClient:
        def __init__(self) -> None:
            self.calls = 0

        def get(self, _url: str, **_kwargs: Any) -> Response:
            self.calls += 1
            if self.calls == 1:
                return Response({"state": True, "data": {"list": [{"fid": "f1", "n": "a.mp4", "s": 1}]}})
            return Response({"state": True, "data": {"list": []}})

    empty_client = EmptyClient()
    normal = Cloud115Adapter({"cookie": "c=1", "base_url": "https://115.test"}, client=empty_client)
    assert [row["fid"] for row in normal._list_folder("0")] == ["f1"]
    assert empty_client.calls == 2


def test_webdav_propfind_streams_bounded_responses(tmp_path: Path) -> None:
    import httpx
    from solune_storage_webdav import MAX_PROPFIND_BYTES, WebdavBackend

    xml = """<?xml version="1.0"?>
<d:multistatus xmlns:d="DAV:">
  <d:response><d:href>/dav/root/</d:href><d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop></d:propstat></d:response>
  <d:response><d:href>/dav/root/Movies/</d:href><d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop></d:propstat></d:response>
</d:multistatus>"""
    movie_xml = """<?xml version="1.0"?>
<d:multistatus xmlns:d="DAV:">
  <d:response><d:href>/dav/root/Movies/a.mp4</d:href><d:propstat><d:prop><d:resourcetype/><d:getcontentlength>4</d:getcontentlength></d:prop></d:propstat></d:response>
</d:multistatus>"""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.headers.get("Depth") == "0":
            return httpx.Response(207, content=b"")
        if str(request.url).startswith("https://dav.test/dav/root/Movies"):
            return httpx.Response(207, content=movie_xml.encode())
        return httpx.Response(207, content=xml.encode())

    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        backend = WebdavBackend(
            {"url": "https://dav.test/dav/root"}, cache_root=tmp_path / "dav", client=client
        )
        assert backend.remote_exists("/") is True
        files = backend.list_remote("/")
        assert [entry.rel_path for entry in files] == ["Movies/a.mp4"]
    finally:
        client.close()
    assert "https://dav.test/dav/root/" in seen

    class CountingStream(httpx.SyncByteStream):
        def __init__(self, chunks: int, size: int) -> None:
            self.chunks = chunks
            self.size = size
            self.yielded = 0

        def __iter__(self):
            for _ in range(self.chunks):
                self.yielded += 1
                yield b"x" * self.size

        def close(self) -> None:
            return None

    declared_stream = CountingStream(20, 1024 * 1024)

    def declared_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            207,
            headers={"Content-Length": str(MAX_PROPFIND_BYTES + 1)},
            stream=declared_stream,
        )

    declared_client = httpx.Client(transport=httpx.MockTransport(declared_handler))
    try:
        backend = WebdavBackend(
            {"url": "https://dav.test/dav/root"}, cache_root=tmp_path / "dav2", client=declared_client
        )
        with pytest.raises(RuntimeError, match="8 MiB"):
            backend.list_remote("/")
    finally:
        declared_client.close()
    assert declared_stream.yielded == 0

    chunk_stream = CountingStream(20, 1024 * 1024)
    streams: list[CountingStream] = []

    def chunk_handler(_request: httpx.Request) -> httpx.Response:
        streams.append(chunk_stream)
        return httpx.Response(207, stream=chunk_stream)

    chunk_client = httpx.Client(transport=httpx.MockTransport(chunk_handler))
    try:
        backend = WebdavBackend(
            {"url": "https://dav.test/dav/root"}, cache_root=tmp_path / "dav3", client=chunk_client
        )
        with pytest.raises(RuntimeError, match="8 MiB"):
            backend.list_remote("/")
    finally:
        chunk_client.close()
    assert streams and streams[0].yielded <= 9


# --------------------------------------------------------------------------- #
# Plugins: AI translation / TMDB / intro detection
# --------------------------------------------------------------------------- #


def test_ai_translate_runs_chunks_concurrently_and_splits_large_blocks(monkeypatch) -> None:
    import solune_ai_openai as ai_module
    from solune_ai_openai import AiProvider, split_vtt_chunks

    long_line = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n" + ("字" * 3000) + "\n"
    chunks = split_vtt_chunks(long_line, max_chars=400)
    assert len(chunks) > 1
    assert all(len(chunk) <= 400 for chunk in chunks)
    assert all(chunk.startswith("WEBVTT") for chunk in chunks)
    assert any("字" in chunk for chunk in chunks)
    giant = split_vtt_chunks("WEBVTT\n\n" + "a" * 50_000, max_chars=2000)
    assert len(giant) >= 25
    assert all(len(chunk) <= 2000 for chunk in giant)

    provider = AiProvider(SimpleNamespace(config={"api_key": "k", "base_url": "https://ai.test/v1"}))
    active = 0
    max_active = 0
    seen_chunks: list[str] = []

    async def fake_chat(messages: list[dict[str, str]]) -> str:
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        content = messages[-1]["content"]
        seen_chunks.append(content)
        await asyncio.sleep(0.05)
        active -= 1
        body = content.split("\n\n", 1)[-1]
        return "WEBVTT\n\n" + body.replace("你好", "Hello")

    monkeypatch.setattr(ai_module, "MAX_CHUNK_CHARS", 90)
    monkeypatch.setattr(provider, "_chat", fake_chat)
    vtt = "WEBVTT\n\n" + "".join(
        f"00:00:0{index}.000 --> 00:00:0{index}.900\n你好{index}\n\n" for index in range(1, 7)
    )
    result = asyncio.run(provider.translate_vtt(vtt, "en"))
    assert result is not None and result.count("WEBVTT") == 1
    assert all(f"Hello{index}" in result for index in range(1, 7))
    assert 2 <= max_active <= 3
    assert len(seen_chunks) >= 3


def test_tmdb_multi_season_fetch_is_concurrent_and_ordered() -> None:
    from solune_metadata_tmdb import TmdbProvider

    from solune_plugin_sdk import MetadataCandidate

    class Kv:
        async def get(self, _key: str, default: Any = None) -> Any:
            return default

        async def set(self, *_args: Any, **_kwargs: Any) -> None:
            return None

    provider = TmdbProvider(
        SimpleNamespace(
            config={"api_key": "k"},
            kv=Kv(),
            http=SimpleNamespace(),
            logger=SimpleNamespace(warning=lambda *a, **k: None),
        )
    )
    active = 0
    max_active = 0
    requested: list[str] = []

    async def fake_cached_get(key: str, path: str, params: dict[str, Any]) -> Any:
        nonlocal active, max_active
        if "/season/" in path:
            active += 1
            max_active = max(max_active, active)
            requested.append(path)
            await asyncio.sleep(0.04)
            active -= 1
            number = int(path.rsplit("/", 1)[-1])
            return {
                "episodes": [
                    {"episode_number": 1, "name": f"S{number}E1"},
                    {"episode_number": 2, "name": f"S{number}E2"},
                ]
            }
        return {
            "id": 9,
            "name": "多季剧",
            "seasons": [{"season_number": number, "name": f"第 {number} 季"} for number in range(1, 5)],
            "genres": [],
            "vote_average": 0,
        }

    provider._cached_get = fake_cached_get  # type: ignore[method-assign]
    result = asyncio.run(
        provider.fetch(MetadataCandidate(provider="tmdb", external_id="9", payload={"media_type": "tv"}))
    )
    assert result is not None
    assert max_active >= 2
    assert len(requested) == 4
    assert [(episode.season_number, episode.episode_number) for episode in result.episodes] == [
        (1, 1),
        (1, 2),
        (2, 1),
        (2, 2),
        (3, 1),
        (3, 2),
        (4, 1),
        (4, 2),
    ]


def test_intro_detection_skips_extraction_with_chapters_and_parallelizes_frames(monkeypatch, tmp_path):
    from solune import intro_detect
    from solune.intro_detect import IntroDetectionService, Segment

    service = IntroDetectionService(
        SimpleNamespace(settings=SimpleNamespace(ffprobe="ffprobe", ffmpeg="ffmpeg"))
    )
    sources = [
        ("e1", "/fake/1.mp4", 10_000),
        ("e2", "/fake/2.mp4", 10_000),
        ("e3", "/fake/3.mp4", 10_000),
        ("e4", "/fake/4.mp4", 10_000),
    ]

    async def fake_sources(_session: Any, _item: Any) -> list[tuple[str, str, int]]:
        return list(sources)

    service._episode_sources = fake_sources  # type: ignore[method-assign]

    async def fake_chapters(*_args: Any, **_kwargs: Any) -> dict[str, Segment]:
        return {
            "intro": Segment(start_ms=1000, end_ms=5000, source="chapters", confidence=1.0),
            "outro": Segment(start_ms=8000, end_ms=9900, source="chapters", confidence=1.0),
        }

    extract_calls: list[str] = []

    async def fail_extract(*_args: Any, **_kwargs: Any) -> list[list[float]]:
        extract_calls.append("called")
        return [[1.0] + [0.0] * 7 for _ in range(6)]

    monkeypatch.setattr(intro_detect, "probe_chapters", fake_chapters)
    monkeypatch.setattr(intro_detect, "extract_frames", fail_extract)
    result = asyncio.run(service.detect(None, MediaItem(kind="series", title="x")))  # type: ignore[arg-type]
    assert result.intro is not None and result.intro.source == "chapters"
    assert result.outro is not None and result.outro.source == "chapters"
    assert extract_calls == []

    async def no_chapters(*_args: Any, **_kwargs: Any) -> dict[str, Segment]:
        return {}

    active = 0
    max_active = 0
    frame_calls: list[tuple[str, float]] = []

    async def slow_extract(_ffmpeg: str, source: str, **kwargs: Any) -> list[list[float]]:
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        frame_calls.append((source, float(kwargs["start_seconds"])))
        await asyncio.sleep(0.03)
        active -= 1
        return [[1.0] + [0.0] * 7 for _ in range(6)]

    monkeypatch.setattr(intro_detect, "probe_chapters", no_chapters)
    monkeypatch.setattr(intro_detect, "extract_frames", slow_extract)
    result = asyncio.run(service.detect(None, MediaItem(kind="series", title="x")))  # type: ignore[arg-type]
    assert len(frame_calls) == 8
    assert max_active >= 2
    assert result.intro is not None and result.outro is not None


# --------------------------------------------------------------------------- #
# Scanner / search / admin batching
# --------------------------------------------------------------------------- #


def test_scanner_indexes_new_series_and_episodes_once(admin_client, ffmpeg_available, monkeypatch):
    if not ffmpeg_available:
        pytest.skip("ffmpeg is required")
    tc = admin_client
    ctx = tc.app.state.ctx
    root = tc.tmp_path / "dedupe-series"  # type: ignore[attr-defined]
    season = root / "去重剧场" / "Season 1"
    season.mkdir(parents=True)
    make_video(season / "去重剧场.S01E01.1080p.mp4", duration=1.0)
    make_video(season / "去重剧场.S01E02.1080p.mp4", duration=1.0)
    created = tc.post(
        "/api/v1/admin/libraries",
        json={"name": "去重剧集库", "kind": "series", "paths": [{"rootPath": str(root)}]},
    )
    assert created.status_code == 200, created.text
    library_id = created.json()["library"]["id"]
    indexed: list[str] = []
    original_index = ctx.search.index_item

    async def counting_index(session, item, extra_text: str = "") -> None:
        indexed.append(item.id)
        await original_index(session, item, extra_text=extra_text)

    monkeypatch.setattr(ctx.search, "index_item", counting_index)
    scan = tc.post(f"/api/v1/admin/libraries/{library_id}/scan", json={"full": False})
    assert scan.status_code == 200, scan.text
    job = wait_job(tc, scan.json()["jobId"])
    assert job["status"] == "succeeded", job

    series_id = top_items(tc, library_id)[0]["id"]
    detail = tc.get(f"/api/v1/items/{series_id}").json()["item"]
    season_item = tc.get(f"/api/v1/items/{detail['children'][0]['id']}").json()["item"]
    episode_ids = [episode["id"] for episode in season_item["children"]]
    assert len(episode_ids) == 2
    assert indexed.count(series_id) == 1
    for episode_id in episode_ids:
        assert indexed.count(episode_id) == 1
    assert len(indexed) == 3
    hits = tc.get("/api/v1/search", params={"q": "去重剧场"}).json()["items"]
    assert any(entry["id"] == series_id for entry in hits)


def test_scanner_watch_events_batch_queries_and_filter_access(admin_client) -> None:
    tc = admin_client
    ctx = tc.app.state.ctx

    async def run() -> None:
        async with ctx.sessionmaker() as session:
            library = Library(
                id=new_id(), name="追更库", kind="series", visibility="public", allowed_user_ids=[]
            )
            series = MediaItem(
                id=new_id(),
                library_id=library.id,
                kind="series",
                title="追更剧",
                status="ready",
                age_rating=18,
            )
            session.add_all([library, series])
            await session.flush()
            active = User(
                id=new_id(),
                username="active-sub",
                display_name="活跃订阅者",
                password_hash="x",
                role="user",
                preferences={},
                disabled=False,
            )
            child = User(
                id=new_id(),
                username="child-sub",
                display_name="儿童订阅者",
                password_hash="x",
                role="user",
                preferences={"parentalMaxAge": 12},
                disabled=False,
            )
            admin = User(
                id=new_id(),
                username="admin-sub",
                display_name="管理员订阅者",
                password_hash="x",
                role="admin",
                preferences={},
                disabled=False,
            )
            disabled = User(
                id=new_id(),
                username="disabled-sub",
                display_name="禁用订阅者",
                password_hash="x",
                role="user",
                preferences={},
                disabled=True,
            )
            session.add_all([active, child, admin, disabled])
            await session.flush()
            for user_row in (active, child, admin, disabled):
                session.add(Subscription(user_id=user_row.id, series_id=series.id))
            await session.commit()
            library_id = library.id
            series_id = series.id
            active_id, child_id, admin_id = active.id, child.id, admin.id

        async def add_episodes(count: int) -> None:
            async with ctx.sessionmaker() as session:
                for index in range(count):
                    session.add(
                        MediaItem(
                            id=new_id(),
                            library_id=library_id,
                            series_id=series_id,
                            kind="series.episode",
                            season_number=1,
                            episode_number=100 + index,
                            title=f"第 {100 + index} 集",
                            status="ready",
                        )
                    )
                await session.commit()

        await add_episodes(1)

        async def measure() -> tuple[int, list[dict[str, Any]]]:
            async with ctx.sessionmaker() as session:
                with QueryCounter(ctx.engine) as counter:
                    events = await ctx.scanner._collect_watch_events(session, library_id, set())
                return counter.count, events

        baseline, baseline_events = await measure()
        assert len(baseline_events) == 1
        assert active_id in baseline_events[0]["userIds"]
        assert admin_id in baseline_events[0]["userIds"]
        assert child_id not in baseline_events[0]["userIds"]
        await add_episodes(5)
        expanded, expanded_events = await measure()
        assert len(expanded_events) == 6
        assert expanded == baseline
        assert all(set(event["userIds"]) == {active_id, admin_id} for event in expanded_events)

    tc.portal.call(run)


def test_scanner_container_counts_batch_photo_cover_validation(admin_client) -> None:
    tc = admin_client
    ctx = tc.app.state.ctx
    spec = kind_for_library(ctx.registry, "photo")
    assert spec is not None and spec.structure == "photo_album"

    async def seed(count: int) -> tuple[str, list[str]]:
        async with ctx.sessionmaker() as session:
            library = Library(
                id=new_id(), name="照片批量库", kind="photo", visibility="public", allowed_user_ids=[]
            )
            session.add(library)
            await session.flush()
            album_ids: list[str] = []
            for index in range(count):
                album = MediaItem(
                    id=new_id(),
                    library_id=library.id,
                    kind=spec.kind,
                    title=f"相册 {index}",
                    status="ready",
                    extra={"photoCount": 1},
                )
                session.add(album)
                await session.flush()
                image = MediaItem(
                    id=new_id(),
                    library_id=library.id,
                    parent_id=album.id,
                    series_id=album.id,
                    kind="photo.image",
                    title=f"照片 {index}",
                    status="ready",
                )
                session.add(image)
                await session.flush()
                media_file = MediaFile(
                    id=new_id(),
                    item_id=image.id,
                    storage_id="local",
                    root_path="/photos",
                    rel_path=f"album-{library.id}-{index}.jpg",
                    size=10,
                    mtime=1.0,
                )
                session.add(media_file)
                await session.flush()
                album.poster = f"file:{media_file.id}"
                album.backdrop = album.poster
                album_ids.append(album.id)
            await session.commit()
            return library.id, album_ids

    async def sync_count(library_id: str) -> int:
        async with ctx.sessionmaker() as session:
            with QueryCounter(ctx.engine) as counter:
                await ctx.scanner._sync_container_counts(session, library_id, spec)
                await session.commit()
            return counter.count

    async def run() -> None:
        lib_one, _albums_one = await seed(1)
        one_query = await sync_count(lib_one)
        lib_many, _albums_many = await seed(4)
        many_query = await sync_count(lib_many)
        assert many_query == one_query

        # Stale file: cover points at a missing file and counts/legacy keys are outdated.
        async with ctx.sessionmaker() as session:
            library = Library(
                id=new_id(), name="失效封面库", kind="photo", visibility="public", allowed_user_ids=[]
            )
            album = MediaItem(
                id=new_id(),
                library_id=library.id,
                kind=spec.kind,
                title="失效封面",
                status="ready",
                poster="file:missing-file",
                backdrop="file:missing-file",
                extra={"photoCount": 99, "photo_count": 5},
            )
            session.add(library)
            await session.flush()
            album.library_id = library.id
            session.add(album)
            await session.flush()
            image = MediaItem(
                id=new_id(),
                library_id=library.id,
                parent_id=album.id,
                series_id=album.id,
                kind="photo.image",
                title="剩余照片",
                status="ready",
            )
            session.add(image)
            await session.flush()
            media_file = MediaFile(
                id=new_id(),
                item_id=image.id,
                storage_id="local",
                root_path="/photos",
                rel_path=f"stale-{library.id}.jpg",
                size=10,
                mtime=1.0,
            )
            session.add(media_file)
            await session.commit()
            await ctx.scanner._sync_container_counts(session, library.id, spec)
            await session.commit()
            assert album.poster == f"file:{media_file.id}"
            assert album.backdrop == album.poster
            assert album.extra == {"photoCount": 1}

    tc.portal.call(run)


def test_admin_delete_library_bulk_removes_fts_rows(admin_client) -> None:
    tc = admin_client
    ctx = tc.app.state.ctx
    item_count = 20

    async def seed() -> str:
        async with ctx.sessionmaker() as session:
            library = Library(
                id=new_id(), name="待删库", kind="movie", visibility="public", allowed_user_ids=[]
            )
            session.add(library)
            await session.flush()
            for index in range(item_count):
                item = MediaItem(
                    id=new_id(),
                    library_id=library.id,
                    kind="movie",
                    title=f"待删除电影 {index}",
                    status="ready",
                )
                session.add(item)
                await session.flush()
                await ctx.search.index_item(session, item)
            await session.commit()
            return library.id

    library_id = tc.portal.call(seed)
    with QueryCounter(ctx.engine) as counter:
        response = tc.delete(f"/api/v1/admin/libraries/{library_id}")
    assert response.status_code == 200, response.text
    # Old implementation issued two DELETEs per item (40+); bulk delete stays bounded.
    assert counter.count < item_count

    async def check_fts() -> tuple[int, int]:
        async with ctx.sessionmaker() as session:
            fts = int((await session.execute(text("SELECT COUNT(*) FROM media_fts"))).scalar_one())
            fts_py = int((await session.execute(text("SELECT COUNT(*) FROM media_fts_py"))).scalar_one())
            return fts, fts_py

    assert tc.portal.call(check_fts) == (0, 0)


def test_admin_overview_caches_ffmpeg_probe(admin_client, monkeypatch) -> None:
    tc = admin_client
    ctx = tc.app.state.ctx
    import solune.probe as probe_module

    calls = {"count": 0}

    async def fake_probe(_settings: Any) -> bool:
        calls["count"] += 1
        return True

    monkeypatch.setattr(probe_module, "ffmpeg_available", fake_probe)
    ctx._ffmpeg_status = None
    first = tc.get("/api/v1/admin/overview")
    second = tc.get("/api/v1/admin/overview")
    system = tc.get("/api/v1/admin/system")
    assert first.status_code == second.status_code == system.status_code == 200
    assert first.json()["system"]["ffmpeg"] is True
    assert system.json()["ffmpeg"] is True
    assert calls["count"] == 1
    # Non-cached payload fields remain intact after scalar aggregation.
    stats = first.json()["stats"]
    assert stats["users"] == 1 and stats["libraries"] == 0 and stats["items"] == 0
    assert stats["files"] == 0 and stats["totalSize"] == 0 and stats["missingFiles"] == 0
    assert stats["reviewPending"] == 0 and stats["activeJobs"] == 0


# --------------------------------------------------------------------------- #
# Auth / party / danmaku / images
# --------------------------------------------------------------------------- #


def test_change_password_stops_active_playback_sessions(admin_client) -> None:
    tc = admin_client
    ctx = tc.app.state.ctx
    admin_id = tc.get("/api/v1/auth/me").json()["user"]["id"]

    async def seed() -> str:
        async with ctx.sessionmaker() as session:
            item = MediaItem(id=new_id(), kind="movie", title="改密电影", status="ready")
            session.add(item)
            await session.flush()
            media_file = MediaFile(
                id=new_id(),
                item_id=item.id,
                storage_id="local",
                root_path="/movies",
                rel_path="movie.mp4",
                size=1,
                mtime=1.0,
            )
            session.add(media_file)
            await session.flush()
            playback = PlaybackSession(
                id=new_id(),
                user_id=admin_id,
                item_id=item.id,
                file_id=media_file.id,
                mode="direct",
                token=new_id(),
                status="active",
            )
            session.add(playback)
            await session.commit()
            return playback.id

    playback_id = tc.portal.call(seed)
    changed = tc.post(
        "/api/v1/auth/me/password",
        json={"currentPassword": "solune-admin-123", "newPassword": "solune-admin-456"},
    )
    assert changed.status_code == 200, changed.text

    async def status() -> tuple[str, Any]:
        async with ctx.sessionmaker() as session:
            row = await session.get(PlaybackSession, playback_id)
            assert row is not None
            return row.status, row.stopped_at

    state, stopped_at = tc.portal.call(status)
    assert state == "stopped" and stopped_at is not None


def test_party_broadcast_converges_after_cascading_dead_sockets() -> None:
    from solune.party import PartyManager

    class FakeSocket:
        def __init__(self, fail_when=None) -> None:
            self.sent: list[dict[str, Any]] = []
            self.fail_when = fail_when

        async def send_text(self, raw: str) -> None:
            message = json.loads(raw)
            if self.fail_when is not None and self.fail_when(message, len(self.sent)):
                raise RuntimeError("dead socket")
            self.sent.append(message)

    manager = PartyManager()
    room = manager.create(user_id="host", name="房主", item_id="item-1")
    host_socket = FakeSocket(lambda _msg, _n: True)
    member_b_socket = FakeSocket(lambda msg, _n: msg.get("type") == "members")
    member_c_socket = FakeSocket()
    manager.attach(room.id, user_id="host", name="房主", websocket=host_socket)
    manager.attach(room.id, user_id="b", name="成员B", websocket=member_b_socket)
    manager.attach(room.id, user_id="c", name="成员C", websocket=member_c_socket)
    room.members["b"].joined_at = time.time() - 10
    room.members["c"].joined_at = time.time() - 5

    asyncio.run(manager.broadcast(room, {"type": "chat", "text": "hi"}))
    assert manager.get(room.id) is room
    assert set(room.members) == {"c"}
    assert room.host_id == "c"
    members_messages = [entry for entry in member_c_socket.sent if entry.get("type") == "members"]
    assert members_messages, member_c_socket.sent
    assert [member["userId"] for member in members_messages[-1]["members"]] == ["c"]
    assert members_messages[-1]["hostId"] == "c"
    sync_messages = [entry for entry in member_c_socket.sent if entry.get("type") == "sync"]
    assert sync_messages and sync_messages[-1]["hostId"] == "c"


def test_danmaku_fetch_is_single_flight_and_refresh_reloads() -> None:
    from solune.danmaku import DanmakuService

    class Provider:
        def __init__(self) -> None:
            self.calls = 0

        async def fetch_comments(self, _context: dict[str, Any]) -> list[dict[str, Any]]:
            self.calls += 1
            await asyncio.sleep(0.04)
            return [{"time": 1.5, "text": f"弹幕-{self.calls}"}]

    provider = Provider()

    class Registry:
        def list(self, point: str) -> list[Any]:
            if point == "danmaku.provider":
                return [SimpleNamespace(name="fake", impl=provider)]
            return []

    service = DanmakuService(SimpleNamespace(registry=Registry()))
    item = MediaItem(id=new_id(), kind="movie", title="弹幕电影", original_title="", year=2024)

    async def run() -> tuple[list[dict[str, Any]], dict[str, Any]]:
        results = list(await asyncio.gather(service.fetch(None, item), service.fetch(None, item)))
        refreshed = await service.fetch(None, item, refresh=True)
        return results, refreshed

    results, refreshed = asyncio.run(run())
    assert provider.calls == 2
    assert sorted(result["cached"] for result in results) == [False, True]
    assert all(result["count"] == 1 for result in results)
    assert refreshed["cached"] is False and refreshed["comments"][0]["text"] == "弹幕-2"


def test_photo_variant_prune_targets_only_same_photo(tmp_path: Path, monkeypatch) -> None:
    from solune.images import ImageService

    source = tmp_path / "photo.jpg"
    make_image(source, size=(80, 60), color=(10, 20, 30))
    service = ImageService(tmp_path / "images", tmp_path / "photos")
    photos_dir = tmp_path / "photos"
    photos_dir.mkdir(parents=True, exist_ok=True)
    old_variant = photos_dir / "file-1_deadbeef-1_sm.jpg"
    old_variant.write_bytes(b"old")
    other_photo = photos_dir / "file-2_deadbeef-1_sm.jpg"
    other_photo.write_bytes(b"other")
    other_size = photos_dir / "file-1_deadbeef-1_md.jpg"
    other_size.write_bytes(b"md")

    original_iterdir = Path.iterdir

    def guarded_iterdir(self: Path):
        if self == photos_dir:
            raise AssertionError("photo variant cleanup must not scan the entire photos directory")
        return original_iterdir(self)

    monkeypatch.setattr(Path, "iterdir", guarded_iterdir)
    result = service.photo_variant("file-1", source, "sm")
    assert result is not None and result.is_file()
    assert not old_variant.exists()
    assert other_photo.exists() and other_size.exists()


def test_ios_clear_server_requires_local_shell_page_contract() -> None:
    root = Path(__file__).resolve().parents[2]
    ios = (root / "mobile" / "capacitor" / "ios" / "App" / "App" / "AppDelegate.swift").read_text(
        encoding="utf-8"
    )
    marker = ios.index("func clearServer")
    end = ios.index("func openSetup", marker)
    block = ios[marker:end]
    assert "soluneOnMain { self.webView?.url }" in block
    assert "soluneIsLocalShellPage(pageUrl)" in block
    assert "solunePageAllowed" not in block
