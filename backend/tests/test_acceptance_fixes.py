"""Regression tests for issues found during the full acceptance/system test pass."""

from __future__ import annotations

import argparse
import os
import sys
from types import ModuleType, SimpleNamespace
from typing import Any

from conftest import get_item, top_items

from solune_plugin_sdk import MetadataCandidate


def test_ui_plugin_themes_are_not_duplicated_per_running_plugin(admin_client):
    ui = admin_client.get("/api/v1/plugins/ui").json()
    ids = [theme["id"] for theme in ui["themes"]]
    assert ids.count("aurora") == 1 and len(ids) == len(set(ids))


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
    from conftest import wait_job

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
    tauri_html = (root / "desktop/tauri/web-shell/index.html").read_text(encoding="utf-8")
    capacitor_html = (root / "mobile/capacitor/www/index.html").read_text(encoding="utf-8")
    capacitor_config = (root / "mobile/capacitor/capacitor.config.ts").read_text(encoding="utf-8")
    tauri_config = json.loads((root / "desktop/tauri/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))
    for html in (tauri_html, capacitor_html):
        assert "solune.serverUrl" in html
        assert "params.has('setup')" in html
        assert "http:" in html and "https:" in html
    assert "SOLUNE_MOBILE_URL" in capacitor_config
    assert tauri_config["build"]["frontendDist"] == "../web-shell"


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
