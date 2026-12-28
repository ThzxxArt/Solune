"""v0.1.10 kernel and built-in plugin core regression tests."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from conftest import (
    create_library_via_api,
    create_user_and_login,
    get_item,
    make_image,
    make_mp3,
    top_items,
)
from sqlalchemy import func, select

from solune_plugin_sdk import MetadataCandidate, MetadataResult

# --------------------------------------------------------------------------- #
# Plugin SQL guard, runtime/queue/RPC/storage/realtime reliability
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_plugin_db_rejects_single_quoted_table_identifiers(bare_ctx):
    from solune.plugins.runtime import PluginDB

    db = PluginDB("v0110.guard", bare_ctx.sessionmaker)
    await db.execute("CREATE TABLE {p}notes (id INTEGER PRIMARY KEY, title TEXT)")
    await db.execute("INSERT INTO {p}notes (id, title) VALUES (1, 'from users')")
    assert db._prepare("SELECT 'from users' AS note FROM {p}notes")
    assert await db.fetch_one("SELECT title FROM {p}notes WHERE id = 1") == {"title": "from users"}

    for sql in (
        "SELECT * FROM 'users'",
        "SELECT * FROM 'main'.'users'",
        "UPDATE 'users' SET title = 'x'",
        "DELETE FROM 'users' WHERE id = 1",
        "INSERT INTO 'users' (id) VALUES (1)",
        "SELECT * FROM {p}notes JOIN 'users' ON 1 = 1",
        "SELECT * FROM {p}notes, 'users'",
        "SELECT * FROM {p}notes, ('users')",
        "CREATE INDEX evil_idx ON 'users' (id)",
        "CREATE TABLE {p}child (id INTEGER REFERENCES 'users'(id))",
    ):
        with pytest.raises(PermissionError):
            db._prepare(sql)
    # SQLite would accept the unguarded form (DQS), proving this guard is essential.
    import sqlite3

    raw = sqlite3.connect(":memory:")
    try:
        raw.execute("CREATE TABLE users (id INTEGER)")
        raw.execute("INSERT INTO users VALUES (1)")
        assert raw.execute("SELECT * FROM 'users'").fetchall() == [(1,)]
    finally:
        raw.close()


@pytest.mark.asyncio
async def test_process_rpc_write_cancellation_cleans_pending(tmp_path):
    from solune.plugins.process import ProcessRpc

    started = asyncio.Event()

    class Stdin:
        def write(self, _data: bytes) -> None:
            pass

        async def drain(self) -> None:
            started.set()
            await asyncio.Event().wait()

    class Process:
        stdin = Stdin()
        returncode = None

    rpc = ProcessRpc("v0110.proc", tmp_path, ["python"])
    rpc.process = Process()  # type: ignore[assignment]
    task = asyncio.create_task(rpc.call("work", {}))
    await asyncio.wait_for(started.wait(), timeout=1.0)
    assert len(rpc._pending) == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert rpc._pending == {}


@pytest.mark.asyncio
async def test_job_worker_survives_finalize_error_and_retry_guard(bare_ctx):
    from solune.events import EventBus
    from solune.jobs import JobQueue

    queue = JobQueue(bare_ctx.sessionmaker, EventBus())
    started = asyncio.Event()
    failed_once = asyncio.Event()

    async def bad_handler(_payload: dict[str, Any], _ctx: Any) -> dict[str, Any]:
        started.set()
        return {"bad": True}

    async def good_handler(payload: dict[str, Any], _ctx: Any) -> dict[str, Any]:
        return {"ok": payload["x"]}

    queue.tasks.register("v0110.bad", bad_handler)
    queue.tasks.register("v0110.good", good_handler)
    original_finish = queue._finish_job
    bad_ids: set[str] = set()

    async def flaky_finish(job_id: str, **kwargs: Any) -> None:
        if job_id in bad_ids:
            failed_once.set()
            raise RuntimeError("simulated finalization failure")
        await original_finish(job_id, **kwargs)

    bad_job = await queue.submit("v0110.bad", {}, queue="default")
    bad_ids.add(bad_job.id)
    queue._finish_job = flaky_finish  # type: ignore[method-assign]
    await queue.start()
    try:
        await asyncio.wait_for(started.wait(), timeout=2.0)
        await asyncio.wait_for(failed_once.wait(), timeout=2.0)
        good_job = await queue.submit("v0110.good", {"x": 7}, queue="default")
        deadline = asyncio.get_running_loop().time() + 5.0
        latest = None
        while asyncio.get_running_loop().time() < deadline:
            latest = await queue.get(good_job.id)
            if latest is not None and latest.status == "succeeded":
                break
            await asyncio.sleep(0.05)
        assert latest is not None and latest.status == "succeeded"
        assert latest.result == {"ok": 7}
        assert await queue.retry(good_job.id) is None
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_storage_manager_path_for_contains_backend_errors(tmp_path):
    from solune.config import Settings
    from solune.models import Storage
    from solune.plugins.registry import Registration
    from solune.storage import StorageManager

    manager = StorageManager(Settings(data_dir=tmp_path / "data"))
    registry = SimpleNamespace(
        one=lambda point, name=None: Registration(
            point=point, name=name, impl={"label": "declarative"}, meta={}, plugin_id="demo"
        )
    )
    manager.bind(registry)
    assert manager.backend_for("demo", {}, storage_id="s1") is None

    class FakeDb:
        async def get(self, _model: Any, key: str) -> Storage:
            return Storage(id=key, plugin_id="demo", name="remote", config={"url": "x"}, enabled=True)

    def broken_backend_for(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("backend constructor exploded")

    manager.backend_for = broken_backend_for  # type: ignore[method-assign]
    path = await manager.path_for(
        FakeDb(), SimpleNamespace(storage_id="remote-1", root_path="/media", rel_path="a.mp4")
    )
    assert ".unavailable" in path.parts and path.name == "a.mp4"


@pytest.mark.asyncio
async def test_ws_hub_disconnect_user_and_ticket_cap():
    from solune.ws import WsHub

    class Socket:
        def __init__(self) -> None:
            self.accepted = False
            self.sent: list[str] = []
            self.closed_code: int | None = None

        async def accept(self) -> None:
            self.accepted = True

        async def send_text(self, text: str) -> None:
            self.sent.append(text)

        async def close(self, code: int = 1000) -> None:
            self.closed_code = code

    hub = WsHub()
    hub.MAX_TICKETS = 2
    first = hub.issue_ticket("a")
    second = hub.issue_ticket("b")
    third = hub.issue_ticket("c")
    assert hub.consume_ticket(first) is None
    assert hub.consume_ticket(second) == "b"
    assert hub.consume_ticket(third) == "c"

    target, other = Socket(), Socket()
    await hub.connect(target, "u1", is_admin=True)
    await hub.connect(other, "u2")
    pending = hub.issue_ticket("u1", is_admin=True)
    assert await hub.disconnect_user("u1") == 1
    assert target.closed_code == 4401 and other.closed_code is None
    assert hub.consume_ticket(pending) is None
    await hub._on_event("job.updated", {"id": "j1", "status": "running"})
    assert other.sent == []
    # Reconnecting the remaining user still receives user-scoped payloads.
    await hub._on_event("playback.sync", {"userId": "u2", "positionMs": 10})
    assert len(other.sent) == 1


@pytest.mark.asyncio
async def test_image_service_rejects_unsafe_keys(tmp_path):
    from solune.images import ImageService

    service = ImageService(tmp_path / "images", tmp_path / "photos")
    assert service.ensure_variant("../evil", "sm") is None
    assert service.ensure_variant("0" * 24, "sm") is None
    assert service.has_image("../../etc/passwd") is False
    with pytest.raises(ValueError):
        service._key_path("../evil", "sm")


# --------------------------------------------------------------------------- #
# Scanner, music tags, subtitles, metadata and intro detection
# --------------------------------------------------------------------------- #


def test_read_audio_tags_supports_mp4_atoms_and_tuple_numbers(monkeypatch, tmp_path):
    import mutagen

    from solune.probe import read_audio_tags

    audio = SimpleNamespace(
        tags={
            "\xa9nam": "M4A 歌名",
            "\xa9ART": "演唱者",
            "aART": "专辑歌手",
            "\xa9alb": "专辑",
            "trkn": [(2, 12)],
            "disk": [(1, 2)],
            "\xa9day": "2023-05-01",
        },
        info=SimpleNamespace(length=12.5),
    )
    monkeypatch.setattr(mutagen, "File", lambda *args, **kwargs: audio)
    tags = read_audio_tags(tmp_path / "song.m4a")
    assert tags["title"] == "M4A 歌名"
    assert tags["artist"] == "演唱者"
    assert tags["album_artist"] == "专辑歌手"
    assert tags["album"] == "专辑"
    assert tags["track"] == 2 and tags["disc"] == 1
    assert tags["year"] == 2023 and tags["duration_ms"] == 12_500


def test_subtitle_case_insensitive_match_and_big5_detection():
    from solune.scanner import subtitle_matches_stem
    from solune.subtitles import decode_subtitle_bytes

    assert subtitle_matches_stem("Movie.1080p", "movie.1080p.zh-Hans") is True
    assert subtitle_matches_stem("Movie", "movie.zh") is True
    traditional = "繁體中文字幕測試"
    simplified = "简体中文字幕测试"
    assert decode_subtitle_bytes(traditional.encode("big5")) == traditional
    assert decode_subtitle_bytes(simplified.encode("gb18030")) == simplified


def test_scanner_music_groups_compilation_tracks_by_folder_artist(admin_client, ffmpeg_available):
    tc = admin_client
    if not ffmpeg_available:
        pytest.skip("ffmpeg is required")
    root = tc.tmp_path / "v0110-compilation"  # type: ignore[attr-defined]
    album_dir = root / "群星" / "精选合辑"
    make_mp3(album_dir / "01 第一首.mp3", title="第一首", artist="歌手甲", album="精选合辑", track=1)
    make_mp3(album_dir / "02 第二首.mp3", title="第二首", artist="歌手乙", album="精选合辑", track=2)
    library, result = create_library_via_api(tc, "v0110合辑", "music", root)
    assert result["failed"] == 0
    tops = top_items(tc, library["id"])
    assert len(tops) == 1 and tops[0]["title"] == "精选合辑"
    album = get_item(tc, tops[0]["id"])
    assert album["extra"]["artist"] == "群星"
    assert album["extra"]["trackCount"] == 2
    assert [track["title"] for track in album["children"]] == ["第一首", "第二首"]
    assert {track["extra"]["artist"] for track in album["children"]} == {"歌手甲", "歌手乙"}
    assert all(track["extra"]["album_artist"] == "群星" for track in album["children"])


def test_container_counts_camel_case_and_party_sync_item_id(admin_client):
    from solune.party import PartyManager
    from solune.serializers import public_extra

    assert public_extra({"photo_count": 3, "_hidden": 1}) == {"photoCount": 3}
    manager = PartyManager()
    room = manager.create(user_id="u1", name="Host", item_id="item-7")
    assert manager.sync_payload(room)["itemId"] == "item-7"

    tc = admin_client
    root = tc.tmp_path / "v0110-photo-count"  # type: ignore[attr-defined]
    make_image(root / "旅行" / "01.jpg")
    make_image(root / "旅行" / "02.jpg")
    library, result = create_library_via_api(tc, "v0110相册", "photo", root)
    assert result["failed"] == 0
    tops = top_items(tc, library["id"])
    assert len(tops) == 1 and tops[0]["extra"]["photoCount"] == 2


@pytest.mark.asyncio
async def test_scanner_series_year_preference(bare_ctx):
    from solune.kinds import KindSpec
    from solune.models import Library, MediaItem
    from solune.naming import ParsedName
    from solune.scanner import Scanner

    class Parser:
        def parse(self, text: str, _kind: str | None = None) -> ParsedName:
            return ParsedName(title=text, year=2020) if text == "同名剧" else ParsedName()

    async with bare_ctx.sessionmaker() as session:
        library = Library(name="剧集库", kind="series")
        session.add(library)
        await session.flush()
        old = MediaItem(kind="series", library_id=library.id, title="同名剧", sort_title="同名剧")
        exact = MediaItem(
            kind="series", library_id=library.id, title="同名剧", sort_title="同名剧", year=2020
        )
        session.add_all([old, exact])
        await session.commit()
        resolved, _new, episode = await Scanner(bare_ctx)._resolve_series(
            session,
            KindSpec(kind="series", library_kind="series", label="电视剧", structure="series"),
            library.id,
            ParsedName(title="同名剧", season=1, episode=1, year=2020),
            "同名剧.S01E01",
            ["同名剧"],
            Parser(),
        )
        await session.commit()
        assert resolved.id == exact.id and resolved.year == 2020
        assert episode.series_id == exact.id


@pytest.mark.asyncio
async def test_intro_detection_skips_unknown_duration_outro_and_classifies_op_ed(monkeypatch, tmp_path):
    from solune import intro_detect

    assert intro_detect.classify_chapter_title("OP1") == "intro"
    assert intro_detect.classify_chapter_title("NCOP") == "intro"
    assert intro_detect.classify_chapter_title("ED2") == "outro"
    assert intro_detect.classify_chapter_title("NCED") == "outro"

    service = intro_detect.IntroDetectionService(
        SimpleNamespace(settings=SimpleNamespace(ffprobe="ffprobe", ffmpeg="ffmpeg"))
    )

    async def fake_sources(_session: Any, _item: Any) -> list[tuple[str, str, int]]:
        return [("e1", str(tmp_path / "a.mp4"), 0), ("e2", str(tmp_path / "b.mp4"), 0)]

    calls: list[tuple[str, float]] = []

    async def fake_chapters(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {}

    async def fake_frames(_ffmpeg: str, source: str, **kwargs: Any) -> list[list[float]]:
        calls.append((source, float(kwargs["start_seconds"])))
        return [[1.0] + [0.0] * 7 for _ in range(5)]

    service._episode_sources = fake_sources  # type: ignore[method-assign]
    monkeypatch.setattr(intro_detect, "probe_chapters", fake_chapters)
    monkeypatch.setattr(intro_detect, "extract_frames", fake_frames)
    result = await service.detect(None, SimpleNamespace())  # type: ignore[arg-type]
    assert result.outro is None
    assert len(calls) == 2 and all(start == 0.0 for _source, start in calls)


def test_assistant_local_interpret_cleans_ranges_and_english_kind_words():
    from solune.plugins.registry import ExtensionRegistry
    from solune.subtitles_online import AssistantService

    service = AssistantService(SimpleNamespace(registry=ExtensionRegistry()))
    chinese = service.local_interpret("推荐 2020-2022 年的科幻电视剧")
    assert chinese["yearFrom"] == 2020 and chinese["yearTo"] == 2022
    assert chinese["kinds"] == ["series"]
    assert chinese["keywords"] == ["科幻"]

    english = service.local_interpret("sci-fi movies 2020")
    assert english["kinds"] == ["movie"] and english["yearFrom"] == 2020
    assert english["keywords"] == ["sci-fi"]

    structured = service.local_interpret("2020年电影")
    assert structured["kinds"] == ["movie"] and structured["keywords"] == []


@pytest.mark.asyncio
async def test_metadata_string_coercion_and_nonfinite_ratings(bare_ctx):
    from solune.models import MediaCredit, MediaItem

    async with bare_ctx.sessionmaker() as session:
        item = MediaItem(kind="movie", title="原片名", sort_title="原片名", status="discovered")
        session.add(item)
        await session.flush()
        result = MetadataResult(
            title="长" * 600,
            original_title="原" * 600,
            overview="简介",
            ratings={"bad": float("nan"), "inf": float("inf"), "douban": "7.5"},
            genres=[1, "动作", "", "动作"],  # type: ignore[list-item]
            tags=[None, True, "科幻"],  # type: ignore[list-item]
            countries=["中国"],
            cast=[
                {"name": 123, "role": None, "character": 456},
                "not-a-dict",
                {"name": "演员", "role": "actor", "character": "角色"},
            ],
            extra={"external_ids": {"imdb_id": "tt123"}, "empty": None},
        )
        await bare_ctx.metadata.apply_result(session, item, result)
        await session.commit()
        await session.refresh(item)
        assert len(item.title) == 512 and len(item.original_title or "") == 512
        assert item.ratings == {"douban": 7.5} and item.rating_value == 7.5
        assert item.genres == ["1", "动作"]
        assert item.tags == ["科幻"]
        assert {c["name"] for c in result.cast if isinstance(c, dict)} == {123, "演员"}
        credits = (
            (await session.execute(select(MediaCredit).where(MediaCredit.item_id == item.id))).scalars().all()
        )
        assert len(credits) == 2
        assert {credit.character_ for credit in credits} == {"456", "角色"}
        assert item.premiere_date is None


def test_posters_ignore_nonfinite_rating_and_cast_escapes_mime():
    from solune.cast import didl_metadata
    from solune.posters import poster_metadata, render_share_poster

    meta = poster_metadata(
        SimpleNamespace(
            title="测试",
            year=2024,
            rating_value=float("nan"),
            genres=["剧情"],
            overview="简介",
        )
    )
    assert meta["rating"] is None
    assert render_share_poster(title="测试", rating=float("inf"))[:2] == b"\xff\xd8"
    payload = didl_metadata('A & "B"', "https://example.test/v.mp4?a=1&b=2", 'video/"mp4')
    assert "&quot;mp4" in payload and 'video/"mp4' not in payload
    assert "A &amp; &quot;B&quot;" in payload


# --------------------------------------------------------------------------- #
# Auth, subscription, playback progress and CLI
# --------------------------------------------------------------------------- #


def test_register_respects_setting_and_creates_regular_user(admin_client):
    tc = admin_client
    tc.headers.pop("Authorization", None)
    disabled = tc.post(
        "/api/v1/auth/register",
        json={"username": "newbie", "password": "newbie-password-1"},
    )
    assert disabled.status_code == 403
    assert disabled.json()["error"]["code"] == "registration_disabled"
    tc.app.state.ctx.settings.allow_registration = True  # type: ignore[attr-defined]
    created = tc.post(
        "/api/v1/auth/register",
        json={"username": "newbie", "password": "newbie-password-1", "displayName": "新人"},
    )
    assert created.status_code == 200, created.text
    assert created.json()["user"]["role"] == "user"
    duplicate = tc.post(
        "/api/v1/auth/register",
        json={"username": "NEWBIE", "password": "newbie-password-1"},
    )
    assert duplicate.status_code == 409 and duplicate.json()["error"]["code"] == "username_taken"
    assert (
        tc.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {created.json()['accessToken']}"}
        ).status_code
        == 200
    )


def test_ws_rejects_ticket_after_account_disabled(admin_client):
    tc = admin_client
    guest = create_user_and_login(tc, "ws_disabled")
    ticket = tc.post("/api/v1/ws/ticket", headers=guest["headers"]).json()["ticket"]

    async def disable() -> None:
        from solune.models import User

        async with tc.app.state.ctx.sessionmaker() as session:  # type: ignore[attr-defined]
            user = await session.get(User, guest["user"]["id"])
            assert user is not None
            user.disabled = True
            await session.commit()

    tc.portal.call(disable)  # type: ignore[attr-defined]
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect), tc.websocket_connect(f"/api/v1/ws?ticket={ticket}"):
        pass


def test_cli_create_admin_validates_and_revokes_refresh_tokens(tmp_path):
    from solune import cli
    from solune.config import Settings
    from solune.db import create_engine, create_sessionmaker
    from solune.models import RefreshToken, User, utcnow
    from solune.security import hash_token, verify_password

    assert asyncio.run(cli._create_admin("bad name", "long-enough-pw", str(tmp_path / "d1"), None)) == 2
    assert asyncio.run(cli._create_admin("a", "long-enough-pw", str(tmp_path / "d2"), None)) == 2
    assert asyncio.run(cli._create_admin("boss", "short", str(tmp_path / "d3"), None)) == 2
    assert asyncio.run(cli._create_admin("boss", "x" * 129, str(tmp_path / "d4"), None)) == 2

    async def run() -> None:
        data_dir = tmp_path / "cli-data"
        assert await cli._create_admin("boss", "initial-password", str(data_dir), None) == 0
        settings = Settings(data_dir=data_dir)
        engine = create_engine(settings.async_db_url())
        maker = create_sessionmaker(engine)
        try:
            async with maker() as session:
                user = (await session.execute(select(User).where(User.username == "boss"))).scalars().one()
                session.add(
                    RefreshToken(
                        user_id=user.id,
                        token_hash=hash_token("existing-refresh-token"),
                        device_name="cli-test",
                        expires_at=utcnow() + timedelta(days=1),
                    )
                )
                await session.commit()
            assert await cli._create_admin("boss", "updated-password", str(data_dir), None) == 0
            async with maker() as session:
                user = (await session.execute(select(User).where(User.username == "boss"))).scalars().one()
                assert verify_password(user.password_hash, "updated-password")
                token = (
                    (await session.execute(select(RefreshToken).where(RefreshToken.user_id == user.id)))
                    .scalars()
                    .one()
                )
                assert token.revoked is True
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_favorite_subscription_and_skip_mark_upserts_and_series_validation(admin_client, series_library):
    tc = admin_client
    guest = create_user_and_login(tc, "upsert_guest")
    series = series_library["series"]
    episode = series_library["episodes"][0]

    async def run():
        transport = httpx.ASGITransport(app=tc.app)  # type: ignore[attr-defined]
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver", headers=guest["headers"]
        ) as client:
            calls = []
            for _ in range(4):
                calls.append(client.post(f"/api/v1/items/{series['id']}/favorite"))
                calls.append(client.post("/api/v1/me/subscriptions", json={"seriesId": series["id"]}))
            for index in range(4):
                calls.append(
                    client.put(
                        f"/api/v1/items/{series['id']}/skip-marks/intro",
                        json={"startMs": 0, "endMs": 1000 + index},
                    )
                )
            return await asyncio.gather(*calls)

    responses = tc.portal.call(run)  # type: ignore[attr-defined]
    assert all(response.status_code == 200 for response in responses), [
        response.text for response in responses if response.status_code != 200
    ]
    assert tc.get("/api/v1/me/subscriptions", headers=guest["headers"]).json()["total"] == 1
    favorites = tc.get("/api/v1/me/favorites", headers=guest["headers"]).json()
    assert favorites["total"] == 1 and favorites["items"][0]["id"] == series["id"]
    marks = tc.get(f"/api/v1/items/{series['id']}/skip-marks", headers=guest["headers"]).json()
    assert marks["intro"]["startMs"] == 0 and marks["intro"]["endMs"] in {1000, 1001, 1002, 1003}

    invalid = tc.post("/api/v1/me/subscriptions", headers=guest["headers"], json={"seriesId": episode["id"]})
    assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "not_a_series"


def test_concurrent_first_progress_creates_one_row_and_counts_once(admin_client, movie_library):
    tc = admin_client
    item = movie_library["item"]
    token = tc.admin_token  # type: ignore[attr-defined]

    async def run():
        transport = httpx.ASGITransport(app=tc.app)  # type: ignore[attr-defined]
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:

            async def send(index: int):
                return await client.post(
                    "/api/v1/playback/progress",
                    headers={"Authorization": f"Bearer {token}"},
                    json={
                        "itemId": item["id"],
                        "positionMs": 5000 + index,
                        "durationMs": 60000,
                        "finished": True,
                    },
                )

            return await asyncio.gather(*(send(index) for index in range(8)))

    responses = tc.portal.call(run)  # type: ignore[attr-defined]
    assert all(response.status_code == 200 for response in responses), [
        response.text for response in responses if response.status_code != 200
    ]
    progress = get_item(tc, item["id"])["progress"]
    assert progress is not None
    assert progress["finished"] is True and progress["playCount"] == 1

    async def count_rows() -> int:
        from solune.models import PlaybackState

        async with tc.app.state.ctx.sessionmaker() as session:  # type: ignore[attr-defined]
            return int(
                (
                    await session.execute(
                        select(func.count())
                        .select_from(PlaybackState)
                        .where(PlaybackState.item_id == item["id"])
                    )
                ).scalar_one()
            )

    assert tc.portal.call(count_rows) == 1  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- #
# Built-in plugins
# --------------------------------------------------------------------------- #


def test_douban_bangumi_and_dandanplay_parsing_edges():
    from solune_danmaku_dandanplay import parse_comments
    from solune_metadata_bangumi import parse_subject
    from solune_metadata_douban import parse_subject_html

    html = (
        '<span property="v:itemreviewed">测试电影</span>'
        '<span class="year">(2024)</span>'
        '<meta property="og:image" '
        'content="//img9.doubanio.com/view/photo/s_ratio_poster/public/p1.jpg">'
    )
    parsed = parse_subject_html(html)
    assert parsed["poster"] == ("https://img9.doubanio.com/view/photo/l_ratio_poster/public/p1.jpg")
    bangumi = parse_subject(
        {"id": 1, "name": "Test", "date": "9999-01-01", "rating": {"score": "inf"}},
        external_id="1",
    )
    assert bangumi is not None and bangumi.year is None and bangumi.ratings == {}
    comments = parse_comments(
        {
            "comments": [
                {"p": "1.5,1,#fff,0", "m": "三字符颜色"},
                {"p": "2.5,2,#ff0000,0", "m": "六字符颜色"},
            ]
        }
    )
    assert [comment["color"] for comment in comments] == [0xFFFFFF, 0xFF0000]


@pytest.mark.asyncio
async def test_cloud_pagination_duplicate_guards(tmp_path):
    from solune_storage_cloud import AliyunAdapter, Cloud115Adapter

    class Response:
        def __init__(self, payload: Any, status_code: int = 200) -> None:
            self._payload = payload
            self.status_code = status_code

        def json(self) -> Any:
            return self._payload

    class AliyunClient:
        def post(self, url: str, **kwargs: Any) -> Response:
            if "oauth/token" in url:
                return Response({"access_token": "token", "refresh_token": "rotated"})
            return Response(
                {"items": [{"type": "file", "file_id": "f1", "name": "a.mp4"}], "next_marker": "same"}
            )

    aliyun = AliyunAdapter({"refresh_token": "seed", "drive_id": "drive"}, client=AliyunClient())
    with pytest.raises(RuntimeError, match="分页游标重复"):
        aliyun.list_tree("/")

    class Client115:
        def __init__(self) -> None:
            self.calls = 0

        def get(self, _url: str, **_kwargs: Any) -> Response:
            self.calls += 1
            row = {"fid": "f1", "n": "a.mp4", "s": 1}
            return Response({"state": True, "data": {"list": [row]}})

    client_115 = Client115()
    adapter_115 = Cloud115Adapter({"cookie": "c=1", "base_url": "https://115.test"}, client=client_115)
    # A repeated partial page is treated as end-of-pagination (compatible with endpoints that
    # ignore offset) and must not loop forever or duplicate already collected rows.
    rows = adapter_115._list_folder("0")
    assert [row["fid"] for row in rows] == ["f1"]
    assert client_115.calls == 2


@pytest.mark.asyncio
async def test_tmdb_handles_malformed_nested_fields(monkeypatch):
    from solune_metadata_tmdb import TmdbProvider, map_age_rating

    assert map_age_rating({"content_ratings": "bad"}) is None
    assert map_age_rating({"content_ratings": {"results": "bad"}}) is None

    class Kv:
        async def get(self, _key: str, default: Any = None) -> Any:
            return default

        async def set(self, *_args: Any, **_kwargs: Any) -> None:
            pass

    class Http:
        async def get(self, _url: str, **_kwargs: Any) -> Any:
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "id": 5,
                    "title": "Malformed",
                    "genres": "bad",
                    "production_countries": "bad",
                    "credits": "bad",
                    "seasons": [{"season_number": True}, {"season_number": 1, "name": "S1"}],
                    "images": {"logos": "bad"},
                    "networks": "bad",
                    "production_companies": "bad",
                    "spoken_languages": "bad",
                    "keywords": {"keywords": "bad"},
                    "external_ids": "bad",
                    "vote_average": "nan",
                    "content_ratings": "bad",
                    "episode_run_time": "bad",
                },
            )

    ctx = SimpleNamespace(
        config={"api_key": "k"}, kv=Kv(), http=Http(), logger=SimpleNamespace(warning=lambda *a, **k: None)
    )
    provider = TmdbProvider(ctx)
    candidate = MetadataCandidate(external_id="5", provider="tmdb", payload={"media_type": "movie"})
    result = await provider.fetch(candidate)
    assert result is not None
    assert result.title == "Malformed" and result.ratings == {}
    assert result.genres == [] and result.extra == {}

    season_episodes = await provider.fetch(
        MetadataCandidate(external_id="5", provider="tmdb", payload={"media_type": "tv"})
    )
    # Malformed season payload still returns a result (episodes fetched through second payload).
    assert season_episodes is not None


def test_cloud115_and_quark_skip_missing_folder_ids():
    from solune_storage_cloud import Cloud115Adapter, QuarkAdapter

    class Client115:
        def get(self, _url: str, **kwargs: Any) -> Any:
            params = kwargs.get("params", {})
            if int(params.get("offset") or 0) > 0:
                return SimpleNamespace(
                    status_code=200,
                    json=lambda: {"state": True, "data": {"list": []}},
                )
            if params.get("cid") == "10":
                return SimpleNamespace(
                    status_code=200,
                    json=lambda: {
                        "state": True,
                        "data": {
                            "list": [
                                {"cid": "", "fid": "", "n": "unnamed-dir", "is_dir": "1"},
                                {"fid": "f1", "n": "a.mp4", "s": 1, "is_dir": "0"},
                            ]
                        },
                    },
                )
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "state": True,
                    "data": {"list": [{"cid": "10", "fid": "10", "n": "dir", "is_dir": "1"}]},
                },
            )

    adapter = Cloud115Adapter({"cookie": "c=1", "base_url": "https://115.test"}, client=Client115())
    files = adapter.list_tree("/")
    assert {item.rel_path for item in files} == {"dir/a.mp4"}

    class QuarkClient:
        def get(self, _url: str, **kwargs: Any) -> Any:
            params = kwargs.get("params", {})
            if int(params.get("_page") or 1) > 1:
                return SimpleNamespace(
                    status_code=200,
                    json=lambda: {"code": 0, "data": {"list": []}},
                )
            if params.get("pdir_fid") == "d1":
                return SimpleNamespace(
                    status_code=200,
                    json=lambda: {
                        "code": 0,
                        "data": {"list": [{"fid": "f1", "file_name": "b.mp4", "size": 2, "dir": False}]},
                    },
                )
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "code": 0,
                    "data": {
                        "list": [
                            {"fid": "", "file_name": "bad-dir", "dir": True},
                            {"fid": "d1", "file_name": "dir", "dir": True},
                        ]
                    },
                },
            )

    quark = QuarkAdapter({"cookie": "q=1", "base_url": "https://quark.test"}, client=QuarkClient())
    quark_files = quark.list_tree("/")
    assert {item.rel_path for item in quark_files} == {"dir/b.mp4"}
