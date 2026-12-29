"""v0.1.25 security, scanner, media and plugin regression tests."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import create_library_via_api, create_user_and_login, make_video, top_items
from sqlalchemy import event, select

from solune.models import Library, MediaFile, MediaItem, MediaStream


class QueryCounter:
    def __init__(self, engine) -> None:
        self.engine = engine
        self.statements: list[str] = []

    def _before(self, _conn, _cursor, statement, _parameters, _context, _executemany) -> None:
        self.statements.append(str(statement))

    def __enter__(self) -> QueryCounter:
        event.listen(self.engine.sync_engine, "before_cursor_execute", self._before)
        return self

    def __exit__(self, *_exc) -> None:
        event.remove(self.engine.sync_engine, "before_cursor_execute", self._before)


# --------------------------------------------------------------------------- #
# Auth / boundaries / cross-database consistency
# --------------------------------------------------------------------------- #


def test_password_change_and_admin_reset_invalidate_access_tokens(admin_client) -> None:
    tc = admin_client
    guest = create_user_and_login(tc, "bounduser", "bound-password-1")
    old_headers = guest["headers"]
    assert tc.get("/api/v1/auth/me", headers=old_headers).status_code == 200

    changed = tc.post(
        "/api/v1/auth/me/password",
        headers=old_headers,
        json={"currentPassword": "bound-password-1", "newPassword": "bound-password-2"},
    )
    assert changed.status_code == 200, changed.text
    new_headers = {"Authorization": f"Bearer {changed.json()['accessToken']}"}
    # Access tokens carry a password-state binding, so the old token is rejected immediately.
    assert tc.get("/api/v1/auth/me", headers=old_headers).status_code == 401
    assert tc.get("/api/v1/auth/me", headers=new_headers).status_code == 200

    reset = tc.patch(f"/api/v1/admin/users/{guest['user']['id']}", json={"password": "bound-password-3"})
    assert reset.status_code == 200, reset.text
    assert tc.get("/api/v1/auth/me", headers=new_headers).status_code == 401


def test_sort_title_truncation_and_audit_target_bounds(admin_client, movie_library) -> None:
    from solune.naming import to_sort_title

    long_title = "电" * 200
    sort_title = to_sort_title(long_title)
    assert len(sort_title) == 512
    assert sort_title.startswith("dian dian")

    tc = admin_client
    item_id = movie_library["item"]["id"]
    title = "长" * 400
    updated = tc.patch(f"/api/v1/admin/items/{item_id}", json={"title": title})
    assert updated.status_code == 200, updated.text
    logs = tc.get("/api/v1/admin/audit-logs", params={"action": "item.update"}).json()["items"]
    entry = next(row for row in logs if row["actorName"] == "admin")
    assert entry["target"] == title[:255]
    assert len(entry["target"]) == 255


# --------------------------------------------------------------------------- #
# Event bus / probe / intro / assistant limits
# --------------------------------------------------------------------------- #


def test_event_bus_runs_sync_handlers_in_thread_with_timeout() -> None:
    from solune.events import EventBus

    async def scenario() -> tuple[bool, float]:
        bus = EventBus(handler_timeout=0.08)
        bus.start()
        seen_thread = {"offloaded": False, "finished": False}

        def blocking(_payload: dict[str, Any]) -> None:
            seen_thread["offloaded"] = threading.current_thread() is not threading.main_thread()
            time.sleep(0.25)
            seen_thread["finished"] = True

        bus.subscribe("test.sync", blocking)
        started = time.monotonic()
        bus.publish("test.sync", {"x": 1})
        await bus.drain()
        elapsed = time.monotonic() - started
        await bus.stop()
        return seen_thread["offloaded"], elapsed

    offloaded, elapsed = asyncio.run(scenario())
    assert offloaded is True
    assert elapsed < 0.22  # timeout fires while the worker thread is still sleeping


def test_probe_caps_parsed_streams(tmp_path: Path) -> None:
    from solune.config import Settings
    from solune.probe import MAX_PROBE_STREAMS, run_ffprobe

    payload = {
        "format": {"format_name": "matroska"},
        "streams": [{"index": i, "codec_type": "audio", "codec_name": "aac"} for i in range(300)],
    }
    payload_path = tmp_path / "probe-payload.json"
    payload_path.write_text(json.dumps(payload), encoding="utf-8")
    script = tmp_path / "many-probe.py"
    script.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        f"sys.stdout.write(open({str(payload_path)!r}, encoding='utf-8').read())\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    settings = Settings(data_dir=tmp_path / "probe-data", ffprobe=str(script))
    probe = asyncio.run(run_ffprobe(settings, tmp_path / "many.mkv"))
    assert probe is not None
    assert len(probe.streams) == MAX_PROBE_STREAMS
    assert len(probe.raw["streams"]) == MAX_PROBE_STREAMS


def test_intro_chapter_parser_rejects_non_finite_and_negative_values() -> None:
    from solune.intro_detect import parse_chapters

    payload = {
        "chapters": [
            {"tags": {"title": "Opening"}, "start_time": float("nan"), "end_time": 10.0},
            {"tags": {"title": "片头"}, "start_time": -5.0, "end_time": 10.0},
            {"tags": {"title": "片头曲"}, "start_time": "bad", "end_time": 5.0},
            {"tags": {"title": "片尾"}, "start_time": 20.0, "end_time": 30.0},
            {"tags": {"title": "Ending"}, "start_time": 1.0, "end_time": float("inf")},
        ]
    }
    segments = parse_chapters(payload)
    assert set(segments) == {"outro"}
    assert segments["outro"].start_ms == 20000
    assert segments["outro"].end_ms == 30000


def test_assistant_local_interpret_keeps_title_years_and_particles() -> None:
    from solune.subtitles_online import AssistantService

    service = AssistantService(SimpleNamespace())  # type: ignore[arg-type]
    title = service.local_interpret("2001太空漫游")
    assert title["yearFrom"] is None and title["yearTo"] is None
    assert title["keywords"] == ["2001太空漫游"]

    particle = service.local_interpret("哈利波特的魔法石")
    assert particle["keywords"] == ["哈利波特的魔法石"]

    spaced = service.local_interpret("2019年的科幻电影")
    assert spaced["yearFrom"] == 2019
    assert any("科幻" in keyword for keyword in spaced["keywords"])

    digits = service.local_interpret("20245")
    assert digits["yearFrom"] is None
    assert digits["keywords"] == ["20245"]


# --------------------------------------------------------------------------- #
# Party capacity / scanner checks / subtitle batching
# --------------------------------------------------------------------------- #


def test_party_per_user_room_limit(monkeypatch) -> None:
    import solune.party as party_module
    from solune.party import PartyCapacityError, PartyManager

    monkeypatch.setattr(party_module, "MAX_ROOMS_PER_USER", 2)
    manager = PartyManager()
    manager.create(user_id="u1", name="A", item_id="i1")
    manager.create(user_id="u1", name="A", item_id="i1")
    with pytest.raises(PartyCapacityError, match="上限"):
        manager.create(user_id="u1", name="A", item_id="i1")
    # Other users are unaffected by one user's per-user quota.
    other = manager.create(user_id="u2", name="B", item_id="i1")
    assert other.host_id == "u2"


def test_scanner_rejects_corrupt_new_media_and_keeps_valid_items(admin_client) -> None:
    tc = admin_client
    root = tc.tmp_path / "corrupt-library"  # type: ignore[attr-defined]
    root.mkdir()
    make_video(root / "正常电影.2024.mp4", duration=1.0)
    (root / "损坏电影.2024.mp4").write_bytes(b"not a real mp4 container")
    library, result = create_library_via_api(tc, "损坏文件库", "movie", root)
    assert result["failed"] >= 1
    assert result["new"] == 1
    items = top_items(tc, library["id"])
    assert len(items) == 1
    assert items[0]["title"].startswith("正常电影")


async def test_scanner_external_subtitle_sync_is_batched(bare_ctx, tmp_path: Path) -> None:
    from solune.scanner import FoundEntry, Scanner

    root = tmp_path / "batch-library"
    root.mkdir()
    targets: list[tuple[str, FoundEntry]] = []
    async with bare_ctx.sessionmaker() as session:
        library = Library(name="批量字幕", kind="movie")
        session.add(library)
        await session.flush()
        for index in range(6):
            video = root / f"movie-{index}.mp4"
            video.write_bytes(b"x")
            (root / f"movie-{index}.srt").write_text(
                "1\n00:00:00,000 --> 00:00:01,000\n字幕\n", encoding="utf-8"
            )
            item = MediaItem(library_id=library.id, kind="movie", title=f"电影 {index}")
            session.add(item)
            await session.flush()
            media_file = MediaFile(
                item_id=item.id,
                storage_id="local",
                root_path=str(root),
                rel_path=video.name,
                size=1,
                mtime=1.0,
            )
            session.add(media_file)
            await session.flush()
            targets.append(
                (
                    media_file.id,
                    FoundEntry(
                        storage_id="local",
                        root_path=str(root),
                        rel_path=video.name,
                        abs_path=str(video),
                        size=1,
                        mtime=1.0,
                    ),
                )
            )
        await session.commit()

    scanner = Scanner(bare_ctx)
    spec = SimpleNamespace(structure="single", kind="movie")
    with QueryCounter(bare_ctx.engine) as counter:
        await scanner._sync_external_subtitles_batch(spec, targets, {})  # type: ignore[arg-type]
    stream_queries = [
        sql
        for sql in counter.statements
        if "media_streams" in sql.lower() and sql.lstrip().upper().startswith("SELECT")
    ]
    assert len(stream_queries) == 1
    async with bare_ctx.sessionmaker() as session:
        rows = (await session.execute(select(MediaStream))).scalars().all()
        assert len(rows) == 6
        assert {row.language for row in rows} == {""}

    # A second pass updates in place rather than duplicating rows.
    await scanner._sync_external_subtitles_batch(spec, targets, {})  # type: ignore[arg-type]
    async with bare_ctx.sessionmaker() as session:
        assert len((await session.execute(select(MediaStream))).scalars().all()) == 6


# --------------------------------------------------------------------------- #
# Plugins / SDK / native contracts
# --------------------------------------------------------------------------- #


def test_webdav_root_url_uses_trailing_slash_for_collection(tmp_path: Path) -> None:
    from solune_storage_webdav import WebdavBackend

    backend = WebdavBackend({"url": "https://dav.test/dav"}, cache_root=tmp_path / "dav")
    assert backend._root_url("/Movies") == "https://dav.test/dav/Movies/"
    assert backend._root_url("Movies/") == "https://dav.test/dav/Movies/"
    assert backend._root_url("") == "https://dav.test/dav/"
    assert backend._root_url("https://dav.test/dav/Movies") == "https://dav.test/dav/Movies/"


def test_sdk_path_excludes_cover_descendants_and_download_locks_are_bounded(tmp_path: Path) -> None:
    from solune_plugin_sdk.storage import RemoteCacheBackend, RemoteFile, compile_excludes

    patterns = compile_excludes(["Extras/Deleted"])
    assert any(pattern.search("Extras/Deleted/ep1.mp4") for pattern in patterns)
    assert not any(pattern.search("Extras/Deleted2/ep1.mp4") for pattern in patterns)

    class FakeRemote(RemoteCacheBackend):
        def remote_exists(self, root_path: str) -> bool:
            return True

        def list_remote(self, root_path: str) -> list[RemoteFile]:
            return [
                RemoteFile("Extras/Deleted/ep1.mp4", "deleted", 4, 1.0),
                RemoteFile("keep.mp4", "keep", 4, 1.0),
            ]

        def download_remote(self, remote_id, root_path, rel_path, local_path) -> None:
            Path(local_path).write_bytes(b"DATA")

    backend = FakeRemote({}, cache_root=tmp_path / "remote-cache")
    found = list(backend.walk("/root", {"mp4"}, ["Extras/Deleted"]))
    assert [entry.rel_path for entry in found] == ["keep.mp4"]
    assert backend._download_locks == {}


def test_ai_chunking_preserves_numbered_webvtt_cues() -> None:
    from solune_ai_openai import split_vtt_chunks

    cue = "1\n00:00:01.000 --> 00:00:02.000\n" + ("字" * 1000)
    chunks = split_vtt_chunks("WEBVTT\n\n" + cue, max_chars=240)
    assert len(chunks) > 1
    assert all(len(chunk) <= 240 for chunk in chunks)
    assert all("1\n00:00:01.000 --> 00:00:02.000" in chunk for chunk in chunks)
    assert all("字" in chunk for chunk in chunks)
    assert sum(chunk.count("字") for chunk in chunks) == 1000


def test_opensubtitles_jwt_cache_is_scoped_to_account_config() -> None:
    from solune_subtitles_opensubtitles import OpenSubtitlesProvider

    class Response:
        status_code = 200

        def __init__(self, payload: dict[str, Any]) -> None:
            self._payload = payload

        def json(self) -> dict[str, Any]:
            return self._payload

    logins: list[dict[str, Any]] = []

    class Http:
        async def post(self, url: str, **kwargs: Any):
            logins.append(kwargs.get("json") or {})
            return Response({"token": f"jwt-{len(logins)}"})

    class Kv:
        def __init__(self) -> None:
            self.store: dict[str, str] = {}

        async def get(self, key: str):
            return self.store.get(key)

        async def set(self, key: str, value: str, ttl_seconds: int | None = None) -> None:
            self.store[key] = value

    ctx = SimpleNamespace(
        config={
            "enabled": True,
            "api_key": "key-1",
            "username": "user-a",
            "password": "pass-a",
            "base_url": "https://subs.test/api/v1",
        },
        http=Http(),
        kv=Kv(),
        logger=SimpleNamespace(warning=lambda *_a, **_k: None),
    )
    provider = OpenSubtitlesProvider(ctx)  # type: ignore[arg-type]
    assert asyncio.run(provider._login_jwt()) == "jwt-1"
    assert asyncio.run(provider._login_jwt()) == "jwt-1"
    ctx.config["username"] = "user-b"
    ctx.config["password"] = "pass-b"
    assert asyncio.run(provider._login_jwt()) == "jwt-2"
    assert len(logins) == 2
    assert {entry["username"] for entry in logins} == {"user-a", "user-b"}


def test_cast_discovery_rejects_loopback_and_link_local_targets() -> None:
    from solune.cast import _safe_device_host, parse_device_description

    assert _safe_device_host("127.0.0.1") is False
    assert _safe_device_host("169.254.169.254") is False
    assert _safe_device_host("localhost") is False
    assert _safe_device_host("192.168.1.5") is True

    xml = (
        "<root><device><friendlyName>TV</friendlyName><UDN>uuid:tv</UDN></device>"
        "<service><serviceType>urn:schemas-upnp-org:service:AVTransport:1</serviceType>"
        "<controlURL>/control</controlURL></service></root>"
    )
    assert parse_device_description(xml, "http://169.254.169.254/desc.xml") is None
    assert parse_device_description(xml, "http://192.168.1.5/desc.xml") is not None


def test_marketplace_blocks_unconfigured_loopback_and_link_local_download_urls() -> None:
    from solune.marketplace import MarketError, MarketplaceService

    ctx = SimpleNamespace(
        settings=SimpleNamespace(market_urls=["https://market.example/index.json"], market_mirrors=[])
    )
    service = MarketplaceService(ctx)  # type: ignore[arg-type]
    assert service._configured_market_hosts() == {"market.example"}
    for url in ("http://127.0.0.1:8000/plugin.zip", "http://169.254.169.254/latest.zip"):
        with pytest.raises(MarketError, match="受限网络"):
            asyncio.run(service._download_package({"download_url": url}))


def test_native_shell_and_ios_contracts_harden_timeout_and_main_thread_access() -> None:
    root = Path(__file__).resolve().parents[2]
    shell_js = (root / "native" / "shell" / "shell.js").read_text(encoding="utf-8")
    assert "timeoutResult" in shell_js and "Promise.race([" in shell_js
    assert "resolve({\n          ok: false,\n          code: 'timeout'" in shell_js
    ios = (root / "mobile" / "capacitor" / "ios" / "App" / "App" / "AppDelegate.swift").read_text(
        encoding="utf-8"
    )
    assert "soluneOnMain" in ios and "DispatchQueue.main.sync(execute: work)" in ios
    assert ios.count("soluneOnMain { self.webView?.url }") >= 5
    assert "Array(pageSegments.prefix(baseSegments.count)) == baseSegments" in ios
