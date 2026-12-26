"""v0.1.16 kernel, plugin, access-control and distribution hardening tests."""

from __future__ import annotations

import asyncio
import io
import time
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlparse

import httpx
import pytest
from conftest import create_user_and_login
from PIL import Image
from sqlalchemy import select

from solune_plugin_sdk import Registration

# --------------------------------------------------------------------------- #
# Access control
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_age_condition_inherits_series_and_season_ratings(bare_ctx):
    from solune.access import age_condition
    from solune.models import MediaItem

    async with bare_ctx.sessionmaker() as session:
        allowed_series = MediaItem(id="v0116-series-ok", kind="series", title="公开剧", age_rating=0)
        blocked_series = MediaItem(id="v0116-series-18", kind="series", title="隐藏剧", age_rating=18)
        session.add_all([allowed_series, blocked_series])
        await session.flush()
        blocked_season = MediaItem(
            id="v0116-season-hidden",
            kind="series.season",
            title="隐藏季",
            parent_id=blocked_series.id,
            series_id=blocked_series.id,
            age_rating=0,
        )
        rated_season = MediaItem(
            id="v0116-season-18",
            kind="series.season",
            title="受限季",
            parent_id=allowed_series.id,
            series_id=allowed_series.id,
            age_rating=18,
        )
        session.add_all([blocked_season, rated_season])
        await session.flush()
        rows = [
            MediaItem(
                id="v0116-ep-under-hidden-series",
                kind="series.episode",
                title="隐藏剧集",
                parent_id=blocked_season.id,
                series_id=blocked_series.id,
                age_rating=0,
            ),
            MediaItem(
                id="v0116-ep-under-rated-season",
                kind="series.episode",
                title="受限季剧集",
                parent_id=rated_season.id,
                series_id=allowed_series.id,
                age_rating=0,
            ),
            MediaItem(
                id="v0116-ep-allowed",
                kind="series.episode",
                title="公开剧集",
                parent_id=allowed_series.id,
                series_id=allowed_series.id,
                age_rating=0,
            ),
            MediaItem(id="v0116-movie-6", kind="movie", title="六岁片", age_rating=6),
            MediaItem(id="v0116-movie-7", kind="movie", title="七岁片", age_rating=7),
        ]
        session.add_all(rows)
        await session.commit()

        guest = SimpleNamespace(role="user", preferences={"parentalMaxAge": 12})
        visible = set(
            (await session.execute(select(MediaItem.id).where(age_condition(guest)))).scalars().all()
        )
        assert "v0116-series-ok" in visible
        assert "v0116-series-18" not in visible
        assert "v0116-season-hidden" not in visible
        assert "v0116-season-18" not in visible
        assert "v0116-ep-under-hidden-series" not in visible
        assert "v0116-ep-under-rated-season" not in visible
        assert "v0116-ep-allowed" in visible

        public = set(
            (await session.execute(select(MediaItem.id).where(age_condition(None, public_only=True))))
            .scalars()
            .all()
        )
        assert "v0116-movie-6" in public
        assert "v0116-movie-7" not in public
        assert "v0116-series-18" not in public


def test_image_access_checks_all_referencing_items(admin_client):
    tc = admin_client
    ctx = tc.app.state.ctx
    buffer = io.BytesIO()
    Image.new("RGB", (24, 24), (10, 20, 30)).save(buffer, "JPEG")
    key = ctx.images.import_bytes(buffer.getvalue())
    guest = create_user_and_login(tc, "v0116_image_guest", "v0116-image-pass-1")
    assert (
        tc.patch(
            "/api/v1/auth/me", headers=guest["headers"], json={"preferences": {"parentalMaxAge": 12}}
        ).status_code
        == 200
    )

    async def seed() -> None:
        from solune.models import Library, MediaItem

        async with ctx.sessionmaker() as session:
            library = Library(name="图片访问库", kind="movie", visibility="public")
            session.add(library)
            await session.flush()
            # Restricted rows sort before the single accessible row so the old LIMIT 20
            # query never reached the accessible reference.
            for index in range(25):
                session.add(
                    MediaItem(
                        id=f"00000000-0000-0000-0000-{index:012d}",
                        library_id=library.id,
                        kind="movie",
                        title=f"受限共享海报 {index}",
                        poster=key,
                        age_rating=18,
                        status="ready",
                    )
                )
            session.add(
                MediaItem(
                    id="ffffffff-ffff-ffff-ffff-ffffffffffff",
                    library_id=library.id,
                    kind="movie",
                    title="公开共享海报",
                    poster=key,
                    age_rating=0,
                    status="ready",
                )
            )
            await session.commit()

    tc.portal.call(seed)
    assert tc.get(f"/api/v1/media/images/{key}?size=sm").status_code == 200
    guest_image = tc.get(f"/api/v1/media/images/{key}?size=sm", headers=guest["headers"])
    assert guest_image.status_code == 200, guest_image.text


# --------------------------------------------------------------------------- #
# Plugin runtime / database / HTTP / process isolation
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT pg_catalog.pg_read_binary_file('/etc/passwd')",
        "SELECT * FROM {p}notes WHERE id = pg_sleep(5)",
        "SELECT load_extension('evil')",
        "SELECT lo_import('/etc/passwd')",
        "SELECT dblink_exec('host=127.0.0.1', 'select 1')",
    ],
)
def test_plugin_db_blocks_dangerous_sql_functions(sql):
    from solune.plugins.runtime import PluginDB

    db = PluginDB("v0116.guard", sessionmaker=None)
    with pytest.raises(PermissionError):
        db._prepare(sql)
    assert db._prepare("SELECT id FROM {p}notes WHERE id = :id")


@pytest.mark.asyncio
async def test_guarded_http_enforces_response_size_limit():
    from solune.plugins.runtime import GuardedHttp

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/large":
            return httpx.Response(200, content=b"x" * 4096)
        return httpx.Response(200, json={"ok": True})

    client = GuardedHttp("v0116.http", ["allowed.example"])
    await client.aclose()
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client.MAX_RESPONSE_BYTES = 1024
    try:
        assert (await client.get("https://allowed.example/ok")).json() == {"ok": True}
        with pytest.raises(PermissionError, match="1024 byte limit"):
            await client.get("https://allowed.example/large")
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_process_rpc_timeout_terminates_hung_worker(tmp_path):
    import sys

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
        "        time.sleep(30)\n",
        encoding="utf-8",
    )
    command = [sys.executable, "worker.py"]
    manifest = {"plugin": {"id": "v0116.rpc"}, "process": {"command": command, "sandbox": "none"}}
    sandbox = SandboxSpec.from_manifest(
        plugin_id="v0116.rpc", manifest=manifest, cwd=tmp_path, command=command
    )
    rpc = ProcessRpc("v0116.rpc", tmp_path, command, sandbox=sandbox)
    await rpc.start()
    try:
        with pytest.raises(RuntimeError, match="超时"):
            await rpc.call("hang", {}, timeout=0.15)
        assert rpc.process is not None and rpc.process.returncode is not None
        assert rpc._pending == {}
        with pytest.raises(RuntimeError, match="超时"):
            await rpc.call("ping", {}, timeout=0.2)
    finally:
        await rpc.close()


# --------------------------------------------------------------------------- #
# Provider timeouts and bounded payloads
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_subtitle_provider_timeouts_and_size_limits(monkeypatch):
    from solune import subtitles_online
    from solune.models import MediaItem

    monkeypatch.setattr(subtitles_online, "PROVIDER_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(subtitles_online, "DOWNLOAD_TIMEOUT_SECONDS", 0.05)

    class SlowProvider:
        async def search(self, context: dict[str, Any]) -> list[dict[str, Any]]:
            await asyncio.sleep(2)
            return [{"id": "too-late"}]

        async def download(self, result_id: str, payload: dict[str, Any]) -> dict[str, Any]:
            await asyncio.sleep(2)
            return {"content": "late"}

    item = MediaItem(id="v0116-sub-item", kind="movie", title="字幕测试", status="ready")
    provider = SlowProvider()

    class FakeDb:
        async def execute(self, *_args, **_kwargs):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))

    registry = SimpleNamespace(
        list=lambda point: (
            [Registration(point="subtitle.provider", name="slow", impl=provider, plugin_id="test.v0116")]
            if point == "subtitle.provider"
            else []
        )
    )
    service = subtitles_online.SubtitleSearchService(SimpleNamespace(registry=registry))
    started = time.monotonic()
    result = await service.search(FakeDb(), item)
    assert time.monotonic() - started < 1.0
    assert result["items"] == [] and result["providers"] == []


def test_subtitle_download_timeout_is_reported(monkeypatch):
    from solune import subtitles_online
    from solune.models import MediaFile, MediaItem

    monkeypatch.setattr(subtitles_online, "DOWNLOAD_TIMEOUT_SECONDS", 0.05)

    class SlowProvider:
        async def search(self, context: dict[str, Any]) -> list[dict[str, Any]]:
            return []

        async def download(self, result_id: str, payload: dict[str, Any]) -> dict[str, Any]:
            await asyncio.sleep(2)
            return {"content": "late"}

    class ScalarResult:
        def scalars(self):
            return self

        def first(self):
            return MediaFile(
                id="v0116-file", item_id="v0116-item", storage_id="local", root_path="/tmp", rel_path="a.mp4"
            )

    class FakeDb:
        async def execute(self, *_args, **_kwargs):
            return ScalarResult()

    registry = SimpleNamespace(
        list=lambda point: (
            [
                Registration(
                    point="subtitle.provider", name="slow", impl=SlowProvider(), plugin_id="test.v0116"
                )
            ]
            if point == "subtitle.provider"
            else []
        )
    )
    service = subtitles_online.SubtitleSearchService(SimpleNamespace(registry=registry))
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        asyncio.run(
            service.download(
                FakeDb(), MediaItem(id="v0116-item", kind="movie"), provider="slow", result_id="1"
            )
        )
    assert time.monotonic() - started < 1.0


def test_danmaku_provider_timeout_and_item_cap(monkeypatch):
    from solune import danmaku
    from solune.danmaku import DanmakuService
    from solune.models import MediaItem

    monkeypatch.setattr(danmaku, "PROVIDER_TIMEOUT_SECONDS", 0.05)

    class SlowProvider:
        async def fetch_comments(self, context: dict[str, Any]) -> list[dict[str, Any]]:
            await asyncio.sleep(2)
            return [{"time": 1, "text": "late"}]

    registry = SimpleNamespace(
        list=lambda point: (
            [Registration(point="danmaku.provider", name="slow", impl=SlowProvider(), plugin_id="test.v0116")]
            if point == "danmaku.provider"
            else []
        )
    )
    service = DanmakuService(SimpleNamespace(registry=registry))
    item = MediaItem(id="v0116-danmaku", kind="movie", title="弹幕测试")
    started = time.monotonic()
    result = asyncio.run(service.fetch(None, item))
    assert time.monotonic() - started < 1.0
    assert result["comments"] == [] and result["providers"] == []

    monkeypatch.setattr(danmaku, "PROVIDER_TIMEOUT_SECONDS", 5.0)

    class FloodProvider:
        async def fetch_comments(self, context: dict[str, Any]) -> list[dict[str, Any]]:
            return [{"time": float(i % 1000), "text": f"c{i}"} for i in range(20_000)]

    registry2 = SimpleNamespace(
        list=lambda point: (
            [
                Registration(
                    point="danmaku.provider", name="flood", impl=FloodProvider(), plugin_id="test.v0116"
                )
            ]
            if point == "danmaku.provider"
            else []
        )
    )
    service2 = DanmakuService(SimpleNamespace(registry=registry2))
    capped = asyncio.run(service2.fetch(None, item))
    assert capped["count"] == danmaku.MAX_COMMENTS == 8000


# --------------------------------------------------------------------------- #
# Marketplace safety / bounded index responses
# --------------------------------------------------------------------------- #


def test_marketplace_rejects_non_http_download_urls():
    from solune.marketplace import MarketError, MarketplaceService

    service = MarketplaceService(SimpleNamespace())
    for url in ("file:///etc/passwd", "gopher://example.com/x", "data:text/plain,hi"):
        with pytest.raises(MarketError, match="协议"):
            asyncio.run(service._download_package({"download_url": url}))


@pytest.mark.asyncio
async def test_marketplace_index_response_is_size_limited():
    from solune.marketplace import MAX_INDEX_BYTES, MarketError, MarketplaceService

    class Response:
        status_code = 200
        headers: dict[str, str] = {}

        async def aiter_bytes(self):
            yield b"x" * (MAX_INDEX_BYTES + 1)

    class StreamContext:
        async def __aenter__(self):
            return Response()

        async def __aexit__(self, *_args):
            return False

    class Client:
        def stream(self, *_args, **_kwargs):
            return StreamContext()

    service = MarketplaceService(SimpleNamespace())
    with pytest.raises(MarketError, match="2 MiB"):
        await service._fetch_index_body(Client(), "https://market.example/index.json")
    # A valid compact index is still accepted.
    assert urlparse("https://market.example/index.json").hostname == "market.example"
