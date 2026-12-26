"""Regression tests for issues found during the full acceptance/system test pass."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from conftest import (
    create_library_via_api,
    get_item,
    make_image,
    make_mp3,
    make_video,
    top_items,
    wait_job,
)

from solune_plugin_sdk import MetadataCandidate


def test_ui_plugin_themes_are_not_duplicated_per_running_plugin(admin_client):
    ui = admin_client.get("/api/v1/plugins/ui").json()
    ids = [theme["id"] for theme in ui["themes"]]
    assert ids.count("aurora") == 1 and len(ids) == len(set(ids))


def test_media_kind_order_is_deterministic_regardless_of_registration_order():
    from solune.kinds import all_kinds
    from solune.plugins.registry import ExtensionRegistry, Registration

    def records(reverse: bool) -> list[Registration]:
        entries = [
            Registration(
                point="media.kind",
                name="movie",
                impl={},
                meta={"kind": "movie", "library_kind": "movie", "label": "电影", "order": 10},
                plugin_id="kinds.core",
                priority=60,
            ),
            Registration(
                point="media.kind",
                name="series",
                impl={},
                meta={"kind": "series", "library_kind": "series", "label": "电视剧", "order": 20},
                plugin_id="kinds.core",
                priority=60,
            ),
            Registration(
                point="media.kind",
                name="variety",
                impl={},
                meta={"kind": "variety", "library_kind": "variety", "label": "综艺", "order": 30},
                plugin_id="kinds.extra",
                priority=60,
            ),
        ]
        return list(reversed(entries)) if reverse else entries

    for reverse in (False, True):
        registry = ExtensionRegistry()
        for record in records(reverse):
            registry.add(record)
        assert [spec.label for spec in all_kinds(registry).values()] == ["电影", "电视剧", "综艺"]


def test_metadata_apply_candidate_commits_before_plugin_fetch(bare_ctx):
    import asyncio

    from solune.metadata import MetadataService

    service = MetadataService(bare_ctx)
    committed = {"value": False}

    class _Session:
        async def commit(self) -> None:
            committed["value"] = True

    class _Provider:
        async def fetch(self, _candidate: MetadataCandidate) -> None:
            assert committed["value"] is True, (
                "kernel write transaction must be committed before plugin fetch"
            )
            return None

    service.provider_impl = lambda _name: _Provider()  # type: ignore[method-assign]
    item = SimpleNamespace(title="测试", kind="movie", locked=[], status="discovered")
    candidate = MetadataCandidate(provider="p", external_id="1", title="测试")
    outcome = asyncio.run(service.apply_candidate(_Session(), item, candidate))  # type: ignore[arg-type]
    assert outcome == "none" and committed["value"] is True


def test_media_files_posters_marks_and_counts_respect_parental_limit(admin_client):
    tc = admin_client
    root = tc.tmp_path / "access-movies"  # type: ignore[attr-defined]
    folder = root / "家长控制电影 (2024)"
    folder.mkdir(parents=True)
    # A real movie so the item has a playable file; use the shared helper from conftest.
    from conftest import make_video

    make_video(folder / "家长控制电影.2024.1080p.mp4", duration=1.0)
    created = tc.post(
        "/api/v1/admin/libraries",
        json={"name": "家长控制库", "kind": "movie", "paths": [{"rootPath": str(root)}]},
    ).json()["library"]
    scan = tc.post(f"/api/v1/admin/libraries/{created['id']}/scan", json={"full": False})
    assert wait_job(tc, scan.json()["jobId"])["status"] == "succeeded"
    movie = get_item(tc, top_items(tc, created["id"])[0]["id"])
    file_id = movie["files"][0]["id"]
    tc.put(f"/api/v1/items/{movie['id']}/skip-marks/intro", json={"startMs": 0, "endMs": 500})
    tc.patch(f"/api/v1/admin/items/{movie['id']}", json={"ageRating": 18})

    user = tc.post(
        "/api/v1/admin/users",
        json={"username": "parental", "password": "parental-pass-123", "displayName": "家长控制"},
    ).json()["user"]
    token = tc.post(
        "/api/v1/auth/login",
        json={"username": "parental", "password": "parental-pass-123"},
    ).json()["accessToken"]
    tc.headers.update({"Authorization": f"Bearer {token}"})
    try:
        assert tc.patch("/api/v1/auth/me", json={"preferences": {"parentalMaxAge": 12}}).status_code == 200
        assert tc.get(f"/api/v1/items/{movie['id']}").status_code == 404
        assert tc.get(f"/api/v1/media/files/{file_id}/stream").status_code == 404
        assert tc.get(f"/api/v1/items/{movie['id']}/share-poster").status_code == 404
        assert tc.get(f"/api/v1/items/{movie['id']}/skip-marks").status_code == 404
        assert tc.post(f"/api/v1/items/{movie['id']}/skip-marks/auto").status_code == 404
        assert (
            tc.put(
                f"/api/v1/items/{movie['id']}/skip-marks/intro", json={"startMs": 0, "endMs": 100}
            ).status_code
            == 404
        )
        assert tc.delete(f"/api/v1/items/{movie['id']}/skip-marks/intro").status_code == 404
        # Library counts and totals hide the age-restricted item consistently.
        libs = tc.get("/api/v1/libraries").json()["items"]
        mine = next(entry for entry in libs if entry["id"] == created["id"])
        listing = tc.get(f"/api/v1/libraries/{created['id']}/items", params={"page_size": 100}).json()
        assert mine["itemCount"] == listing["total"] == 0
    finally:
        tc.headers.update({"Authorization": f"Bearer {tc.admin_token}"})  # type: ignore[attr-defined]
        tc.delete(f"/api/v1/admin/users/{user['id']}")


def test_cli_granian_runtime_dispatch(monkeypatch, tmp_path):
    from solune import cli

    calls: dict[str, Any] = {}

    class _FakeGranian:
        def __init__(self, target: str, **kwargs: Any) -> None:
            calls["target"] = target
            calls["kwargs"] = kwargs

        def serve(self) -> None:
            calls["served"] = True

    fake_module = ModuleType("granian")
    fake_module.Granian = _FakeGranian  # type: ignore[attr-defined]
    fake_constants = ModuleType("granian.constants")
    fake_constants.Interfaces = SimpleNamespace(ASGI="asgi")  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "granian", fake_module)
    monkeypatch.setitem(sys.modules, "granian.constants", fake_constants)
    data_dir = tmp_path / "granian"
    env_keys = (
        "SOLUNE_HOST",
        "SOLUNE_PORT",
        "SOLUNE_DATA_DIR",
        "SOLUNE_DB_URL",
        "SOLUNE_WEB_DIST",
        "SOLUNE_ADMIN_DIST",
        "SOLUNE_BASE_PATH",
        "SOLUNE_DEBUG",
    )
    saved_env = {key: os.environ.get(key) for key in env_keys}
    args = argparse.Namespace(
        host="127.0.0.1",
        port=18080,
        data_dir=str(data_dir),
        db_url=None,
        web_dist=None,
        admin_dist=None,
        server="granian",
        debug=False,
    )
    try:
        assert cli._cmd_serve(args) == 0
        assert calls["served"] is True
        assert calls["target"] == "solune.cli:granian_app"
        assert calls["kwargs"]["address"] == "127.0.0.1" and calls["kwargs"]["port"] == 18080
        assert calls["kwargs"]["factory"] is True and calls["kwargs"]["interface"] == "asgi"
        assert data_dir.exists() is False  # create_app/ensure_dirs runs inside the Granian worker
        assert sys.modules["granian"] is fake_module
        assert os.environ["SOLUNE_DATA_DIR"] == str(data_dir)
    finally:
        # Restore the real environment directly; using monkeypatch.delenv here would record the
        # mutated value as its undo target and leak SOLUNE_* settings into later tests.
        for key, value in saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    # Unsupported server names fail cleanly instead of silently falling back.
    args.server = "bogus"
    assert cli._cmd_serve(args) == 2

    # The ASGI factory delegates to create_app.
    sentinel = object()
    import solune.main as main_module

    monkeypatch.setattr(main_module, "create_app", lambda: sentinel)
    assert cli.granian_app() is sentinel


def test_collections_payload_exports_all_items_and_children_offset(admin_client):
    import asyncio

    from solune.models import Collection, CollectionItem, MediaItem, utcnow

    tc = admin_client
    me = tc.get("/api/v1/auth/me").json()["user"]

    async def seed() -> tuple[str, str]:
        async with tc.app.state.ctx.sessionmaker() as session:
            collection = Collection(user_id=me["id"], name="大合集", description="", created_at=utcnow())
            session.add(collection)
            await session.flush()
            parent = MediaItem(kind="photo", title="大相册", status="ready")
            session.add(parent)
            await session.flush()
            for index in range(5):
                session.add(
                    MediaItem(
                        kind="photo.image",
                        parent_id=parent.id,
                        title=f"图{index}",
                        sort_index=index,
                        status="ready",
                    )
                )
            for index in range(130):
                item = MediaItem(kind="movie", title=f"片{index}", status="ready")
                session.add(item)
                await session.flush()
                session.add(
                    CollectionItem(
                        collection_id=collection.id,
                        item_id=item.id,
                        position=index,
                        added_at=utcnow(),
                    )
                )
            await session.commit()
            return collection.id, parent.id

    collection_id, parent_id = asyncio.run(seed())
    detail = tc.get(f"/api/v1/me/collections/{collection_id}").json()["collection"]
    assert detail["itemCount"] == 130 and len(detail["items"]) == 130
    exported = tc.get(f"/api/v1/me/collections/{collection_id}/export").json()
    assert len(exported["items"]) == 130
    page = tc.get(f"/api/v1/items/{parent_id}/children", params={"offset": 2, "page_size": 2}).json()
    assert page["total"] == 5 and page["offset"] == 2
    assert [entry["title"] for entry in page["items"]] == ["图2", "图3"]


def test_native_shell_setup_pages_are_configurable():
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    shell_dir = root / "native/shell"
    shell_index = (shell_dir / "index.html").read_text(encoding="utf-8")
    shell_js = (shell_dir / "shell.js").read_text(encoding="utf-8")
    error_html = (shell_dir / "error.html").read_text(encoding="utf-8")
    error_js = (shell_dir / "error.js").read_text(encoding="utf-8")
    tauri_config = json.loads((root / "desktop/tauri/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))
    tauri_main = (root / "desktop/tauri/src-tauri/src/main.rs").read_text(encoding="utf-8")
    capacitor_config = (root / "mobile/capacitor/capacitor.config.ts").read_text(encoding="utf-8")
    android_activity = (
        root / "mobile/capacitor/android/app/src/main/java/com/thzxxart/solune/MainActivity.java"
    ).read_text(encoding="utf-8")
    android_manifest = (root / "mobile/capacitor/android/app/src/main/AndroidManifest.xml").read_text(
        encoding="utf-8"
    )
    android_gradle = (root / "mobile/capacitor/android/app/build.gradle").read_text(encoding="utf-8")
    ios_plist = (root / "mobile/capacitor/ios/App/App/Info.plist").read_text(encoding="utf-8")
    ios_podfile = (root / "mobile/capacitor/ios/App/Podfile").read_text(encoding="utf-8")

    assert "solune.serverUrl" in shell_js
    assert "params.has('setup')" in shell_js
    assert "http:" in shell_js and "https:" in shell_js
    assert "/healthz" in shell_js and "__soluneShell" in shell_js
    assert "AbortController" in shell_js and "SoluneNative" in shell_js
    assert "script-src 'self'" in shell_index and "<script>" not in shell_index
    assert "SoluneNative" in error_js and "index.html?setup=1" in error_js
    assert "Content-Security-Policy" in error_html and "<script>" not in error_html
    assert tauri_config["build"]["frontendDist"] == "../../../native/shell"
    assert tauri_config["app"]["windows"] == []
    assert "icons/icon.ico" in tauri_config["bundle"]["icon"]
    assert (root / "desktop/tauri/src-tauri/icons/icon.ico").is_file()
    assert "on_navigation" in tauri_main and "on_new_window" in tauri_main
    assert "切换服务器" in tauri_main and "classify_navigation" in tauri_main
    assert "webDir: '../../native/shell'" in capacitor_config
    assert "errorPath: 'error.html'" in capacitor_config
    assert "androidScheme: 'http'" in capacitor_config
    assert "SoluneMobile/0.1.18 iOS" in capacitor_config
    assert "SoluneNative" in android_activity
    assert "ServerUrlPolicy" in android_activity
    assert "setServerUrl" in android_activity and "setErrorPath" in android_activity
    assert "OnBackPressedDispatcher" in android_activity
    assert "saveFile" in android_activity and "openExternal" in android_activity
    assert (
        root / "mobile/capacitor/android/app/src/main/java/com/thzxxart/solune/ServerUrlPolicy.java"
    ).is_file()
    assert (
        root / "mobile/capacitor/android/app/src/test/java/com/thzxxart/solune/ServerUrlPolicyTest.java"
    ).is_file()
    assert "solune-tray" in tauri_main and "show_menu_on_left_click" in tauri_main
    assert 'android:allowBackup="false"' in android_manifest
    assert 'android:usesCleartextTraffic="true"' in android_manifest
    assert 'versionName "0.1.18"' in android_gradle
    assert "NSAllowsArbitraryLoads" in ios_plist and "<string>audio</string>" in ios_plist
    assert "CapacitorBrowser" in ios_podfile
    assert "initialization_script" in tauri_main and "__SOLUNE_SHELL__" in tauri_main
    assert "SoluneFilePlugin" in (root / "mobile/capacitor/ios/App/App/AppDelegate.swift").read_text(
        encoding="utf-8"
    )
    assert "MainViewController" in (
        root / "mobile/capacitor/ios/App/App/Base.lproj/Main.storyboard"
    ).read_text(encoding="utf-8")


def test_admin_review_offset_and_dynamic_job_types(admin_client):
    import asyncio

    from solune.models import MediaItem

    tc = admin_client

    async def seed() -> None:
        async with tc.app.state.ctx.sessionmaker() as session:
            for index in range(3):
                session.add(
                    MediaItem(
                        kind="movie",
                        title=f"待确认 {index}",
                        status="needs_review",
                    )
                )
            await session.commit()

    asyncio.run(seed())
    first = tc.get("/api/v1/admin/review", params={"limit": 1}).json()
    second = tc.get("/api/v1/admin/review", params={"limit": 1, "offset": 1}).json()
    assert first["total"] == 3 and second["total"] == 3
    assert len(first["items"]) == len(second["items"]) == 1
    assert first["items"][0]["item"]["id"] != second["items"][0]["item"]["id"]
    jobs = tc.get("/api/v1/admin/jobs").json()
    assert "scan.library" in jobs["types"]


# --------------------------------------------------------------------------- #
# Production hardening pass: data integrity, public share media, plugin runtime
# --------------------------------------------------------------------------- #


def test_admin_item_locked_year_library_excludes_and_storage_in_use(admin_client, movie_library):
    import asyncio

    from solune.models import Library, MediaFile, MediaItem, Storage

    tc = admin_client
    item = movie_library["item"]
    patched = tc.patch(
        f"/api/v1/admin/items/{item['id']}",
        json={"locked": ["title", "overview"], "year": 2001},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["item"]["locked"] == ["title", "overview"]
    listing = tc.get("/api/v1/admin/items", params={"q": item["title"]}).json()
    row = next(entry for entry in listing["items"] if entry["id"] == item["id"])
    assert row["locked"] == ["title", "overview"]
    # Editing through the admin UI sends the row's locked list back and can clear year explicitly.
    edited = tc.patch(
        f"/api/v1/admin/items/{item['id']}",
        json={"title": "改标题", "locked": row["locked"], "year": None},
    )
    assert edited.status_code == 200
    detail = get_item(tc, item["id"])
    assert detail["title"] == "改标题" and detail["year"] is None
    assert detail["locked"] == ["title", "overview"]
    # Omitting year keeps it; setting a new year persists.
    tc.patch(f"/api/v1/admin/items/{item['id']}", json={"year": 1999})
    tc.patch(f"/api/v1/admin/items/{item['id']}", json={"overview": "只改简介"})
    assert get_item(tc, item["id"])["year"] == 1999

    # Updating library paths without an explicit exclude list preserves existing patterns.
    root = tc.tmp_path / "exclude-lib"  # type: ignore[attr-defined]
    root.mkdir()
    created = tc.post(
        "/api/v1/admin/libraries",
        json={
            "name": "排除测试库",
            "kind": "movie",
            "paths": [{"rootPath": str(root), "exclude": ["*.tmp", "  "]}],
        },
    ).json()["library"]
    assert created["paths"][0]["exclude"] == ["*.tmp"]
    invalid = tc.post(
        "/api/v1/admin/libraries",
        json={"name": "空路径库", "kind": "movie", "paths": [{"rootPath": "   "}]},
    )
    assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "invalid_path"
    kept = tc.patch(
        f"/api/v1/admin/libraries/{created['id']}",
        json={"paths": [{"rootPath": str(root)}]},
    ).json()["library"]
    assert kept["paths"][0]["exclude"] == ["*.tmp"]
    changed = tc.patch(
        f"/api/v1/admin/libraries/{created['id']}",
        json={"paths": [{"rootPath": str(root), "exclude": ["*.bak"]}]},
    ).json()["library"]
    assert changed["paths"][0]["exclude"] == ["*.bak"]

    # A storage referenced by historical MediaFile rows must not cause a 500 on delete.
    async def seed_remote_file() -> None:
        async with tc.app.state.ctx.sessionmaker() as session:
            session.add(Storage(id="remote-x", plugin_id="storage.webdav", name="Remote", config={}))
            session.add(Library(id="lib-remote-x", name="Remote Lib", kind="movie"))
            session.add(
                MediaItem(id="item-remote-x", library_id="lib-remote-x", kind="movie", title="Remote")
            )
            await session.flush()
            session.add(
                MediaFile(
                    item_id="item-remote-x",
                    storage_id="remote-x",
                    root_path="/remote",
                    rel_path="movie.mp4",
                )
            )
            await session.commit()

    asyncio.run(seed_remote_file())
    blocked = tc.delete("/api/v1/admin/storages/remote-x")
    assert blocked.status_code == 422
    assert blocked.json()["error"]["code"] == "storage_in_use"


def test_collection_import_accepts_large_payload_and_dedupes(admin_client, movie_library):
    tc = admin_client
    item = movie_library["item"]
    items = [{"itemId": item["id"], "title": item["title"]} for _ in range(501)]
    imported = tc.post(
        "/api/v1/me/collections/import",
        json={"name": "大导入片单", "items": items},
    )
    assert imported.status_code == 200, imported.text
    payload = imported.json()
    assert payload["matched"] == 1 and payload["itemsTotal"] == 501
    assert payload["collection"]["itemCount"] == 1


def test_scanner_indexes_series_albums_and_photo_albums(admin_client, ffmpeg_available):
    if not ffmpeg_available:
        pytest.skip("ffmpeg is required")
    tc = admin_client
    tmp: Path = tc.tmp_path  # type: ignore[attr-defined]

    music_root = tmp / "search-music"
    make_mp3(
        music_root / "星尘" / "深空" / "01 序曲.mp3",
        title="序曲",
        artist="星尘",
        album="深空",
        track=1,
    )
    music_library, _ = create_library_via_api(tc, "搜索音乐库", "music", music_root)
    album = get_item(tc, top_items(tc, music_library["id"])[0]["id"])
    for query in ("深空", "星尘"):
        hits = tc.get("/api/v1/search", params={"q": query}).json()["items"]
        assert any(entry["id"] == album["id"] for entry in hits), (query, hits)

    series_root = tmp / "search-series"
    season = series_root / "迷雾剧场" / "Season 1"
    season.mkdir(parents=True)
    make_video(season / "迷雾剧场.S01E01.1080p.mp4", duration=1.0)
    series_library, _ = create_library_via_api(tc, "搜索剧集库", "series", series_root)
    series = get_item(tc, top_items(tc, series_library["id"])[0]["id"])
    series_hits = tc.get("/api/v1/search", params={"q": "迷雾剧场"}).json()["items"]
    assert any(entry["id"] == series["id"] for entry in series_hits)

    photo_root = tmp / "search-photos"
    make_image(photo_root / "秘密相册" / "01 清晨.jpg", size=(320, 240))
    photo_library, _ = create_library_via_api(tc, "搜索图片库", "photo", photo_root)
    photo_album = get_item(tc, top_items(tc, photo_library["id"])[0]["id"])
    photo_hits = tc.get("/api/v1/search", params={"q": "秘密相册"}).json()["items"]
    assert any(entry["id"] == photo_album["id"] for entry in photo_hits)


def test_plugin_restart_retries_error_and_reload_tracks_changes(admin_client):
    import shutil

    tc = admin_client
    data_dir: Path = tc.tmp_path / "data"  # type: ignore[attr-defined]
    plugin_dir = data_dir / "plugins" / "demo-reload"
    plugin_dir.mkdir(parents=True)
    manifest_path = plugin_dir / "solune-plugin.toml"

    def render(version: str, name: str, label: str) -> str:
        return f"""
[plugin]
id = "demo.reload"
name = "{name}"
version = "{version}"
solune_api = ">=1.0,<2.0"
type = ["capability"]
description = "reload demo"

[[capabilities]]
point = "media.kind"
name = "podcast"

[capabilities.meta]
kind = "podcast"
library_kind = "podcast"
label = "{label}"
icon = "mic"
structure = "album"
extensions = ["mp3"]
"""

    manifest_path.write_text(render("0.1.0", "播客一", "播客一"), encoding="utf-8")
    reloaded = tc.post("/api/v1/admin/plugins/reload")
    assert reloaded.status_code == 200
    item = next(p for p in reloaded.json()["items"] if p["id"] == "demo.reload")
    assert item["status"] == "disabled" and item["version"] == "0.1.0"
    assert tc.post("/api/v1/admin/plugins/demo.reload/enable").json()["item"]["status"] == "running"

    # Editing the manifest and rescanning restarts the running plugin with new metadata.
    manifest_path.write_text(render("0.2.0", "播客二", "播客二"), encoding="utf-8")
    reloaded = tc.post("/api/v1/admin/plugins/reload")
    item = next(p for p in reloaded.json()["items"] if p["id"] == "demo.reload")
    assert item["version"] == "0.2.0" and item["name"] == "播客二" and item["status"] == "running"
    kinds = tc.get("/api/v1/libraries").json()["kinds"]
    assert any(k["libraryKind"] == "podcast" and k["label"] == "播客二" for k in kinds)

    # Removing the drop-in directory and rescanning removes the plugin cleanly.
    shutil.rmtree(plugin_dir)
    reloaded = tc.post("/api/v1/admin/plugins/reload")
    assert all(p["id"] != "demo.reload" for p in reloaded.json()["items"])
    assert all(e["pluginId"] != "demo.reload" for e in tc.get("/api/v1/admin/plugins").json()["extensions"])


@pytest.mark.asyncio
async def test_runtime_restart_retries_errored_plugin(bare_ctx):
    from solune.models import PluginRecord
    from solune.plugins.runtime import DiscoveredPlugin, PluginState
    from solune_plugin_sdk import Plugin

    calls: list[str] = []

    class FlakyPlugin(Plugin):
        async def setup(self, ctx):
            calls.append("setup")

        async def on_enable(self):
            calls.append("enable")

    manifest = {
        "plugin": {"id": "demo.flaky", "name": "Flaky", "version": "0.1.0", "solune_api": "*"},
        "capabilities": [],
    }
    async with bare_ctx.sessionmaker() as session:
        record = PluginRecord(
            id="demo.flaky",
            version="0.1.0",
            enabled=True,
            manifest=manifest,
            permissions={},
            source="data-dir",
            status="error",
            error="boom",
        )
        session.add(record)
        await session.commit()
    plugin_obj = FlakyPlugin()
    state = PluginState(
        record=record, manifest=manifest, plugin=plugin_obj, source="data-dir", status="error", error="boom"
    )
    bare_ctx.runtime._states["demo.flaky"] = state
    bare_ctx.runtime._discovered["demo.flaky"] = DiscoveredPlugin(
        manifest=manifest, source="data-dir", entry=None, path=None, obj=plugin_obj
    )
    restarted = await bare_ctx.runtime.restart("demo.flaky")
    assert restarted.status == "running" and calls == ["setup", "enable"]


def test_guarded_http_rejects_redirect_to_unlisted_host():
    import asyncio

    import httpx

    from solune.plugins.runtime import GuardedHttp

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": "https://evil.example/secret"})
        if request.url.path == "/redirect":
            return httpx.Response(302, headers={"location": "/final"})
        return httpx.Response(200, json={"ok": True})

    async def run() -> None:
        http = GuardedHttp("demo.redirect", ["allowed.example"])
        await http.aclose()
        http._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        with pytest.raises(PermissionError):
            await http.get("https://allowed.example/start")
        assert calls == ["https://allowed.example/start"]
        # A redirect that stays within the allowlist is followed safely.
        http._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        response = await http.get("https://allowed.example/redirect")
        assert response.status_code == 200 and response.json() == {"ok": True}
        assert calls[-2:] == [
            "https://allowed.example/redirect",
            "https://allowed.example/final",
        ]
        await http.aclose()

    asyncio.run(run())


def test_public_shared_media_and_subtitle_path_traversal(admin_client, movie_library):
    import io

    from PIL import Image
    from sqlalchemy import select

    from solune.models import MediaItem, MediaStream

    tc = admin_client
    ctx = tc.app.state.ctx
    item = movie_library["item"]
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (10, 20, 30)).save(buf, "JPEG")
    poster_key = ctx.images.import_bytes(buf.getvalue())

    async def attach_poster() -> None:
        async with ctx.sessionmaker() as session:
            row = await session.get(MediaItem, item["id"])
            assert row is not None
            row.poster = poster_key
            await session.commit()

    tc.portal.call(attach_poster)  # type: ignore[attr-defined]
    created = tc.post("/api/v1/me/collections", json={"name": "公开海报片单"}).json()["collection"]
    tc.post(f"/api/v1/me/collections/{created['id']}/items", json={"itemId": item["id"]})
    shared = tc.post(f"/api/v1/me/collections/{created['id']}/share").json()
    public = tc.get(f"/api/v1/shared/collections/{shared['shareToken']}", headers={"Authorization": ""})
    assert public.status_code == 200 and public.json()["collection"]["itemCount"] == 1

    # Anonymous visitors can load posters of items visible in a public share.
    anon_image = tc.get(
        f"/api/v1/media/images/{poster_key}",
        params={"size": "md"},
        headers={"Authorization": ""},
    )
    assert anon_image.status_code == 200 and anon_image.headers["content-type"] == "image/jpeg"
    # Age-restricted items are not exposed anonymously, while the admin still sees them.
    tc.patch(f"/api/v1/admin/items/{item['id']}", json={"ageRating": 18})
    assert (
        tc.get(
            f"/api/v1/media/images/{poster_key}",
            params={"size": "md"},
            headers={"Authorization": ""},
        ).status_code
        == 404
    )
    assert tc.get(f"/api/v1/media/images/{poster_key}", params={"size": "md"}).status_code == 200
    tc.patch(f"/api/v1/admin/items/{item['id']}", json={"ageRating": 0})

    # Relative external subtitle paths cannot escape the media root.
    outside = tc.tmp_path / "outside-secret.srt"  # type: ignore[attr-defined]
    outside.write_text("1\n00:00:00,000 --> 00:00:01,000\nSECRET\n", encoding="utf-8")

    async def add_stream() -> str:
        async with ctx.sessionmaker() as session:
            file_id = item["files"][0]["id"]
            existing = await session.execute(select(MediaStream.id).where(MediaStream.file_id == file_id))
            _ = existing
            stream = MediaStream(
                file_id=file_id,
                idx=99,
                kind="subtitle",
                codec="srt",
                is_external=True,
                path="../outside-secret.srt",
                format="srt",
            )
            session.add(stream)
            await session.commit()
            await session.refresh(stream)
            return stream.id

    stream_id = tc.portal.call(add_stream)  # type: ignore[attr-defined]
    response = tc.get(
        f"/api/v1/media/subtitles/{stream_id}",
        params={"token": tc.admin_token},  # type: ignore[attr-defined]
    )
    assert response.status_code == 404


def test_auth_login_throttle_and_api_key_last_used(admin_client):
    tc = admin_client
    tc.post(
        "/api/v1/admin/users",
        json={"username": "throttle", "password": "throttle-pass-123", "displayName": "限流"},
    )
    for _ in range(5):
        bad = tc.post("/api/v1/auth/login", json={"username": "throttle", "password": "wrong-password"})
        assert bad.status_code == 401
    blocked = tc.post("/api/v1/auth/login", json={"username": "throttle", "password": "throttle-pass-123"})
    assert blocked.status_code == 429 and blocked.json()["error"]["code"] == "too_many_attempts"
    # Another account is unaffected.
    assert (
        tc.post("/api/v1/auth/login", json={"username": "admin", "password": "solune-admin-123"}).status_code
        == 200
    )

    created = tc.post("/api/v1/auth/me/api-keys", json={"name": "用量测试"}).json()
    assert (
        tc.get("/api/v1/libraries", headers={"Authorization": f"Bearer {created['key']}"}).status_code == 200
    )
    keys = tc.get("/api/v1/auth/me/api-keys").json()["items"]
    row = next(entry for entry in keys if entry["id"] == created["id"])
    assert row["lastUsedAt"] is not None


def test_transcode_recover_and_admin_delete_stops_sessions(admin_client, movie_library):
    tc = admin_client
    ctx = tc.app.state.ctx
    item = movie_library["item"]
    library_id = movie_library["library"]["id"]
    admin_id = tc.get("/api/v1/auth/me").json()["user"]["id"]
    file_id = item["files"][0]["id"]

    from solune.models import PlaybackSession

    async def seed(session_id: str) -> None:
        async with ctx.sessionmaker() as session:
            session.add(
                PlaybackSession(
                    id=session_id,
                    user_id=admin_id,
                    item_id=item["id"],
                    file_id=file_id,
                    mode="transcode",
                    token=f"tok-{session_id}",
                    hls_dir=str(ctx.settings.transcodes_dir / session_id),
                    status="active",
                )
            )
            await session.commit()

    # Leftover active sessions from a previous process are closed and scratch files removed.
    stale_dir = ctx.settings.transcodes_dir / "stale-recover"
    stale_dir.mkdir(parents=True)
    (stale_dir / "index.m3u8").write_text("#EXTM3U", encoding="utf-8")
    tc.portal.call(seed, "stale-recover")  # type: ignore[attr-defined]
    tc.portal.call(ctx.transcode.recover)  # type: ignore[attr-defined]
    assert not stale_dir.exists()

    async def status(session_id: str) -> str | None:
        async with ctx.sessionmaker() as session:
            row = await session.get(PlaybackSession, session_id)
            return row.status if row is not None else None

    assert tc.portal.call(status, "stale-recover") == "stopped"  # type: ignore[attr-defined]

    # Deleting a library stops any live session using its files before cascading the rows.
    delete_dir = ctx.settings.transcodes_dir / "delete-session"
    delete_dir.mkdir(parents=True)
    (delete_dir / "seg_00000.m4s").write_bytes(b"data")
    tc.portal.call(seed, "delete-session")  # type: ignore[attr-defined]
    deleted = tc.delete(f"/api/v1/admin/libraries/{library_id}")
    assert deleted.status_code == 200
    assert not delete_dir.exists()
    assert tc.portal.call(status, "delete-session") is None  # type: ignore[attr-defined]
