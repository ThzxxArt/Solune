"""v0.1.9 kernel and built-in plugin core regression tests."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import (
    create_library_via_api,
    create_user_and_login,
    get_item,
    make_image,
    make_mp3,
    top_items,
)

from solune_plugin_sdk import MetadataCandidate, MetadataResult, Plugin


class FakeResponse:
    def __init__(
        self,
        payload: Any = None,
        status_code: int = 200,
        *,
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
    ):
        self._payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload) if payload is not None else ""
        self.content = content if content is not None else self.text.encode("utf-8")
        self.headers = headers or {"content-type": "application/json"}

    def json(self) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeHttp:
    def __init__(self, handler):
        self.handler = handler
        self.calls: list[dict[str, Any]] = []

    @staticmethod
    def is_allowed(_url: str) -> bool:
        return True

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
# Plugin runtime, SQL guards, HTTP guard, jobs and caches
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_guarded_http_redirect_drops_query_params_and_cross_host_credentials():
    import httpx

    from solune.plugins.runtime import GuardedHttp

    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "allowed.example":
            return httpx.Response(302, headers={"location": "https://cdn.example/final?keep=1"})
        return httpx.Response(200, json={"ok": True})

    http = GuardedHttp("v019.http", ["allowed.example", "cdn.example"])
    await http.aclose()
    http._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        response = await http.get(
            "https://allowed.example/start",
            params={"api_key": "secret"},
            headers={"Authorization": "Bearer token", "X-Keep": "1"},
        )
    finally:
        await http.aclose()
    assert response.status_code == 200
    assert str(seen[0].url) == "https://allowed.example/start?api_key=secret"
    assert "api_key" not in seen[1].url.params
    assert seen[1].url.params.get("keep") == "1"
    assert "authorization" not in seen[1].headers
    assert seen[1].headers.get("x-keep") == "1"


@pytest.mark.asyncio
async def test_kv_and_metadata_cache_upserts_are_safe_under_concurrency(bare_ctx):
    from sqlalchemy import func, select

    from solune.models import KvCache, MetadataCache
    from solune.plugins.runtime import PluginKV

    kv = PluginKV("v019.concurrent", bare_ctx.sessionmaker)
    await asyncio.gather(*(kv.set("same", index) for index in range(16)))
    assert await kv.get("same") in range(16)
    async with bare_ctx.sessionmaker() as session:
        count = int(
            (
                await session.execute(
                    select(func.count()).select_from(KvCache).where(KvCache.plugin_id == "v019.concurrent")
                )
            ).scalar_one()
        )
    assert count == 1

    async def write_cache(index: int) -> None:
        async with bare_ctx.sessionmaker() as session:
            await bare_ctx.metadata.cache_set(session, "v019-cache", "p", {"n": index}, ttl_days=1)
            await session.commit()

    await asyncio.gather(*(write_cache(index) for index in range(8)))
    async with bare_ctx.sessionmaker() as session:
        data = await bare_ctx.metadata.cache_get(session, "v019-cache")
        count = int(
            (
                await session.execute(
                    select(func.count()).select_from(MetadataCache).where(MetadataCache.key == "v019-cache")
                )
            ).scalar_one()
        )
    assert isinstance(data, dict) and data["n"] in range(8)
    assert count == 1


@pytest.mark.asyncio
async def test_task_registry_blocks_cross_plugin_hijack_and_allows_own_replace(bare_ctx):
    tasks = bare_ctx.jobs.tasks

    async def handler(_payload: dict[str, Any], _progress: Any) -> dict[str, Any]:
        return {}

    async def replacement(_payload: dict[str, Any], _progress: Any) -> dict[str, Any]:
        return {"replaced": True}

    with pytest.raises(PermissionError):
        tasks.register("scan.library", handler, plugin_id="v019.evil")
    assert tasks.get("scan.library").plugin_id == "core"

    tasks.register("v019.job", handler, plugin_id="v019.owner")
    tasks.register("v019.job", replacement, plugin_id="v019.owner")
    assert tasks.get("v019.job").handler is replacement
    with pytest.raises(PermissionError):
        tasks.register("v019.job", handler, plugin_id="v019.other")


@pytest.mark.asyncio
async def test_job_cancel_serializes_with_claim_and_pending_message(bare_ctx):
    from solune.models import Job

    queue = bare_ctx.jobs
    job = await queue.submit("v019.never", {"a": 1})
    await queue._claim_lock.acquire()
    task = asyncio.create_task(queue.cancel(job.id))
    for _ in range(5):
        await asyncio.sleep(0)
    assert not task.done()
    async with bare_ctx.sessionmaker() as session:
        row = await session.get(Job, job.id)
        assert row is not None
        row.status = "running"
        await session.commit()
    queue._claim_lock.release()
    assert await asyncio.wait_for(task, timeout=1.0) is True
    assert job.id in queue._cancelled
    queue._cancelled.discard(job.id)

    pending = await queue.submit("v019.never", {"b": 2})
    assert await queue.cancel(pending.id) is True
    finished = await queue.get(pending.id)
    assert finished is not None and finished.status == "cancelled"
    assert finished.message == "已取消" and finished.finished_at is not None
    await bare_ctx.events.stop()


@pytest.mark.asyncio
async def test_runtime_enable_checks_api_compat_and_disable_clears_error(bare_ctx):
    from solune.models import PluginRecord
    from solune.plugins.runtime import DiscoveredPlugin, PluginState

    runtime = bare_ctx.runtime
    pid = "v019.incompat"
    manifest = {
        "plugin": {"id": pid, "name": "Incompat", "version": "0.1.0", "solune_api": ">=2.0"},
        "capabilities": [],
    }
    async with bare_ctx.sessionmaker() as session:
        record = PluginRecord(
            id=pid,
            version="0.1.0",
            enabled=False,
            manifest=manifest,
            permissions={},
            source="data-dir",
            status="disabled",
        )
        session.add(record)
        await session.commit()
    obj = Plugin()
    state = PluginState(record=record, manifest=manifest, plugin=obj, source="data-dir", status="disabled")
    runtime._states[pid] = state
    runtime._discovered[pid] = DiscoveredPlugin(
        manifest=manifest, source="data-dir", entry=None, path=None, obj=obj
    )
    enabled = await runtime.enable(pid)
    assert enabled.status == "error" and "incompatible" in (enabled.error or "")
    assert enabled.record.enabled is True
    disabled = await runtime.disable(pid)
    assert disabled.status == "disabled" and disabled.error is None
    async with bare_ctx.sessionmaker() as session:
        stored = await session.get(PluginRecord, pid)
        assert stored is not None
        assert stored.enabled is False and stored.status == "disabled" and stored.error is None


@pytest.mark.asyncio
async def test_runtime_serializes_concurrent_enable_and_reload_retries_errored_plugin(bare_ctx, monkeypatch):
    from solune.models import PluginRecord
    from solune.plugins.runtime import DiscoveredPlugin, PluginState

    class CountingPlugin(Plugin):
        def __init__(self) -> None:
            self.setups = 0

        async def setup(self, _ctx: Any) -> None:
            self.setups += 1
            await asyncio.sleep(0.02)

        async def on_enable(self) -> None:
            return None

    runtime = bare_ctx.runtime
    pid = "v019.slow"
    manifest = {
        "plugin": {"id": pid, "name": "Slow", "version": "0.1.0", "solune_api": ">=1.0,<2.0"},
        "capabilities": [],
    }
    async with bare_ctx.sessionmaker() as session:
        record = PluginRecord(
            id=pid,
            version="0.1.0",
            enabled=False,
            manifest=manifest,
            permissions={},
            source="data-dir",
            status="disabled",
        )
        session.add(record)
        await session.commit()
    obj = CountingPlugin()
    state = PluginState(record=record, manifest=manifest, plugin=obj, source="data-dir", status="disabled")
    runtime._states[pid] = state
    runtime._discovered[pid] = DiscoveredPlugin(
        manifest=manifest, source="data-dir", entry=None, path=None, obj=obj
    )

    results = await asyncio.gather(runtime.enable(pid), runtime.enable(pid))
    assert all(result.status == "running" for result in results)
    assert obj.setups == 1  # concurrent enable only starts the plugin once

    # An enabled plugin left in error is retried by reload (e.g. fixed manifest/transient failure).
    state.status = "error"
    state.error = "old failure"
    monkeypatch.setattr(
        runtime,
        "discover",
        lambda: {pid: DiscoveredPlugin(manifest=manifest, source="data-dir", entry=None, path=None, obj=obj)},
    )
    await runtime.reload()
    assert state.status == "running" and state.error is None and obj.setups == 2


@pytest.mark.asyncio
async def test_runtime_teardown_invalidates_plugin_storage_backends(bare_ctx):
    from solune.models import PluginRecord
    from solune.plugins.runtime import PluginState

    class Backend:
        def __init__(self) -> None:
            self.closed = 0

        def close(self) -> None:
            self.closed += 1

    backend = Backend()
    bare_ctx.storages._cache[("s1", "v019.storage", "cfg")] = backend
    state = PluginState(
        record=PluginRecord(id="v019.storage", version="0.1.0", source="data-dir"),
        manifest={},
        plugin=None,
        source="data-dir",
    )
    bare_ctx.runtime._teardown(state)
    assert backend.closed == 1
    assert not bare_ctx.storages._cache


@pytest.mark.asyncio
async def test_process_rpc_call_cancellation_cleans_pending_future(tmp_path):
    from solune.plugins.process import ProcessRpc
    from solune.plugins.sandbox import SandboxSpec

    worker = tmp_path / "worker.py"
    worker.write_text(
        "import json, sys, time\n"
        "for line in sys.stdin:\n"
        "    msg = json.loads(line)\n"
        "    if msg.get('method') == 'ping':\n"
        "        print(json.dumps({'id': msg['id'], 'result': 'pong'}), flush=True)\n"
        "    elif msg.get('method') == 'hang':\n"
        "        time.sleep(10)\n",
        encoding="utf-8",
    )
    command = [sys.executable, "worker.py"]
    manifest = {"plugin": {"id": "v019.rpc"}, "process": {"command": command, "sandbox": "none"}}
    sandbox = SandboxSpec.from_manifest(
        plugin_id="v019.rpc", manifest=manifest, cwd=tmp_path, command=command
    )
    rpc = ProcessRpc("v019.rpc", tmp_path, command, sandbox=sandbox)
    await rpc.start()
    try:
        task = asyncio.create_task(rpc.call("hang", {}, timeout=5.0))
        for _ in range(200):
            if rpc._pending:
                break
            await asyncio.sleep(0.01)
        assert rpc._pending
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert rpc._pending == {}
    finally:
        await rpc.close()


# --------------------------------------------------------------------------- #
# Scanner, music multi-disc, image/subtitle/media/storage
# --------------------------------------------------------------------------- #


def test_multidisc_directory_inference_parsing():
    from solune.scanner import _parse_disc_dir

    assert _parse_disc_dir("Disc 1") == 1
    assert _parse_disc_dir("CD 03") == 3
    assert _parse_disc_dir("第2碟") == 2
    assert _parse_disc_dir("第三盘") == 3
    assert _parse_disc_dir("Bonus") is None


def test_scanner_multidisc_dirs_keep_same_titled_tracks_separate(admin_client, ffmpeg_available):
    tc = admin_client
    if not ffmpeg_available:
        pytest.skip("ffmpeg is required")
    root = tc.tmp_path / "v019-multidisc"  # type: ignore[attr-defined]
    album_dir = root / "群星" / "双碟精选"
    make_mp3(album_dir / "Disc 1" / "01 Intro.mp3", title="Intro", artist="群星", album="双碟精选", track=1)
    make_mp3(album_dir / "Disc 2" / "01 Intro.mp3", title="Intro", artist="群星", album="双碟精选", track=1)
    library, result = create_library_via_api(tc, "v019多碟", "music", root)
    assert result["failed"] == 0
    tops = top_items(tc, library["id"])
    assert len(tops) == 1 and tops[0]["title"] == "双碟精选"
    album = get_item(tc, tops[0]["id"])
    assert [track["title"] for track in album["children"]] == ["Intro", "Intro"]
    assert [track["extra"]["disc"] for track in album["children"]] == [1, 2]
    assert [track["episodeNumber"] for track in album["children"]] == [1, 1]


def test_guess_language_tokens_and_local_walk_failures_preserve_scan(monkeypatch, tmp_path):
    import solune.storage as storage_module
    from solune.kinds import KindSpec
    from solune.scanner import Scanner, guess_language
    from solune.storage import LocalStorageBackend

    assert guess_language(".machine") == ""
    assert guess_language(".scene") == ""
    assert guess_language(".zh-Hans") == "zh-Hans"
    assert guess_language(".zh") == "zh-Hans"
    assert guess_language(".chs") == "zh-Hans"
    assert guess_language(".chi") == "zh-Hans"
    assert guess_language(".cht") == "zh-Hant"
    assert guess_language(".tc") == "zh-Hant"
    assert guess_language(".en") == "en"
    assert guess_language(".english") == "en"
    assert guess_language(".jpn") == "ja"
    assert guess_language("中文") == "zh-Hans"

    def fake_walk(top, followlinks=False, onerror=None):
        _ = top, followlinks
        if callable(onerror):
            onerror(OSError(13, "permission denied", str(top)))
        return iter(())

    monkeypatch.setattr(storage_module.os, "walk", fake_walk)
    backend = LocalStorageBackend()
    assert list(backend.walk(str(tmp_path), {"mp4"})) == []
    assert backend.last_walk_failures
    spec = KindSpec(kind="movie", library_kind="movie", label="电影", extensions=["mp4"])
    entries, failed = Scanner(SimpleNamespace(settings=SimpleNamespace()))._enumerate(
        spec, [("s1", str(tmp_path), [], backend)]
    )
    assert entries == [] and ("s1", str(tmp_path)) in failed


def test_photo_variant_stamp_and_subtitle_conversion_hardening(tmp_path):
    from solune.images import ImageService
    from solune.subtitles import _ass_time_to_vtt, ass_to_vtt, srt_to_ass

    service = ImageService(tmp_path / "images", tmp_path / "photos")
    photo = tmp_path / "photo.jpg"
    make_image(photo, size=(120, 90), color=(10, 20, 30))
    first = service.photo_variant("file-1", photo, "sm")
    assert first is not None and first.exists()
    stat = photo.stat()
    os.utime(photo, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    second = service.photo_variant("file-1", photo, "sm")
    assert second is not None and second.exists() and second != first

    assert _ass_time_to_vtt("0:00:nan") is None
    assert _ass_time_to_vtt("0:00:inf") is None
    ass = (
        "[Events]\n"
        "Dialogue: 0,0:00:nan,0:00:02.00,Default,,0,0,0,,bad\n"
        "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,ok\n"
    )
    output = ass_to_vtt(ass)
    assert "ok" in output and "bad" not in output
    converted = srt_to_ass("1\n00:00:01,000 --> 00:00:02,000\nhello\n", title="Safe\nEvil: yes")
    assert "Title: Safe Evil: yes" in converted and "\nEvil:" not in converted


def test_online_subtitle_filename_hash_and_assrt_download_metadata():
    from solune_subtitles_assrt import AssrtProvider, normalize_search

    from solune.subtitles_online import _online_subtitle_stem

    first = "r" * 200 + "A"
    second = "r" * 200 + "B"
    stem_a = _online_subtitle_stem("assrt", first, "file-1")
    stem_b = _online_subtitle_stem("assrt", second, "file-1")
    assert stem_a != stem_b and len(stem_a) <= 80 and len(stem_b) <= 80

    payload = {
        "sub": {
            "subs": [
                {
                    "id": 9,
                    "videoname": "Show",
                    "lang": {"desc": "简体"},
                    "filelist": [{"f": "e01.ass"}],
                }
            ]
        }
    }
    results = normalize_search(payload, {})
    assert results[0]["payload"]["language"] == "简体"
    assert results[0]["payload"]["release"] == "Show"

    def handler(method: str, url: str, kwargs: dict[str, Any]):
        _ = method, kwargs
        if url.endswith("/sub/detail"):
            return FakeResponse(
                {
                    "sub": {
                        "subs": [
                            {"id": 9, "filelist": [{"url": "https://assrt.test/e01.ass", "f": "e01.ass"}]}
                        ]
                    }
                }
            )
        return FakeResponse(None, content=b"SUB")

    provider = AssrtProvider(
        plugin_ctx({"enabled": True, "token": "t", "base_url": "https://assrt.test/v1"}, handler)
    )
    downloaded = asyncio.run(provider.download("9", results[0]["payload"]))
    assert downloaded["language"] == "简体" and downloaded["title"] == "Show"
    assert downloaded["content"] == b"SUB"


# --------------------------------------------------------------------------- #
# Playback, metadata, assistant, party and admin auth
# --------------------------------------------------------------------------- #


def test_playback_resolution_transcode_width_scale_and_range_guard(tmp_path):
    from starlette.requests import Request

    from solune.models import MediaFile
    from solune.playback import (
        BUILTIN_PROFILES,
        build_ffmpeg_args,
        decide_playback,
        file_stream_response,
    )

    profiles = {profile["id"]: dict(profile) for profile in BUILTIN_PROFILES}
    file = MediaFile(
        id="wide-file",
        item_id="wide-item",
        storage_id="local",
        root_path="/media",
        rel_path="wide.mkv",
        width=1920,
        height=1080,
        video_codec="h264",
        audio_codec="aac",
        container="mkv",
    )
    caps = {
        "containers": ["mp4"],
        "videoCodecs": ["h264"],
        "audioCodecs": ["aac"],
        "hls": True,
        "maxWidth": 1280,
        "maxHeight": 1080,
    }
    decision = decide_playback(file, caps, {}, profiles)
    assert decision["mode"] == "transcode"
    assert decision["reasons"][0]["code"] == "resolution_limit"
    assert decision["profile"]["id"] == "720p" and decision["_maxWidth"] == 1280

    args = build_ffmpeg_args(
        "ffmpeg",
        "in.mkv",
        Path("/tmp/hls"),
        mode="transcode",
        video_copy=False,
        audio_copy=False,
        profile=profiles["720p"],
        source_height=1080,
        source_width=1920,
        max_width=1280,
    )
    assert args[args.index("-vf") + 1] == "scale=1280:720"

    wide = build_ffmpeg_args(
        "ffmpeg",
        "in.mkv",
        Path("/tmp/hls"),
        mode="transcode",
        video_copy=False,
        audio_copy=False,
        profile={**profiles["480p"], "max_height": 480},
        source_height=800,
        source_width=1920,
        max_width=1280,
    )
    assert wide[wide.index("-vf") + 1] == "scale=1152:480"

    vaapi = build_ffmpeg_args(
        "ffmpeg",
        "in.mkv",
        Path("/tmp/hls"),
        mode="transcode",
        video_copy=False,
        audio_copy=False,
        profile=profiles["720p"],
        source_height=1080,
        source_width=1920,
        max_width=1280,
        video_encoder="h264_vaapi",
    )
    assert vaapi[vaapi.index("-vf") + 1] == "scale=1280:720,format=nv12,hwupload"

    video = tmp_path / "clip.bin"
    video.write_bytes(b"0123456789")

    def request_with_range(value: str) -> Request:
        return Request(
            {
                "type": "http",
                "method": "GET",
                "path": "/stream",
                "headers": [(b"range", value.encode("ascii"))],
                "query_string": b"",
                "scheme": "http",
                "server": ("test", 80),
                "client": ("127.0.0.1", 1234),
            }
        )

    assert file_stream_response(request_with_range("bytes=-"), video).status_code == 416


@pytest.mark.asyncio
async def test_metadata_apply_locked_year_and_preserves_existing_poster(bare_ctx):
    from solune.models import MediaItem

    async with bare_ctx.sessionmaker() as session:
        item = MediaItem(
            kind="movie",
            title="旧标题",
            status="needs_review",
            year=None,
            poster="oldposter",
            backdrop="oldbackdrop",
            locked=["year"],
            ratings={},
            genres=[],
            tags=[],
            countries=[],
            extra={},
        )
        session.add(item)
        await session.commit()
        await session.refresh(item)
        result = MetadataResult(
            provider="unit",
            external_id="e1",
            title="新标题",
            year=2024,
            premiere_date="2024-05-01",
            poster_url="file:///tmp/poster.jpg",
            backdrop_url="file:///tmp/backdrop.jpg",
            age_rating="bad",  # type: ignore[arg-type]
        )
        await bare_ctx.metadata.apply_result(session, item, result)
        await session.commit()
        refreshed = await session.get(MediaItem, item.id)
        assert refreshed is not None
        assert refreshed.title == "新标题"
        assert refreshed.year is None
        assert refreshed.premiere_date == "2024-05-01"
        assert refreshed.poster == "oldposter" and refreshed.backdrop == "oldbackdrop"
        assert refreshed.age_rating == 0
        assert await bare_ctx.metadata._download_image("file:///tmp/poster.jpg") is None


@pytest.mark.asyncio
async def test_assistant_normalizes_plugin_output_and_sorts_year_range():
    from solune.plugins.registry import ExtensionRegistry, Registration
    from solune.subtitles_online import AssistantService

    class WeirdAssistant:
        async def interpret(self, _query: str) -> dict[str, Any]:
            return {
                "keywords": "科幻",
                "kinds": "movie",
                "genres": ["动作", {"bad": 1}, True, "动作"],
                "yearFrom": "2024",
                "yearTo": 2018,
                "explanation": "x" * 900,
            }

    registry = ExtensionRegistry()
    registry.add(
        Registration(
            point="search.assistant", name="weird", impl=WeirdAssistant(), plugin_id="v019.assistant"
        )
    )
    normalized = await AssistantService(SimpleNamespace(registry=registry)).interpret("测试")
    assert normalized["keywords"] == ["科幻"]
    assert normalized["kinds"] == ["movie"] and normalized["genres"] == ["动作"]
    assert normalized["yearFrom"] == 2018 and normalized["yearTo"] == 2024
    assert len(normalized["explanation"]) == 500

    local = AssistantService(SimpleNamespace(registry=ExtensionRegistry())).local_interpret(
        "推荐 2022 2020 年的科幻电视剧"
    )
    assert local["yearFrom"] == 2020 and local["yearTo"] == 2022
    assert "series" in local["kinds"]


@pytest.mark.asyncio
async def test_party_multi_socket_membership_and_host_promotion():
    from solune.party import PartyManager

    class Socket:
        def __init__(self) -> None:
            self.sent: list[dict[str, Any]] = []

        async def send_text(self, text: str) -> None:
            self.sent.append(json.loads(text))

    manager = PartyManager()
    room = manager.create(user_id="u1", name="Host", item_id="item-1")
    host_one, host_two, guest = Socket(), Socket(), Socket()
    manager.attach(room.id, user_id="u1", name="Host", websocket=host_one)
    manager.attach(room.id, user_id="u1", name="Host", websocket=host_two)
    manager.attach(room.id, user_id="u2", name="Guest", websocket=guest)
    assert manager.member_socket_count(room.id, "u1") == 2

    remaining = manager.detach(room.id, "u1", websocket=host_one)
    assert remaining is room and "u1" in room.members and room.host_id == "u1"
    assert manager.member_socket_count(room.id, "u1") == 1
    await manager.broadcast(room, {"type": "chat", "text": "hi"})
    assert host_two.sent and guest.sent and not host_one.sent

    remaining = manager.detach(room.id, "u1", websocket=host_two)
    assert remaining is room and "u1" not in room.members
    assert room.host_id == "u2" and room.members["u2"].is_host is True
    assert manager.detach(room.id, "u2", websocket=guest) is None
    assert manager.get(room.id) is None


def test_admin_disable_revokes_refresh_tokens(admin_client):
    tc = admin_client
    guest = create_user_and_login(tc, "v019disable", "disable-pass-1234")
    login = tc.post("/api/v1/auth/login", json={"username": "v019disable", "password": "disable-pass-1234"})
    assert login.status_code == 200
    refresh_token = login.json()["refreshToken"]
    disabled = tc.patch(f"/api/v1/admin/users/{guest['user']['id']}", json={"disabled": True})
    assert disabled.status_code == 200
    assert tc.post("/api/v1/auth/refresh", json={"refreshToken": refresh_token}).status_code == 401
    assert tc.patch(f"/api/v1/admin/users/{guest['user']['id']}", json={"disabled": False}).status_code == 200
    assert tc.post("/api/v1/auth/refresh", json={"refreshToken": refresh_token}).status_code == 401


# --------------------------------------------------------------------------- #
# Built-in plugins
# --------------------------------------------------------------------------- #


def test_xml_guards_nfo_rating_choice_webdav_and_cast():
    from solune_metadata_nfo import parse_nfo
    from solune_storage_webdav import parse_multistatus

    from solune.cast import parse_device_description

    padding = " " * 9000
    assert parse_nfo(padding + "<!DOCTYPE x [<!ENTITY a 'b'>]><movie><title>X</title></movie>") == {}
    parsed = parse_nfo(
        "<movie><title>T</title><ratings><rating><value>bad</value></rating>"
        "<rating><value>8.2</value></rating></ratings></movie>"
    )
    assert parsed.get("rating") == 8.2

    with pytest.raises(ValueError):
        parse_multistatus(padding + "<!DOCTYPE x><d:multistatus xmlns:d='DAV:'/>", "https://dav.test/", "/")
    assert parse_device_description(padding + "<!DOCTYPE x><root/>", "http://192.168.1.2/desc.xml") is None


@pytest.mark.asyncio
async def test_bangumi_keeps_fetched_episodes_and_caches_subject():
    from solune_metadata_bangumi import BangumiProvider

    state = {"subjects": 0, "pages": []}

    def handler(method: str, url: str, kwargs: dict[str, Any]):
        _ = method
        if url.endswith("/v0/subjects/12"):
            state["subjects"] += 1
            return FakeResponse(
                {
                    "id": 12,
                    "name": "Frieren",
                    "name_cn": "芙莉莲",
                    "date": "2023-09-29",
                    "rating": {"score": 8.9},
                }
            )
        if url.endswith("/v0/episodes"):
            offset = int(kwargs["params"]["offset"])
            state["pages"].append(offset)
            if offset == 0:
                return FakeResponse(
                    {"data": [{"ep": index, "type": 0, "name_cn": f"第{index}集"} for index in range(1, 101)]}
                )
            raise RuntimeError("page 2 down")
        return FakeResponse(None, status_code=404)

    provider = BangumiProvider(plugin_ctx({"enabled": True, "base_url": "https://bgm.test"}, handler))
    candidate = MetadataCandidate(external_id="12")
    first = await provider.fetch(candidate)
    assert first is not None and len(first.episodes) == 100
    second = await provider.fetch(candidate)
    assert second is not None and len(second.episodes) == 100
    assert state["subjects"] == 1
    assert state["pages"].count(0) == 2


def test_dandanplay_overflow_and_ai_json_parsing_robustness():
    from solune_ai_openai import normalize_interpretation, parse_json_object
    from solune_danmaku_dandanplay import parse_comments

    comments = parse_comments(
        {
            "comments": [
                {"p": "1,inf,16777215,0", "m": "packed-inf-mode"},
                {"p": "1e999,1,0,0", "m": "inf-time"},
                {"p": "2,2,inf,0", "m": "inf-color"},
                {"t": 1.0, "m": float("inf"), "c": float("inf"), "content": "legacy-inf"},
            ]
        }
    )
    assert [entry["text"] for entry in comments] == ["packed-inf-mode", "inf-color", "legacy-inf"]
    assert comments[0]["mode"] == 1 and comments[1]["time"] == 2.0

    parsed = parse_json_object('模型输出：{"keywords": ["三体"], "kinds": ["series"]} 完毕')
    assert parsed is not None and parsed["keywords"] == ["三体"]
    normalized = normalize_interpretation(
        {
            "keywords": ["科幻", None, {"bad": 1}, True, "科幻"],
            "kinds": "series",
            "genres": ["冒险", {"bad": 1}, True, "冒险"],
            "yearFrom": float("nan"),
            "yearTo": "2024",
        }
    )
    assert normalized["keywords"] == ["科幻"]
    assert normalized["kinds"] == ["series"] and normalized["genres"] == ["冒险"]
    assert normalized["yearFrom"] is None and normalized["yearTo"] == 2024


def test_aliyun_refresh_token_persists_across_backend_instances(tmp_path):
    from solune_storage_cloud import AliyunAdapter

    tokens: list[str] = []

    class Response:
        status_code = 200

        def __init__(self, payload: dict[str, Any]) -> None:
            self._payload = payload

        def json(self) -> dict[str, Any]:
            return self._payload

    class Client:
        def post(self, url: str, **kwargs: Any):
            if "oauth/token" in url:
                refresh = kwargs["data"]["refresh_token"]
                tokens.append(refresh)
                index = len(tokens)
                return Response({"access_token": f"access-{index}", "refresh_token": f"rotated-{index}"})
            return Response({"items": [], "next_marker": ""})

        def get(self, *_args: Any, **_kwargs: Any):
            return Response({})

        def close(self) -> None:
            return None

    cache_root = tmp_path / "cache"
    config = {
        "refresh_token": "seed",
        "drive_id": "drive",
        "_cache_root": str(cache_root),
        "_storage_id": "s1",
    }
    first = AliyunAdapter(config, client=Client())
    first._ensure_token()
    assert tokens == ["seed"] and first._refresh_token == "rotated-1"

    second = AliyunAdapter(config, client=Client())
    second._ensure_token()
    assert tokens == ["seed", "rotated-1"]

    changed = AliyunAdapter({**config, "refresh_token": "new-seed"}, client=Client())
    changed._ensure_token()
    assert tokens[-1] == "new-seed"
