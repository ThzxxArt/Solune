"""v0.1.23 kernel, API boundary, media robustness and client contract regression tests."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from conftest import create_user_and_login

from solune import party as party_module
from solune.api import auth as auth_api
from solune.config import Settings
from solune.metadata import _safe_extra_value
from solune.models import MediaItem
from solune.party import PartyCapacityError, PartyManager
from solune.probe import MAX_DB_INT, read_audio_tags, run_ffprobe
from solune_plugin_sdk import MetadataResult


def test_config_rejects_dot_base_path_segments(tmp_path: Path) -> None:
    assert Settings(data_dir=tmp_path / "data", base_path=" /solune/ ").base_path == "/solune"
    assert Settings(data_dir=tmp_path / "data", base_path="/").base_path == ""
    for bad in ("/a/./b", "/a/.", "/./a", "/a/../b", "/a//b"):
        with pytest.raises(ValueError):
            Settings(data_dir=tmp_path / "data", base_path=bad)


def test_request_id_is_bounded_and_sanitized(app_env) -> None:
    tc, _app, _tmp = app_env
    valid = tc.get("/healthz", headers={"X-Request-Id": "my-request-id"})
    assert valid.headers["x-request-id"] == "my-request-id"
    assert valid.headers["x-request-id"] == "my-request-id"

    for bad in ("bad id!", "x" * 200, "line\nbreak", "id,other"):
        response = tc.get("/healthz", headers={"X-Request-Id": bad})
        request_id = response.headers["x-request-id"]
        assert len(request_id) == 16
        assert all(ch in "0123456789abcdef" for ch in request_id)


def test_self_service_auth_preferences_api_keys_and_password_are_serialized(
    admin_client, monkeypatch
) -> None:
    tc = admin_client
    admin_headers = {"Authorization": f"Bearer {tc.admin_token}"}
    transport = httpx.ASGITransport(app=tc.app)

    async def concurrent_self_service() -> None:
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            results = await asyncio.gather(
                client.patch(
                    "/api/v1/auth/me", headers=admin_headers, json={"preferences": {"theme": "light"}}
                ),
                client.patch(
                    "/api/v1/auth/me", headers=admin_headers, json={"preferences": {"language": "en"}}
                ),
            )
            assert [response.status_code for response in results] == [200, 200]
            me = await client.get("/api/v1/auth/me", headers=admin_headers)
            assert me.status_code == 200
            prefs = me.json()["user"]["preferences"]
            assert prefs["theme"] == "light"
            assert prefs["language"] == "en"

            monkeypatch.setattr(auth_api, "MAX_API_KEYS_PER_USER", 2)
            created = await asyncio.gather(
                *(
                    client.post(
                        "/api/v1/auth/me/api-keys",
                        headers=admin_headers,
                        json={"name": f"并发密钥 {index}"},
                    )
                    for index in range(6)
                )
            )
            statuses = [response.status_code for response in created]
            assert statuses.count(200) == 2
            assert statuses.count(422) == 4
            assert all(
                response.json()["error"]["code"] == "api_key_limit"
                for response in created
                if response.status_code == 422
            )

    tc.portal.call(concurrent_self_service)

    guest = create_user_and_login(tc, "racer", "racer-password-1")
    guest_headers = guest["headers"]

    async def concurrent_password_change():
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await asyncio.gather(
                client.post(
                    "/api/v1/auth/me/password",
                    headers=guest_headers,
                    json={"currentPassword": "racer-password-1", "newPassword": "racer-password-2"},
                ),
                client.post(
                    "/api/v1/auth/me/password",
                    headers=guest_headers,
                    json={"currentPassword": "racer-password-1", "newPassword": "racer-password-3"},
                ),
            )

    changed = tc.portal.call(concurrent_password_change)
    changed_statuses = [response.status_code for response in changed]
    assert sorted(changed_statuses) == [200, 400]
    failed = next(response for response in changed if response.status_code == 400)
    assert failed.json()["error"]["code"] == "invalid_password"
    winner = next(response for response in changed if response.status_code == 200)
    assert winner.json()["accessToken"]


def test_party_room_capacity_is_bounded(admin_client, movie_library, monkeypatch) -> None:
    monkeypatch.setattr(party_module, "MAX_ROOMS", 2)
    manager = PartyManager()
    first = manager.create(user_id="u1", name="A", item_id="i1")
    manager.create(user_id="u1", name="A", item_id="i1")
    with pytest.raises(PartyCapacityError):
        manager.create(user_id="u1", name="A", item_id="i1")
    assert manager.close(first.id) is True
    manager.create(user_id="u1", name="A", item_id="i1")

    tc = admin_client
    ctx = tc.app.state.ctx
    ctx.party._rooms.clear()
    monkeypatch.setattr(party_module, "MAX_ROOMS", 1)
    item_id = movie_library["item"]["id"]
    first_response = tc.post("/api/v1/party", json={"itemId": item_id})
    assert first_response.status_code == 200, first_response.text
    overflow = tc.post("/api/v1/party", json={"itemId": item_id})
    assert overflow.status_code == 429
    assert overflow.json()["error"]["code"] == "party_capacity"


def test_admin_input_bounds_for_allowed_users_and_remote_paths(
    admin_client, tmp_path: Path, monkeypatch
) -> None:
    tc = admin_client
    root = tmp_path / "library-root"
    root.mkdir()
    base = {
        "name": "边界测试库",
        "kind": "movie",
        "paths": [{"rootPath": str(root)}],
    }
    long_id = tc.post(
        "/api/v1/admin/libraries",
        json={**base, "allowedUserIds": ["u" * 65]},
    )
    assert long_id.status_code == 422
    assert long_id.json()["error"]["code"] == "invalid_user"

    too_many = tc.post(
        "/api/v1/admin/libraries",
        json={**base, "allowedUserIds": [f"u{index}" for index in range(501)]},
    )
    assert too_many.status_code == 422
    assert too_many.json()["error"]["code"] == "validation_error"

    storage = tc.post(
        "/api/v1/admin/storages",
        json={
            "pluginId": "storage.webdav",
            "name": "路径校验远程存储",
            "config": {"url": "https://dav.example.com"},
        },
    )
    assert storage.status_code == 200, storage.text
    storage_id = storage.json()["storage"]["id"]
    try:
        for bad_path in ("/ok/../etc", "/ok\\evil", "/ok\x00evil"):
            rejected = tc.post(
                "/api/v1/admin/libraries",
                json={**base, "paths": [{"rootPath": bad_path, "storageId": storage_id}]},
            )
            assert rejected.status_code == 422, bad_path
            assert rejected.json()["error"]["code"] == "invalid_path"

        ctx = tc.app.state.ctx
        fake_backend = SimpleNamespace(exists=lambda root_path: root_path == "/ok", close=lambda: None)
        original = ctx.storages.backend_for

        def fake_backend_for(plugin_id, config=None, *, storage_id="local"):
            if plugin_id == "storage.webdav":
                return fake_backend
            return original(plugin_id, config, storage_id=storage_id)

        monkeypatch.setattr(ctx.storages, "backend_for", fake_backend_for)
        duplicate = tc.post(
            "/api/v1/admin/libraries",
            json={
                **base,
                "paths": [
                    {"rootPath": "//ok/./", "storageId": storage_id},
                    {"rootPath": "/ok", "storageId": storage_id},
                ],
            },
        )
        assert duplicate.status_code == 422
        assert duplicate.json()["error"]["code"] == "duplicate_path"
    finally:
        assert tc.delete(f"/api/v1/admin/storages/{storage_id}").status_code == 200


def test_probe_truncates_untrusted_metadata_and_audio_tag_numbers(tmp_path: Path, monkeypatch) -> None:
    script = tmp_path / "fake-ffprobe.py"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "payload = {\n"
        "  'format': {'format_name': 'customformat', 'duration': '1e20', 'bit_rate': '999999999999999999999'},\n"
        "  'streams': [\n"
        "    {'index': 0, 'codec_type': 'video', 'codec_name': 'v' * 200, 'profile': 'p' * 200,\n"
        "     'width': 1920, 'height': 1080, 'tags': {'language': 'l' * 200}},\n"
        "    {'index': 1, 'codec_type': 'audio', 'codec_name': 'a' * 200, 'profile': 'q' * 200,\n"
        "     'channels': 2, 'sample_rate': 48000, 'tags': {'language': 'm' * 200}},\n"
        "    {'index': 2, 'codec_type': 'subtitle', 'codec_name': 's' * 200,\n"
        "     'tags': {'language': 't' * 200}},\n"
        "  ],\n"
        "}\n"
        "sys.stdout.write(json.dumps(payload))\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    settings = Settings(ffprobe=str(script), data_dir=tmp_path / "data")
    long_path = tmp_path / ("sample." + "x" * 100)
    result = asyncio.run(run_ffprobe(settings, long_path))
    assert result is not None
    assert result.container == "x" * 32
    assert result.duration_ms == MAX_DB_INT
    assert result.bitrate == MAX_DB_INT
    assert result.video_codec == "v" * 32
    assert result.audio_codec == "a" * 32
    by_kind = {stream.kind: stream for stream in result.streams}
    assert len(by_kind["video"].codec) == 64
    assert len(by_kind["video"].profile) == 64
    assert len(by_kind["video"].language) == 32
    assert len(by_kind["audio"].codec) == 64
    assert len(by_kind["audio"].language) == 32
    assert len(by_kind["subtitle"].codec) == 64
    assert len(by_kind["subtitle"].format) == 16
    assert len(by_kind["subtitle"].language) == 32

    class FakeAudio:
        tags = {
            "title": "T" * 900,
            "artist": "5566",
            "tracknumber": "9" * 5000,
            "discnumber": "2/3",
            "date": "2024-05-01",
        }
        info = SimpleNamespace(length=1.5)

    monkeypatch.setattr("mutagen.File", lambda *args, **kwargs: FakeAudio())
    tags = read_audio_tags("fake.mp3")
    assert tags["title"] == "T" * 512
    assert tags["artist"] == "5566"
    assert tags["track"] is None
    assert tags["disc"] == 2
    assert tags["year"] == 2024
    assert tags["duration_ms"] == 1500


@pytest.mark.asyncio
async def test_metadata_extra_drops_private_keys_and_bounds_top_level(bare_ctx) -> None:
    cleaned = _safe_extra_value({"public": 1, "_private": 2, "nested": {"_secret": "x", "keep": 3}})
    assert cleaned == {"public": 1, "nested": {"keep": 3}}

    async with bare_ctx.sessionmaker() as session:
        item = MediaItem(kind="movie", title="Extra 测试", status="discovered")
        session.add(item)
        await session.flush()
        extra = {"nested": {"_hidden": "drop", "ok": 1}}
        extra.update({f"k{index}": index for index in range(150)})
        result = MetadataResult(provider="test-provider", title="Extra 测试", extra=extra)
        await bare_ctx.metadata.apply_result(session, item, result)
        await session.commit()
        stored = dict(item.extra)
        assert "_hidden" not in stored["nested"]
        assert stored["nested"]["ok"] == 1
        assert len(stored) == 100


def test_image_cache_eviction_never_deletes_inflight_tmp_files(tmp_path: Path) -> None:
    from solune.images import ImageService

    images_dir = tmp_path / "images"
    photos_dir = tmp_path / "photos"
    images_dir.mkdir()
    photos_dir.mkdir()
    service = ImageService(images_dir, photos_dir, max_bytes=10)
    old_jpg = photos_dir / "old_photo_md.jpg"
    old_jpg.write_bytes(b"a" * 10)
    inflight_tmp = photos_dir / "new_photo_md.jpg.123.456.tmp"
    inflight_tmp.write_bytes(b"b" * 10)
    os.utime(old_jpg, (200, 200))
    os.utime(inflight_tmp, (100, 100))
    service._enforce_cache_limit()
    assert inflight_tmp.exists()
    assert not old_jpg.exists()


def test_v0121_mobile_client_contracts_are_present() -> None:
    root = Path(__file__).resolve().parents[2]
    policy = (
        root
        / "mobile"
        / "capacitor"
        / "android"
        / "app"
        / "src"
        / "main"
        / "java"
        / "com"
        / "thzxxart"
        / "solune"
        / "ServerUrlPolicy.java"
    ).read_text(encoding="utf-8")
    for needle in (
        "uri.getPath()",
        "hasUnsafePathChars(decodedPath)",
        "hasDotSegment(decodedPath)",
        "Character.isISOControl(ch)",
    ):
        assert needle in policy, needle
    policy_tests = (
        root
        / "mobile"
        / "capacitor"
        / "android"
        / "app"
        / "src"
        / "test"
        / "java"
        / "com"
        / "thzxxart"
        / "solune"
        / "ServerUrlPolicyTest.java"
    ).read_text(encoding="utf-8")
    for needle in ("%2e%2e/admin", "%2E%2E", "solune%5cevil", "sol%20une"):
        assert needle in policy_tests, needle
    ios = (root / "mobile" / "capacitor" / "ios" / "App" / "App" / "AppDelegate.swift").read_text(
        encoding="utf-8"
    )
    for needle in (
        "var truncated = String(cleaned.prefix(120))",
        'while truncated.hasSuffix(".") || truncated.hasSuffix(" ")',
        "truncated.removeLast()",
        'return truncated.isEmpty ? "solune-download" : truncated',
    ):
        assert needle in ios, needle
