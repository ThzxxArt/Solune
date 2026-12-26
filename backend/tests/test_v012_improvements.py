"""v0.1.2 kernel and official plugin regression tests."""

from __future__ import annotations

import asyncio
import json
import sys
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import get_item
from sqlalchemy import func, select

from solune import intro_detect
from solune.config import Settings
from solune.danmaku import MAX_CACHE_ENTRIES, DanmakuService
from solune.models import (
    ExternalId,
    Library,
    MediaFile,
    MediaItem,
    RefreshToken,
    Storage,
)
from solune.plugins.process import ProcessRpc
from solune.plugins.registry import Registration
from solune.plugins.runtime import PluginState
from solune.plugins.sandbox import SandboxSpec
from solune.search import SearchService
from solune.storage import StorageManager
from solune.ws import WsHub
from solune_plugin_sdk import MetadataResult, Plugin

# --------------------------------------------------------------------------- #
# Admin library paths, storage lifecycle
# --------------------------------------------------------------------------- #


def test_library_path_removal_is_scoped_to_library(admin_client, movie_library):
    tc = admin_client
    ctx = tc.app.state.ctx
    root = movie_library["root"]

    async def seed() -> str:
        async with ctx.sessionmaker() as session:
            storage = (
                (await session.execute(select(Storage).where(Storage.plugin_id == "local").limit(1)))
                .scalars()
                .first()
            )
            assert storage is not None
            other = Library(
                id="v012-other-lib",
                name="另一电影库",
                kind="movie",
                visibility="public",
                allowed_user_ids=[],
            )
            session.add(other)
            await session.flush()
            item = MediaItem(
                id="v012-other-item",
                library_id=other.id,
                kind="movie",
                title="另一库电影",
                status="ready",
            )
            session.add(item)
            await session.flush()
            session.add(
                MediaFile(
                    id="v012-other-file",
                    item_id=item.id,
                    storage_id=storage.id,
                    root_path=str(root.resolve()),
                    rel_path="another.mp4",
                )
            )
            await session.commit()
            return str(storage.id)

    storage_id = tc.portal.call(seed)
    empty = tc.tmp_path / "v012-empty-root"  # type: ignore[attr-defined]
    empty.mkdir()
    response = tc.patch(
        f"/api/v1/admin/libraries/{movie_library['library']['id']}",
        json={"paths": [{"rootPath": str(empty)}]},
    )
    assert response.status_code == 200, response.text
    assert storage_id

    async def states() -> dict[str, Any]:
        async with ctx.sessionmaker() as session:
            rows = (await session.execute(select(MediaFile))).scalars().all()
            return {row.id: row.missing_at for row in rows}

    state = tc.portal.call(states)
    assert state["v012-other-file"] is None
    assert any(value is not None for key, value in state.items() if key != "v012-other-file")


def test_storage_manager_caches_backends_and_closes_on_change(tmp_path):
    created: list[Any] = []

    class Backend:
        def __init__(self, config: dict[str, Any], storage_id: str) -> None:
            self.config = config
            self.storage_id = storage_id
            self.closed = 0

        def close(self) -> None:
            self.closed += 1

    class Factory:
        def for_config(self, config, *, cache_root, storage_id="remote", **_kwargs):
            _ = cache_root
            backend = Backend(dict(config), storage_id)
            created.append(backend)
            return backend

    registry = SimpleNamespace(
        one=lambda point, name=None: (
            Registration(point, name, Factory(), meta={})
            if point == "storage.backend" and name == "fake.storage"
            else None
        )
    )
    manager = StorageManager(Settings(data_dir=tmp_path / "storage-manager-data"))
    manager.bind(registry)
    first = manager.backend_for("fake.storage", {"url": "a"}, storage_id="s1")
    again = manager.backend_for("fake.storage", {"url": "a"}, storage_id="s1")
    assert first is again and len(created) == 1
    second = manager.backend_for("fake.storage", {"url": "b"}, storage_id="s1")
    assert second is not first and first.closed == 1 and len(created) == 2
    manager.invalidate("s1")
    assert second.closed == 1
    third = manager.backend_for("fake.storage", {"url": "b"}, storage_id="s1")
    manager.close_all()
    assert third.closed == 1
    assert manager.backend_for("missing.storage", {}, storage_id="s1") is None

    root = tmp_path / "local-root"
    root.mkdir()
    media = root / "a.mp4"
    media.write_bytes(b"x")
    local = StorageManager(Settings(data_dir=tmp_path / "local-data"))

    async def resolve_paths():
        good = await local.path_for(
            None, SimpleNamespace(storage_id="local", root_path=str(root), rel_path="a.mp4")
        )
        empty = await local.path_for(
            None, SimpleNamespace(storage_id="local", root_path=str(root), rel_path="")
        )
        escaped = await local.path_for(
            None, SimpleNamespace(storage_id="local", root_path=str(root), rel_path="../escape.mp4")
        )
        return good, empty, escaped

    good, empty, escaped = asyncio.run(resolve_paths())
    assert good == media.resolve()
    assert empty == root.resolve()
    assert not escaped.exists()


# --------------------------------------------------------------------------- #
# Search + external IDs + subtitle provider context
# --------------------------------------------------------------------------- #


def test_search_like_casts_json_aliases_for_both_dialects():
    class Rows:
        def all(self):
            return [("item-like",)]

    class Session:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict]] = []

        async def execute(self, statement, params=None):
            self.calls.append((str(statement), dict(params or {})))
            return Rows()

    session = Session()
    ids = asyncio.run(SearchService()._like_ids(session, "让子弹飞", 10))
    assert ids == ["item-like"]
    sql, params = session.calls[0]
    escaped_json = json.dumps("让子弹飞", ensure_ascii=True)[1:-1]
    assert "CAST(aliases AS TEXT)" in sql
    assert params == {
        "like": "%让子弹飞%",
        "like_json": f"%{escaped_json}%",
        "lim": 10,
    }


def test_external_ids_normalized_and_used_for_movie_subtitle_search(admin_client, movie_library):
    tc = admin_client
    ctx = tc.app.state.ctx
    item_id = movie_library["item"]["id"]

    async def seed() -> None:
        async with ctx.sessionmaker() as session:
            item = await session.get(MediaItem, item_id)
            assert item is not None
            # Legacy alias row written by v0.1.1 must be migrated, not duplicated.
            session.add(ExternalId(item_id=item_id, provider="imdb_id", external_id="tt-old", payload={}))
            await session.flush()
            await ctx.metadata.apply_result(
                session,
                item,
                MetadataResult(
                    provider="tmdb",
                    external_id="tmdb-1",
                    title="测试电影",
                    extra={"external_ids": {"imdb_id": "tt123", "tvdb_id": "tv456"}},
                ),
                force=True,
            )
            await session.commit()
            rows = (
                (
                    await session.execute(
                        select(ExternalId).where(ExternalId.item_id == item_id).order_by(ExternalId.provider)
                    )
                )
                .scalars()
                .all()
            )
            assert [(row.provider, row.external_id) for row in rows] == [
                ("imdb", "tt123"),
                ("tmdb", "tmdb-1"),
                ("tvdb", "tv456"),
            ]

    tc.portal.call(seed)
    detail = get_item(tc, item_id)
    assert detail["externalIds"] == {"tmdb": "tmdb-1", "imdb": "tt123", "tvdb": "tv456"}

    captured: dict[str, Any] = {}

    class CaptureProvider:
        async def search(self, context: dict[str, Any]) -> list[dict[str, Any]]:
            captured.update(context)
            return []

        async def download(self, result_id: str, payload: dict[str, Any]) -> dict[str, Any]:
            return {}

    ctx.registry.add(
        Registration(
            point="subtitle.provider",
            name="v012.capture",
            impl=CaptureProvider(),
            plugin_id="test.v012.capture",
        )
    )
    response = tc.get(f"/api/v1/items/{item_id}/subtitles/search")
    assert response.status_code == 200, response.text
    assert captured["tmdbId"] == "tmdb-1"
    assert captured["imdbId"] == "tt123"
    assert captured["tvdbId"] == "tv456"
    assert captured["query"] == ""


# --------------------------------------------------------------------------- #
# Plugin runtime / process RPC
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_runtime_calls_on_disable_when_enable_fails(bare_ctx):
    cleanup: list[str] = []

    class FailingPlugin(Plugin):
        async def on_enable(self) -> None:
            raise RuntimeError("enable failed")

        async def on_disable(self) -> None:
            cleanup.append("disabled")

    manifest = {
        "plugin": {
            "id": "v012.fail",
            "name": "Fail",
            "version": "1.0.0",
            "solune_api": ">=1.0,<2.0",
        },
        "permissions": {},
        "capabilities": [],
    }
    state = PluginState(
        record=SimpleNamespace(id="v012.fail", version="1.0.0", enabled=True, permissions={}),
        manifest=manifest,
        plugin=FailingPlugin(),
        source="data-dir",
    )
    bare_ctx.runtime._states["v012.fail"] = state  # type: ignore[assignment]
    await bare_ctx.runtime._start_plugin(state)
    assert state.status == "error" and "enable failed" in (state.error or "")
    assert cleanup == ["disabled"]
    assert bare_ctx.registry.list("media.kind") == []


def test_process_rpc_ignores_non_object_messages(tmp_path):
    worker = tmp_path / "worker.py"
    worker.write_text(
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    msg = json.loads(line)\n"
        "    sys.stdout.write('[]\\n')\n"
        "    sys.stdout.write(json.dumps({'id': msg.get('id'), 'result': 'pong'}) + '\\n')\n"
        "    sys.stdout.flush()\n",
        encoding="utf-8",
    )
    sandbox = SandboxSpec(
        plugin_id="v012.rpc", cwd=tmp_path, command=[sys.executable, "worker.py"], mode="none"
    )
    rpc = ProcessRpc("v012.rpc", tmp_path, [sys.executable, "worker.py"], sandbox=sandbox)

    async def run():
        await asyncio.wait_for(rpc.start(), timeout=8)
        try:
            assert await rpc.call("again", {}) == "pong"
        finally:
            await rpc.close()

    asyncio.run(run())


def test_admin_plugins_expose_manifest_defaults(admin_client):
    tc = admin_client
    plugins = {p["id"]: p for p in tc.get("/api/v1/admin/plugins").json()["items"]}
    tmdb = plugins["metadata.tmdb"]["config"]
    assert tmdb["language"] == "zh-CN" and tmdb["base_url"] == "https://api.themoviedb.org/3"
    assert tmdb["image_base_url"] == "https://image.tmdb.org/t/p"
    ai = plugins["ai.openai"]["config"]
    assert ai["enabled"] is True and ai["model"] == "gpt-4o-mini"
    # Stored values override only the keys that were saved.
    saved = tc.put(
        "/api/v1/admin/plugins/metadata.tmdb/config",
        json={"config": {"api_key": "v012-key"}},
    )
    assert saved.status_code == 200 and saved.json()["config"]["language"] == "zh-CN"
    assert saved.json()["config"]["api_key"] == "v012-key"


# --------------------------------------------------------------------------- #
# Danmaku cache bound + WS admin filtering
# --------------------------------------------------------------------------- #


def _danmaku_service(provider_list: list[Registration]) -> DanmakuService:
    registry = SimpleNamespace(list=lambda point: list(provider_list) if point == "danmaku.provider" else [])
    return DanmakuService(SimpleNamespace(registry=registry))  # type: ignore[arg-type]


def test_danmaku_cache_is_bounded_and_provider_signature_aware():
    class Provider:
        async def fetch_comments(self, context):
            return [{"time": 1.0, "text": context["title"]}]

    current = [Registration(point="danmaku.provider", name="p1", impl=Provider(), plugin_id="test.d")]
    service = _danmaku_service(current)

    async def run():
        for index in range(MAX_CACHE_ENTRIES + 2):
            item = MediaItem(id=f"v012-d-{index}", kind="movie", title=f"t{index}")
            first = await service.fetch(None, item)
            assert first["cached"] is False and first["count"] == 1
        assert len(service._cache) == MAX_CACHE_ENTRIES
        latest = MediaItem(id=f"v012-d-{MAX_CACHE_ENTRIES + 1}", kind="movie", title="latest")
        cached = await service.fetch(None, latest)
        assert cached["cached"] is True
        old = MediaItem(id="v012-d-0", kind="movie", title="t0")
        assert (await service.fetch(None, old))["cached"] is False
        # A provider set change invalidates the old cache signature.
        current[:] = [Registration(point="danmaku.provider", name="p2", impl=Provider(), plugin_id="test.d")]
        assert (await service.fetch(None, latest))["cached"] is False

    asyncio.run(run())


@pytest.mark.asyncio
async def test_ws_hub_filters_admin_only_events_and_keeps_user_scope():
    class FakeWs:
        def __init__(self) -> None:
            self.accepted = False
            self.sent: list[str] = []
            self.closed = False

        async def accept(self) -> None:
            self.accepted = True

        async def send_text(self, text: str) -> None:
            self.sent.append(text)

        async def close(self) -> None:
            self.closed = True

    hub = WsHub()
    guest, admin = FakeWs(), FakeWs()
    assert hub.consume_ticket_info(hub.issue_ticket("guest", is_admin=False)) == ("guest", False)
    assert hub.consume_ticket_info(hub.issue_ticket("admin", is_admin=True)) == ("admin", True)
    await hub.connect(guest, "guest", is_admin=False)
    await hub.connect(admin, "admin", is_admin=True)
    await hub._on_event("job.updated", {"id": "job-1", "status": "running"})
    assert guest.sent == [] and len(admin.sent) == 1 and '"job.updated"' in admin.sent[0]
    await hub._on_event("playback.sync", {"userId": "guest", "positionMs": 10})
    assert len(guest.sent) == 1 and len(admin.sent) == 1


# --------------------------------------------------------------------------- #
# Intro detection, subtitles, auth token storage
# --------------------------------------------------------------------------- #


def test_intro_detection_accepts_season_container(admin_client, series_library, monkeypatch):
    tc = admin_client

    async def fake_chapters(*_args, **_kwargs):
        return {}

    async def fake_extract(*_args, **_kwargs):
        return [[1.0] + [0.0] * 7] * 3

    monkeypatch.setattr("solune.intro_detect.probe_chapters", fake_chapters)
    monkeypatch.setattr("solune.intro_detect.extract_frames", fake_extract)
    assert intro_detect.MAX_EPISODES == 6
    season_id = series_library["season"]["id"]
    response = tc.post(f"/api/v1/items/{season_id}/skip-marks/auto")
    assert response.status_code == 200, response.text
    assert response.json()["detection"]["episodes"] == 2


def test_subtitle_download_rejects_oversized_payload(admin_client, movie_library):
    tc = admin_client
    ctx = tc.app.state.ctx
    item_id = movie_library["item"]["id"]

    class HugeProvider:
        async def search(self, context):
            return []

        async def download(self, result_id, payload):
            return {
                "content": "x" * (2 * 1024 * 1024 + 1),
                "filename": "huge.srt",
                "language": "zh-Hans",
                "title": "过大字幕",
            }

    ctx.registry.add(
        Registration(
            point="subtitle.provider", name="v012.huge", impl=HugeProvider(), plugin_id="test.v012.huge"
        )
    )
    response = tc.post(
        f"/api/v1/items/{item_id}/subtitles/download",
        json={"provider": "v012.huge", "resultId": "huge", "payload": {}},
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "subtitle_download_failed"


def test_auth_prunes_revoked_and_expired_refresh_tokens(admin_client):
    tc = admin_client
    ctx = tc.app.state.ctx

    async def count_tokens() -> int:
        async with ctx.sessionmaker() as session:
            return int((await session.execute(select(func.count()).select_from(RefreshToken))).scalar_one())

    before = tc.portal.call(count_tokens)
    login = tc.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "solune-admin-123", "deviceName": "v012"},
    )
    assert login.status_code == 200
    assert tc.portal.call(count_tokens) == before + 1
    rotated = tc.post("/api/v1/auth/refresh", json={"refreshToken": login.json()["refreshToken"]})
    assert rotated.status_code == 200
    # The revoked row is pruned when the rotated token is issued.
    assert tc.portal.call(count_tokens) == before + 1


# --------------------------------------------------------------------------- #
# Cloud storage plugin improvements
# --------------------------------------------------------------------------- #


class _CloudResp:
    def __init__(self, payload: Any = None, status: int = 200):
        self._payload = payload
        self.status_code = status

    def json(self):
        return self._payload


def test_cloud_storage_pagination_remote_exists_and_aliyun_refresh(tmp_path):
    from solune_storage_cloud import AliyunAdapter, Cloud115Adapter, QuarkAdapter

    class QuarkClient:
        def __init__(self):
            self.calls: list[dict[str, Any]] = []

        def get(self, url, **kwargs):
            params = kwargs.get("params", {})
            self.calls.append({"url": url, **kwargs})
            if params.get("pdir_fid") != "0":
                return _CloudResp(
                    {
                        "code": 0,
                        "data": {"list": [{"fid": "sub-1", "file_name": "b.mp4", "dir": False, "size": 1}]},
                    }
                )
            if params.get("_page") == 1:
                rows = [
                    {"fid": f"f{i}", "file_name": f"{i:03d}.mp4", "dir": False, "size": 1} for i in range(100)
                ]
                return _CloudResp({"code": 0, "data": {"list": rows}})
            return _CloudResp(
                {
                    "code": 0,
                    "data": {"list": [{"fid": "f100", "file_name": "100.mp4", "dir": False, "size": 1}]},
                }
            )

    quark_client = QuarkClient()
    quark = QuarkAdapter({"cookie": "q=1", "base_url": "https://quark.api"}, client=quark_client)
    files = quark.list_tree("/")
    assert len(files) == 101
    assert [call["params"]["_page"] for call in quark_client.calls] == [1, 2]
    assert quark.remote_exists("/") is True

    class NoGet115:
        def get(self, url, **kwargs):
            if url.endswith("/files"):
                offset = int(kwargs.get("params", {}).get("offset", 0))
                if offset == 0:
                    rows = [{"n": f"{i}.mp4", "fid": f"f{i}", "s": 1} for i in range(1000)]
                else:
                    rows = [{"n": "last.mp4", "fid": "last", "s": 1}]
                return _CloudResp({"state": True, "data": rows})
            raise AssertionError("unexpected request")

    adapter_115 = Cloud115Adapter({"cookie": "c=1", "base_url": "https://115.api"}, client=NoGet115())
    assert len(adapter_115.list_tree("/")) == 1001

    class AliyunClient:
        def __init__(self):
            self.token_calls = 0
            self.list_calls = 0

        def post(self, url, **kwargs):
            if "oauth/token" in url:
                self.token_calls += 1
                return _CloudResp({"access_token": "fresh", "refresh_token": "r2"})
            if "file/list" in url:
                self.list_calls += 1
                if (kwargs.get("headers") or {}).get("Authorization") == "Bearer stale":
                    return _CloudResp({}, 401)
                return _CloudResp({"items": []})
            raise AssertionError(url)

    client = AliyunClient()
    aliyun = AliyunAdapter(
        {"access_token": "stale", "refresh_token": "r", "drive_id": "d"},
        client=client,
    )
    assert aliyun.list_tree("/") == []
    assert aliyun._access_token == "fresh" and aliyun._refresh_token == "r2"
    assert client.token_calls == 1 and client.list_calls == 2
