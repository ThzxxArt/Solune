"""v0.1.15 kernel, plugin and API hardening regression tests."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import stat
import time
import zipfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import create_library_via_api, create_user_and_login, make_image, top_items, wait_job
from sqlalchemy import select

from solune_plugin_sdk import MetadataCandidate, MetadataResult


def _make_plugin_zip(plugin_id: str, version: str) -> bytes:
    manifest = f"""[plugin]
id = "{plugin_id}"
name = "Rollback Theme {version}"
version = "{version}"
solune_api = ">=1.0,<2.0"
type = ["capability"]
description = "rollback test"
authors = ["Tests"]
license = "MIT"

[[capabilities]]
point = "theme"
name = "rollback"

[capabilities.meta]
label = "Rollback"
tokens = {{ "--sol-gold" = "#38BDF8" }}
"""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("solune-plugin.toml", manifest)
    return buffer.getvalue()


# --------------------------------------------------------------------------- #
# Plugin DB / runtime / marketplace
# --------------------------------------------------------------------------- #


def test_plugin_db_parenthesized_table_lists_and_index_namespace():
    from solune.plugins.runtime import PluginDB

    db = PluginDB("v0115.guard", sessionmaker=None)
    assert db._prepare("SELECT * FROM ({p}notes)")
    assert db._prepare("SELECT * FROM ({p}notes n, {p}tags t) WHERE n.id = t.id")
    assert db._prepare("CREATE INDEX {p}idx_title ON {p}notes (title)")
    assert db._prepare("DROP INDEX {p}idx_title")
    assert db._prepare("SELECT * FROM {p}notes WHERE id IN (SELECT id FROM {p}notes)")
    for sql in (
        "SELECT * FROM ({p}notes, users)",
        "SELECT * FROM ({p}notes, main.libraries)",
        "SELECT * FROM (({p}notes, users))",
        "SELECT * FROM {p}notes JOIN (users) ON 1 = 1",
        "CREATE INDEX idx_shared ON {p}notes (title)",
        "CREATE UNIQUE INDEX idx_shared2 ON {p}notes (title)",
        "DROP INDEX ix_items_library_kind",
        "DROP INDEX IF EXISTS users_pk",
    ):
        with pytest.raises(PermissionError):
            db._prepare(sql)


@pytest.mark.asyncio
async def test_plugin_runtime_discover_skips_hidden_staging_directories(tmp_path):
    from solune.config import Settings
    from solune.context import AppContext

    settings = Settings(
        data_dir=tmp_path / "data",
        web_dist=tmp_path / "none-web",
        admin_dist=tmp_path / "none-admin",
        secret_key="discover-hidden-dirs-secret-key-0123456789",
    )
    settings.ensure_dirs()
    hidden = settings.plugins_dir / ".market-temp"
    hidden.mkdir()
    (hidden / "solune-plugin.toml").write_text(
        '[plugin]\nid = "hidden.staging"\nname = "Hidden"\nversion = "1.0.0"\nsolune_api = "*"\n',
        encoding="utf-8",
    )
    real = settings.plugins_dir / "visible-plugin"
    real.mkdir()
    (real / "solune-plugin.toml").write_text(
        '[plugin]\nid = "visible.dropin"\nname = "Visible"\nversion = "1.0.0"\nsolune_api = "*"\n',
        encoding="utf-8",
    )
    ctx = AppContext.create(settings)
    try:
        found = ctx.runtime.discover()
        assert "hidden.staging" not in found
        assert "visible.dropin" in found
    finally:
        await ctx.engine.dispose()


def test_marketplace_reload_failure_rolls_back_previous_version(admin_client, monkeypatch):
    from solune.marketplace import MarketError

    tc = admin_client
    ctx = tc.app.state.ctx
    service = ctx.marketplace
    plugin_id = "theme.v0115-rollback"
    v1 = _make_plugin_zip(plugin_id, "1.0.0")
    v2 = _make_plugin_zip(plugin_id, "2.0.0")
    state = {"version": "1.0.0"}
    monkeypatch.setattr(service, "_check_signature", lambda entry: None)

    async def fake_fetch(force: bool = False) -> dict[str, Any]:
        data = v1 if state["version"] == "1.0.0" else v2
        return {
            "name": "Rollback Market",
            "plugins": [
                {
                    "id": plugin_id,
                    "version": state["version"],
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "download_url": f"http://example.invalid/{state['version']}.zip",
                }
            ],
        }

    async def fake_download(entry: dict[str, Any]) -> bytes:
        return v1 if entry["version"] == "1.0.0" else v2

    monkeypatch.setattr(service, "fetch_index", fake_fetch)
    monkeypatch.setattr(service, "_download_package", fake_download)

    installed = tc.portal.call(service.install, plugin_id, "1.0.0")  # type: ignore[attr-defined]
    assert installed["ok"] is True and installed["version"] == "1.0.0"
    plugin_dir = ctx.settings.plugins_dir / plugin_id
    assert 'version = "1.0.0"' in (plugin_dir / "solune-plugin.toml").read_text(encoding="utf-8")

    original_reload = ctx.runtime.reload
    calls = {"count": 0}

    async def flaky_reload() -> Any:
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("simulated reload failure")
        return await original_reload()

    monkeypatch.setattr(ctx.runtime, "reload", flaky_reload)
    state["version"] = "2.0.0"
    with pytest.raises(MarketError):
        tc.portal.call(service.update, plugin_id)  # type: ignore[attr-defined]
    assert calls["count"] >= 2
    assert 'version = "1.0.0"' in (plugin_dir / "solune-plugin.toml").read_text(encoding="utf-8")
    info = next(p for p in tc.get("/api/v1/admin/plugins").json()["items"] if p["id"] == plugin_id)
    assert info["version"] == "1.0.0" and info["status"] == "running"
    assert not list(ctx.settings.plugins_dir.glob(".market-backup-*"))
    assert not list(ctx.settings.plugins_dir.glob(".market-*"))


@pytest.mark.asyncio
async def test_process_rpc_serialization_failure_leaves_no_pending_future(tmp_path):
    from solune.plugins.process import ProcessRpc

    class Stdin:
        def write(self, _data: bytes) -> None:
            raise AssertionError("must not write unserializable params")

        async def drain(self) -> None:  # pragma: no cover
            pass

    class Process:
        stdin = Stdin()
        returncode = None

    rpc = ProcessRpc("v0115.a", tmp_path, ["python"])
    rpc.process = Process()  # type: ignore[assignment]
    with pytest.raises(TypeError):
        await rpc.call("search", {"value": object()})
    assert rpc._pending == {}


# --------------------------------------------------------------------------- #
# Party / jobs / security
# --------------------------------------------------------------------------- #


def test_party_disconnect_closes_solo_host_socket_and_stale_detach_keeps_member():
    from solune.party import PartyManager

    class Socket:
        def __init__(self) -> None:
            self.closed: list[int] = []

        async def close(self, code: int = 1000) -> None:
            self.closed.append(code)

        async def send_text(self, _text: str) -> None:
            pass

    manager = PartyManager()
    room = manager.create(user_id="host-1", name="Host", item_id="item-1")
    ws = Socket()
    manager.attach(room.id, user_id="host-1", name="Host", websocket=ws)
    manager.detach(room.id, "host-1", websocket=object())
    assert "host-1" in manager.get(room.id).members
    assert asyncio.run(manager.disconnect_user("host-1")) == 1
    assert ws.closed == [4401]
    assert manager.get(room.id) is None


@pytest.mark.asyncio
async def test_job_cancel_while_waiting_for_type_semaphore_never_runs_handler(bare_ctx):
    from solune.events import EventBus
    from solune.jobs import JobQueue

    queue = JobQueue(bare_ctx.sessionmaker, EventBus())
    queue.QUEUE_SIZES = {"default": 2}
    started = asyncio.Event()
    release = asyncio.Event()
    calls: list[int] = []

    async def handler(payload: dict[str, Any], _ctx: Any) -> dict[str, Any]:
        calls.append(payload["n"])
        if payload["n"] == 1:
            started.set()
            await release.wait()
        return {"n": payload["n"]}

    queue.tasks.register("v0115.serial", handler, max_concurrent=1)
    first = await queue.submit("v0115.serial", {"n": 1}, queue="default")
    second = await queue.submit("v0115.serial", {"n": 2}, queue="default")
    await queue.start()
    try:
        await asyncio.wait_for(started.wait(), timeout=2.0)
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            row = await queue.get(second.id)
            if row is not None and row.status == "running":
                break
            await asyncio.sleep(0.02)
        assert (await queue.get(second.id)).status == "running"
        assert await queue.cancel(second.id) is True
        release.set()
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            first_row = await queue.get(first.id)
            second_row = await queue.get(second.id)
            if first_row.status == "succeeded" and second_row.status == "cancelled":
                break
            await asyncio.sleep(0.02)
        assert (await queue.get(first.id)).status == "succeeded"
        cancelled = await queue.get(second.id)
        assert cancelled.status == "cancelled" and cancelled.finished_at is not None
        assert calls == [1]
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_job_results_are_json_safe_and_errors_are_truncated(bare_ctx):
    from solune.events import EventBus
    from solune.jobs import JobQueue

    queue = JobQueue(bare_ctx.sessionmaker, EventBus())
    queue.QUEUE_SIZES = {"default": 2}

    async def good(_payload: dict[str, Any], _ctx: Any) -> dict[str, Any]:
        return {
            "path": Path("/tmp/example"),
            "when": datetime(2026, 1, 2, 3, 4, 5),
            "nan": float("nan"),
            "obj": object(),
            "items": {1},
        }

    async def bad(_payload: dict[str, Any], _ctx: Any) -> dict[str, Any]:
        raise RuntimeError("x" * 5000)

    queue.tasks.register("v0115.result", good)
    queue.tasks.register("v0115.error", bad)
    good_job = await queue.submit("v0115.result", {}, queue="default")
    bad_job = await queue.submit("v0115.error", {}, queue="default")
    await queue.start()
    try:
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            done_good = await queue.get(good_job.id)
            done_bad = await queue.get(bad_job.id)
            if done_good.status == "succeeded" and done_bad.status == "failed":
                break
            await asyncio.sleep(0.02)
        done_good = await queue.get(good_job.id)
        done_bad = await queue.get(bad_job.id)
        assert done_good.status == "succeeded" and done_good.error is None
        result = done_good.result
        json.dumps(result)
        assert result["path"] == "/tmp/example"
        assert result["when"].startswith("2026-01-02T03:04:05")
        assert result["nan"] is None
        assert isinstance(result["items"], list)
        assert done_bad.status == "failed"
        assert len(done_bad.error or "") <= 2000
    finally:
        await queue.stop()


def test_secret_file_creation_is_private_and_leaves_no_temp(tmp_path):
    from solune.config import Settings

    settings = Settings(data_dir=tmp_path / "secret-data")
    settings.ensure_dirs()
    first = settings.resolve_secret()
    assert first and settings.resolve_secret() == first
    assert stat.S_IMODE(settings.secret_file.stat().st_mode) == 0o600
    assert not list(settings.data_dir.glob(".secrets.key.*"))


# --------------------------------------------------------------------------- #
# Metadata / naming / probe / playback / search
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_metadata_result_hardening_candidate_preservation_and_timeout(bare_ctx, monkeypatch):
    from solune.metadata import PROVIDER_TIMEOUT_SECONDS
    from solune.models import MediaItem
    from solune.models import MetadataCandidate as CandidateRow
    from solune.plugins.registry import Registration

    ctx = bare_ctx
    async with ctx.sessionmaker() as session:
        item = MediaItem(kind="movie", title="原标题", status="needs_review", age_rating=18)
        session.add(item)
        await session.flush()
        info = MetadataResult(
            provider="test",
            external_id="v0115",
            title="新标题",
            overview="y" * 60_000,
            age_rating=12,
            ratings={"tmdb": float("nan"), "douban": 8.5},
            extra={
                "unsafe": object(),
                "nan": float("nan"),
                "big": "z" * 5000,
                "nested": {"ok": 1},
                "_hidden": 1,
            },
        )
        await ctx.metadata.apply_result(session, item, info, force=True)
        await session.commit()
        assert item.age_rating == 12
        assert len(item.overview) == 50_000
        assert item.title == "新标题"
        assert "_hidden" not in item.extra
        assert item.extra["nan"] is None
        assert len(item.extra["big"]) == 2000
        assert item.extra["nested"] == {"ok": 1}
        assert "object object" in item.extra["unsafe"]
        assert item.ratings == {"douban": 8.5}

        session.add(
            CandidateRow(
                item_id=item.id,
                provider="old",
                external_id="old-1",
                score=0.8,
                payload={"title": "旧候选"},
                status="pending",
            )
        )
        await session.commit()

    class EmptyProvider:
        name = "empty"

        async def search(self, query):
            return []

        async def fetch(self, candidate):
            return None

    class SlowProvider:
        name = "slow"

        async def search(self, query):
            await asyncio.sleep(1.0)
            return []

        async def fetch(self, candidate):
            return None

    ctx.registry.add(
        Registration(
            point="metadata.provider",
            name="empty",
            impl=EmptyProvider(),
            meta={"kinds": ["movie"], "languages": ["*"]},
            plugin_id="test.v0115.empty",
            priority=90,
        )
    )
    async with ctx.sessionmaker() as session:
        item = await session.get(MediaItem, item.id)
        assert await ctx.metadata.enrich(session, item) == "none"
        await session.commit()
        rows = (
            (await session.execute(select(CandidateRow).where(CandidateRow.item_id == item.id)))
            .scalars()
            .all()
        )
        assert [row.provider for row in rows] == ["old"]

    ctx.registry.remove_plugin("test.v0115.empty")
    monkeypatch.setattr("solune.metadata.PROVIDER_TIMEOUT_SECONDS", 0.05)
    assert PROVIDER_TIMEOUT_SECONDS > 0.05
    ctx.registry.add(
        Registration(
            point="metadata.provider",
            name="slow",
            impl=SlowProvider(),
            meta={"kinds": ["movie"], "languages": ["*"]},
            plugin_id="test.v0115.slow",
            priority=90,
        )
    )
    started = time.monotonic()
    async with ctx.sessionmaker() as session:
        item = await session.get(MediaItem, item.id)
        assert await ctx.metadata.enrich(session, item) == "none"
    assert time.monotonic() - started < 0.8
    ctx.registry.remove_plugin("test.v0115.slow")


def test_naming_normalization_parser_and_exif_orientation(tmp_path):
    from helpers import make_registry
    from PIL import Image

    from solune.metadata import title_similarity
    from solune.naming import (
        NameParser,
        fallback_title,
        is_special_dir,
        pinyin_index,
    )
    from solune.probe import read_image_info

    assert title_similarity("測試電影", "测试电影") == 1.0
    full, initials = pinyin_index("复仇者联盟 Avengers")
    assert "avengers" in full and "fczl" in initials
    assert fallback_title("电影（2024）1080p") == "电影"

    registry, _ = make_registry(["parser.zh"])
    parser = NameParser(registry)
    parsed = parser.parse("让子弹飞(2010)", "movie")
    assert (parsed.title, parsed.year) == ("让子弹飞", 2010)
    parsed = parser.parse("电影（2024）1080p", "movie")
    assert (parsed.title, parsed.year) == ("电影", 2024)
    assert is_special_dir("SP") and is_special_dir("特别篇") and not is_special_dir("Space")

    image_path = tmp_path / "rotated.jpg"
    image = Image.new("RGB", (100, 50), (200, 120, 60))
    exif = image.getexif()
    exif[274] = 6
    image.save(image_path, "JPEG", exif=exif)
    assert read_image_info(image_path) == {"width": 50, "height": 100}


def test_playback_explicit_quality_remux_wav_and_profile_validation():
    from solune.models import MediaFile
    from solune.playback import (
        BUILTIN_PROFILES,
        build_ffmpeg_args,
        collect_profiles,
        decide_playback,
    )

    profiles = {profile["id"]: dict(profile) for profile in BUILTIN_PROFILES}
    movie = MediaFile(
        id="v0115-movie",
        item_id="v0115-item",
        storage_id="local",
        root_path="/media",
        rel_path="movie.mkv",
        width=1920,
        height=1080,
        video_codec="h264",
        audio_codec="aac",
        container="mkv",
    )
    remux_caps = {
        "containers": ["mp4"],
        "videoCodecs": ["h264"],
        "audioCodecs": ["aac"],
        "hls": True,
        "maxWidth": 3840,
        "maxHeight": 2160,
    }
    low = decide_playback(movie, remux_caps, {"quality": "480p"}, profiles)
    assert low["mode"] == "transcode"
    assert low["profile"]["id"] == "480p" and low["videoCopy"] is False
    assert any(reason["code"] == "quality_profile" for reason in low["reasons"])

    capped = decide_playback(
        movie,
        {**remux_caps, "maxWidth": 1280, "maxHeight": 720},
        {"quality": "1080p"},
        profiles,
    )
    assert capped["mode"] == "transcode"
    assert capped["profile"]["maxHeight"] == 720
    args = build_ffmpeg_args(
        "ffmpeg",
        "in.mkv",
        Path("/tmp/hls"),
        mode="transcode",
        video_copy=False,
        audio_copy=False,
        profile=capped["_profileFull"],
        source_height=1080,
        source_width=1920,
        max_width=1280,
    )
    assert args[args.index("-vf") + 1] == "scale=1280:720"

    wav = MediaFile(
        id="v0115-wav",
        item_id="v0115-audio",
        storage_id="local",
        root_path="/media",
        rel_path="song.wav",
        width=0,
        height=0,
        video_codec="",
        audio_codec="pcm_s16le",
        container="wav",
    )
    direct_caps = {
        "containers": ["mp4"],
        "videoCodecs": ["h264"],
        "audioCodecs": ["wav"],
        "hls": True,
        "maxWidth": 3840,
        "maxHeight": 2160,
    }
    assert decide_playback(wav, direct_caps, {}, profiles)["mode"] == "direct"

    class Registry:
        def list(self, _point: str) -> list[Any]:
            return [
                SimpleNamespace(
                    name="bad-profile",
                    meta={
                        "max_height": "oops",
                        "maxrate_kbps": -5,
                        "crf": 999,
                        "preset": "../evil",
                        "audio_bitrate": "bad;rm",
                    },
                )
            ]

    profile = collect_profiles(Registry())["bad-profile"]
    assert profile["max_height"] == 1080
    assert profile["maxrate_kbps"] == 100
    assert profile["crf"] == 51
    assert profile["preset"] == "veryfast"
    assert profile["audio_bitrate"] == "160k"


@pytest.mark.asyncio
async def test_search_like_matches_json_escaped_chinese_aliases(bare_ctx):
    from solune.models import MediaItem

    async with bare_ctx.sessionmaker() as session:
        item = MediaItem(kind="movie", title="OnlyRomaji", aliases=["让子弹飞"], status="ready")
        session.add(item)
        await session.commit()
        rows = await bare_ctx.search._like_ids(session, "让子", 10)
        assert item.id in rows


def test_intro_chapter_classification_prefers_outro_theme():
    from solune.intro_detect import classify_chapter_title

    assert classify_chapter_title("Ending Theme") == "outro"
    assert classify_chapter_title("ED Theme") == "outro"
    assert classify_chapter_title("Opening") == "intro"
    assert classify_chapter_title("OP1") == "intro"


# --------------------------------------------------------------------------- #
# Plugins / API
# --------------------------------------------------------------------------- #


def test_notify_strict_malformed_response_ai_merge_and_assistant_fallback():
    from solune_ai_openai import merge_vtt_chunks
    from solune_notify_bark import BarkChannel
    from solune_notify_wecom import WecomChannel

    from solune.subtitles_online import AssistantService

    class Response:
        status_code = 200

        def json(self):
            return {"unexpected": True}

    class Http:
        async def post(self, *args, **kwargs):
            return Response()

    logger = SimpleNamespace(warning=lambda *a, **k: None, info=lambda *a, **k: None)
    bark_ctx = SimpleNamespace(config={"device_key": "k"}, http=Http(), logger=logger)
    assert asyncio.run(BarkChannel(bark_ctx).send("item.imported", {})) is False
    wecom_ctx = SimpleNamespace(config={"webhook_url": "http://wecom.test"}, http=Http(), logger=logger)
    assert asyncio.run(WecomChannel(wecom_ctx).send("item.imported", {})) is False

    merged = merge_vtt_chunks(["", "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n你好"])
    assert merged.startswith("WEBVTT") and merged.count("WEBVTT") == 1 and "你好" in merged

    class EmptyAssistant:
        async def interpret(self, _query: str):
            return {"keywords": [], "kinds": [], "genres": [], "explanation": "空"}

    class Registry:
        def list(self, _point: str):
            return [SimpleNamespace(name="empty-ai", impl=EmptyAssistant())]

    service = AssistantService(SimpleNamespace(registry=Registry()))
    interpreted = asyncio.run(service.interpret("科幻电影"))
    assert interpreted["provider"] == "local" and "movie" in interpreted["kinds"]


def test_webdav_dot_segment_and_smb_scandir_cleanup(tmp_path):
    from solune_storage_smb import SmbBackend
    from solune_storage_webdav import WebdavBackend

    backend = WebdavBackend(
        {"url": "https://dav.test/dav/root"}, cache_root=tmp_path / "webdav", client=SimpleNamespace()
    )
    for bad in (
        "https://dav.test/dav/root/../secret",
        "https://dav.test/dav/root/%2e%2e/secret",
        "https://dav.test/dav/root/%252e%252e/secret",
    ):
        with pytest.raises(ValueError):
            backend._root_url(bad)
    with pytest.raises(RuntimeError):
        backend.download_remote("https://dav.test/dav/root/../secret", "/", "x.mp4", tmp_path / "x.mp4")

    class Entry:
        name = "a.mp4"

        def is_dir(self) -> bool:
            return False

        def stat(self):
            return SimpleNamespace(st_size=10, st_mtime=123.0)

    class Iterator:
        def __init__(self) -> None:
            self.closed = False

        def __iter__(self):
            return iter([Entry()])

        def close(self) -> None:
            self.closed = True

    created: list[Iterator] = []

    class FakeFs:
        def scandir(self, _path: str, **kwargs):
            iterator = Iterator()
            created.append(iterator)
            return iterator

    smb = SmbBackend({"server": "nas", "share": "media"}, cache_root=tmp_path / "smb", fs=FakeFs())
    assert smb.remote_exists("/") is True
    files = smb.list_remote("/")
    assert [entry.rel_path for entry in files] == ["a.mp4"]
    assert created and all(iterator.closed for iterator in created)
    with pytest.raises(RuntimeError):
        smb.download_remote("\\\\nas\\media\\..\\secret", "/", "x.mp4", tmp_path / "x.mp4")


def test_admin_validation_error_does_not_echo_password(admin_client):
    tc = admin_client
    secret = "p" * 200
    response = tc.post("/api/v1/auth/login", json={"username": "admin", "password": secret})
    assert response.status_code == 422
    assert secret not in response.text
    assert "input" not in response.text


def test_api_key_invalidated_on_password_change_and_account_disable(admin_client):
    tc = admin_client
    created = tc.post("/api/v1/auth/me/api-keys", json={"name": "rotate"}).json()
    key = created["key"]
    headers = {"Authorization": f"Bearer {key}"}
    assert tc.get("/api/v1/libraries", headers=headers).status_code == 200
    changed = tc.post(
        "/api/v1/auth/me/password",
        json={"currentPassword": "solune-admin-123", "newPassword": "brand-new-password-1"},
    )
    assert changed.status_code == 200
    assert tc.get("/api/v1/libraries", headers=headers).status_code == 401
    tc.headers.update({"Authorization": f"Bearer {changed.json()['accessToken']}"})

    guest = create_user_and_login(tc, "v0115key", "v0115-key-pass-1")
    guest_key = tc.post(
        "/api/v1/auth/me/api-keys", json={"name": "guest-key"}, headers=guest["headers"]
    ).json()["key"]
    guest_headers = {"Authorization": f"Bearer {guest_key}"}
    assert tc.get("/api/v1/libraries", headers=guest_headers).status_code == 200
    assert tc.patch(f"/api/v1/admin/users/{guest['user']['id']}", json={"disabled": True}).status_code == 200
    assert tc.patch(f"/api/v1/admin/users/{guest['user']['id']}", json={"disabled": False}).status_code == 200
    assert tc.get("/api/v1/libraries", headers=guest_headers).status_code == 401


def test_last_admin_guards_handle_disabled_admins_and_combined_updates(admin_client):
    tc = admin_client
    created = tc.post(
        "/api/v1/admin/users",
        json={"username": "carol-admin", "password": "carol-pass-123", "role": "user"},
    )
    assert created.status_code == 200
    user_id = created.json()["user"]["id"]
    promoted = tc.patch(f"/api/v1/admin/users/{user_id}", json={"role": "admin", "disabled": True})
    assert promoted.status_code == 200, promoted.text
    assert promoted.json()["user"]["role"] == "admin" and promoted.json()["user"]["disabled"] is True
    # A disabled admin does not count as the last active admin and can be demoted/deleted.
    demoted = tc.patch(f"/api/v1/admin/users/{user_id}", json={"role": "user"})
    assert demoted.status_code == 200 and demoted.json()["user"]["role"] == "user"
    assert tc.patch(f"/api/v1/admin/users/{user_id}", json={"role": "admin"}).status_code == 200
    assert tc.patch(f"/api/v1/admin/users/{user_id}", json={"disabled": True}).status_code == 200
    assert tc.delete(f"/api/v1/admin/users/{user_id}").status_code == 200
    me = tc.get("/api/v1/auth/me").json()["user"]
    last = tc.patch(f"/api/v1/admin/users/{me['id']}", json={"role": "user"})
    assert last.status_code == 422 and last.json()["error"]["code"] == "last_admin"


def test_collection_positions_increment_and_item_metadata_event(admin_client, movie_library):
    tc = admin_client
    ctx = tc.app.state.ctx
    from solune.models import CollectionItem, MediaItem

    collection = tc.post("/api/v1/me/collections", json={"name": "位置测试"}).json()["collection"]
    item_ids: list[str] = []

    async def add_items() -> None:
        async with ctx.sessionmaker() as session:
            for title in ("位置条目 A", "位置条目 B"):
                item = MediaItem(kind="movie", title=title, status="ready")
                session.add(item)
                await session.flush()
                item_ids.append(item.id)
            await session.commit()

    tc.portal.call(add_items)  # type: ignore[attr-defined]
    for item_id in item_ids:
        response = tc.post(f"/api/v1/me/collections/{collection['id']}/items", json={"itemId": item_id})
        assert response.status_code == 200, response.text

    async def positions() -> list[int]:
        async with ctx.sessionmaker() as session:
            rows = (
                (
                    await session.execute(
                        select(CollectionItem)
                        .where(CollectionItem.collection_id == collection["id"])
                        .order_by(CollectionItem.position)
                    )
                )
                .scalars()
                .all()
            )
            return [row.position for row in rows]

    assert tc.portal.call(positions) == [0, 1]  # type: ignore[attr-defined]

    events: list[dict[str, Any]] = []

    async def on_metadata(payload: dict[str, Any]) -> None:
        events.append(payload)

    ctx.events.subscribe("item.metadata.updated", on_metadata)

    class Provider:
        name = "v0115-event"

        async def search(self, query):
            current = movie_library["item"]
            return [
                MetadataCandidate(
                    provider="v0115-event",
                    external_id="ev1",
                    title=current["title"],
                    year=current.get("year"),
                )
            ]

        async def fetch(self, candidate):
            return MetadataResult(
                provider="v0115-event",
                external_id="ev1",
                title="事件标题",
                year=2024,
                overview="事件简介",
            )

    from solune.plugins.registry import Registration

    ctx.registry.add(
        Registration(
            point="metadata.provider",
            name="v0115-event",
            impl=Provider(),
            meta={"kinds": ["movie"], "languages": ["*"]},
            plugin_id="test.v0115.event",
            priority=200,
        )
    )
    try:
        response = tc.post(f"/api/v1/admin/items/{movie_library['item']['id']}/enrich")
        assert response.status_code == 200 and response.json()["outcome"] == "applied"
        tc.portal.call(ctx.events.drain)  # type: ignore[attr-defined]
        assert any(
            event.get("itemId") == movie_library["item"]["id"]
            and event.get("title") == "事件标题"
            and event.get("outcome") == "applied"
            for event in events
        )
    finally:
        ctx.registry.remove_plugin("test.v0115.event")


@pytest.mark.asyncio
async def test_item_with_missing_library_is_inaccessible(bare_ctx):
    from solune.access import item_accessible
    from solune.models import MediaItem

    async with bare_ctx.sessionmaker() as session:
        item = MediaItem(kind="movie", title="孤立条目", age_rating=0)
        session.add(item)
        await session.commit()
        session.autoflush = False
        item.library_id = "gone-library"
        assert await item_accessible(session, item, None, public_only=True) is False


def test_photo_scan_reconciles_counts_and_cover_after_deletion(admin_client):
    tc = admin_client
    root = tc.tmp_path / "v0115-photos"  # type: ignore[attr-defined]
    album = root / "测试相册"
    first = album / "01.jpg"
    second = album / "02.jpg"
    make_image(first, size=(160, 120))
    make_image(second, size=(160, 120), color=(40, 90, 160))
    library, _result = create_library_via_api(tc, "相册计数", "photo", root)
    top = top_items(tc, library["id"])[0]
    item = tc.get(f"/api/v1/items/{top['id']}").json()["item"]
    assert item["extra"]["photoCount"] == 2
    first.unlink()
    scan = tc.post(f"/api/v1/admin/libraries/{library['id']}/scan", json={}).json()
    job = wait_job(tc, scan["jobId"])
    assert job["status"] == "succeeded"
    updated = tc.get(f"/api/v1/items/{top['id']}").json()["item"]
    assert updated["extra"]["photoCount"] == 1
    cover = updated["poster"] or ""
    assert cover.startswith("file:")
    photo_file_id = cover.split(":", 1)[1]
    assert tc.get(f"/api/v1/media/photos/{photo_file_id}").status_code == 200


def test_cli_create_admin_password_stdin_and_revokes_api_keys(tmp_path, monkeypatch):
    import sys

    from solune import cli
    from solune.config import Settings
    from solune.db import create_engine, create_sessionmaker
    from solune.models import ApiKey, User
    from solune.security import verify_password

    data_dir = tmp_path / "cli-stdin-data"
    settings = Settings(data_dir=data_dir)
    settings.ensure_dirs()

    monkeypatch.setattr(sys, "stdin", io.StringIO("first-password-1\n"))
    with pytest.raises(SystemExit) as created:
        cli.main(
            [
                "create-admin",
                "--username",
                "stdin-admin",
                "--password-stdin",
                "--data-dir",
                str(data_dir),
            ]
        )
    assert created.value.code == 0

    async def add_key() -> str:
        engine = create_engine(settings.async_db_url())
        maker = create_sessionmaker(engine)
        try:
            async with maker() as session:
                user = (
                    (await session.execute(select(User).where(User.username == "stdin-admin")))
                    .scalars()
                    .one()
                )
                session.add(ApiKey(user_id=user.id, name="cli-key", prefix="sn_test", key_hash="a" * 64))
                await session.commit()
                return user.id
        finally:
            await engine.dispose()

    user_id = asyncio.run(add_key())
    monkeypatch.setattr(sys, "stdin", io.StringIO("second-password-2"))
    with pytest.raises(SystemExit) as reset:
        cli.main(
            [
                "create-admin",
                "--username",
                "stdin-admin",
                "--password-stdin",
                "--data-dir",
                str(data_dir),
            ]
        )
    assert reset.value.code == 0

    async def verify() -> None:
        engine = create_engine(settings.async_db_url())
        maker = create_sessionmaker(engine)
        try:
            async with maker() as session:
                user = await session.get(User, user_id)
                assert user is not None and verify_password(user.password_hash, "second-password-2")
                keys = (
                    (await session.execute(select(ApiKey).where(ApiKey.user_id == user_id))).scalars().all()
                )
                assert keys == []
        finally:
            await engine.dispose()

    asyncio.run(verify())
    monkeypatch.setattr(sys, "stdin", io.StringIO("both-passwords\n"))
    with pytest.raises(SystemExit) as conflict:
        cli.main(
            [
                "create-admin",
                "--username",
                "stdin-admin",
                "--password",
                "inline-password",
                "--password-stdin",
                "--data-dir",
                str(data_dir),
            ]
        )
    assert conflict.value.code == 2


@pytest.mark.asyncio
async def test_external_subtitle_resolver_blocks_traversal_and_symlink_escape(tmp_path):
    from solune.api.media import resolve_external_subtitle_path
    from solune.models import MediaFile, MediaStream

    class FakeDb:
        def __init__(self, rows: dict[str, Any]) -> None:
            self.rows = rows

        async def get(self, _model: Any, key: str) -> Any:
            return self.rows.get(key)

    root = tmp_path / "extra-media"
    root.mkdir()
    cache = tmp_path / "cache"
    cache.mkdir()
    remote_root = tmp_path / "remote-cache"
    remote_root.mkdir()
    ctx = SimpleNamespace(
        settings=SimpleNamespace(cache_dir=cache),
        storages=SimpleNamespace(cache_root=remote_root),
    )
    local = MediaFile(id="f1", item_id="i1", storage_id="local", root_path=str(root), rel_path="movie.mkv")
    db = FakeDb(
        {
            "local-extra": SimpleNamespace(plugin_id="local"),
            "webdav": SimpleNamespace(plugin_id="storage.webdav"),
        }
    )

    def stream(path: str) -> MediaStream:
        return MediaStream(file_id="f1", idx=1, kind="subtitle", is_external=True, path=path, format="srt")

    inside = root / "movie.srt"
    inside.write_text("1\n00:00:00,000 --> 00:00:01,000\n你好\n", encoding="utf-8")
    assert await resolve_external_subtitle_path(ctx, local, stream("movie.srt"), db) == inside.resolve()
    assert await resolve_external_subtitle_path(ctx, local, stream(str(inside)), db) == inside.resolve()

    outside = tmp_path / "secret.srt"
    outside.write_text("secret", encoding="utf-8")
    assert await resolve_external_subtitle_path(ctx, local, stream("../secret.srt"), db) is None
    assert await resolve_external_subtitle_path(ctx, local, stream(str(outside)), db) is None
    link = root / "link.srt"
    link.symlink_to(outside)
    assert await resolve_external_subtitle_path(ctx, local, stream(str(link)), db) is None
    assert await resolve_external_subtitle_path(ctx, local, stream("link.srt"), db) is None

    online = cache / "subtitles" / "online" / "online.vtt"
    online.parent.mkdir(parents=True)
    online.write_text("WEBVTT\n", encoding="utf-8")
    assert await resolve_external_subtitle_path(ctx, local, stream(str(online)), db) == online.resolve()

    # Additional local storage rows (plugin_id="local") still resolve inside their own media root.
    extra_local = MediaFile(
        id="f-extra", item_id="i-extra", storage_id="local-extra", root_path=str(root), rel_path="movie.mkv"
    )
    assert await resolve_external_subtitle_path(ctx, extra_local, stream("movie.srt"), db) == inside.resolve()
    assert await resolve_external_subtitle_path(ctx, extra_local, stream(str(outside)), db) is None

    remote = MediaFile(id="f2", item_id="i2", storage_id="webdav", root_path="/dav", rel_path="movie.mkv")
    cached = remote_root / "webdav" / "movie.srt"
    cached.parent.mkdir(parents=True)
    cached.write_text("sub", encoding="utf-8")
    assert await resolve_external_subtitle_path(ctx, remote, stream(str(cached)), db) == cached.resolve()
    assert await resolve_external_subtitle_path(ctx, remote, stream(str(inside)), db) is None
    assert await resolve_external_subtitle_path(ctx, remote, stream("/dav/../../secret.srt"), db) is None
    assert await resolve_external_subtitle_path(ctx, remote, stream(str(inside)), FakeDb({})) is None


def test_ws_hub_forwards_scanned_and_imported_events_only_to_admins():
    from solune.ws import WsHub

    class Socket:
        def __init__(self) -> None:
            self.accepted = False
            self.messages: list[str] = []

        async def accept(self) -> None:
            self.accepted = True

        async def send_text(self, message: str) -> None:
            self.messages.append(message)

        async def close(self, code: int = 1000) -> None:
            pass

    hub = WsHub()
    admin = Socket()
    viewer = Socket()
    asyncio.run(hub.connect(admin, "admin-1", is_admin=True))  # type: ignore[arg-type]
    asyncio.run(hub.connect(viewer, "viewer-1"))  # type: ignore[arg-type]

    asyncio.run(hub._on_event("library.scanned", {"libraryId": "lib-1"}))
    asyncio.run(hub._on_event("item.imported", {"itemId": "item-1"}))
    asyncio.run(hub._on_event("item.metadata.updated", {"itemId": "item-1"}))
    asyncio.run(hub._on_event("playback.started", {"sessionId": "session-1"}))
    assert admin.accepted and viewer.accepted
    assert len(admin.messages) == 4
    assert len(viewer.messages) == 2
    viewer_events = [json.loads(message)["event"] for message in viewer.messages]
    assert viewer_events == ["item.metadata.updated", "playback.started"]
    assert {json.loads(message)["event"] for message in admin.messages} == {
        "library.scanned",
        "item.imported",
        "item.metadata.updated",
        "playback.started",
    }


def test_market_api_wraps_filesystem_errors(admin_client, monkeypatch):
    tc = admin_client
    ctx = tc.app.state.ctx

    async def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise OSError("disk unavailable")

    monkeypatch.setattr(ctx.marketplace, "list_plugins", broken)
    listed = tc.get("/api/v1/admin/market")
    assert listed.status_code == 502
    assert listed.json()["error"]["code"] == "market_unavailable"

    monkeypatch.setattr(ctx.marketplace, "install", broken)
    installed = tc.post("/api/v1/admin/market/install", json={"pluginId": "theme.demo"})
    assert installed.status_code == 422
    assert installed.json()["error"]["code"] == "market_error"

    monkeypatch.setattr(ctx.marketplace, "update", broken)
    updated = tc.post("/api/v1/admin/market/update", json={"pluginId": "theme.demo"})
    assert updated.status_code == 422 and updated.json()["error"]["code"] == "market_error"

    monkeypatch.setattr(ctx.marketplace, "uninstall", broken)
    removed = tc.post("/api/v1/admin/market/uninstall", json={"pluginId": "theme.demo"})
    assert removed.status_code == 422 and removed.json()["error"]["code"] == "market_error"
