"""v0.1.20 kernel, plugin, media pipeline and release-script regression tests."""

from __future__ import annotations

import asyncio
import io
import os
import re
import sqlite3
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import (
    create_library_via_api,
    create_user_and_login,
    get_item,
    make_video,
    top_items,
)
from PIL import Image
from sqlalchemy import select

from solune.config import Settings
from solune.models import Library, MediaCredit, MediaItem, PlaybackSession, User
from solune_plugin_sdk.storage import (
    RemoteCacheBackend,
    RemoteFile,
    remote_download_limit,
    write_limited_chunks,
)


def _jpeg_bytes(color: tuple[int, int, int] = (200, 120, 40)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (320, 480), color).save(buffer, "JPEG", quality=80)
    return buffer.getvalue()


# --------------------------------------------------------------------------- #
# Metadata SSRF / artwork / cast bounds
# --------------------------------------------------------------------------- #


def test_metadata_image_fetch_blocks_private_hosts_and_redirect_abuse(admin_client, monkeypatch):
    tc = admin_client
    ctx = tc.app.state.ctx
    monkeypatch.setattr(ctx.settings, "allow_private_metadata_images", False)

    async def blocked() -> None:
        for url in (
            "http://127.0.0.1:9/poster.jpg",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.1/poster.jpg",
            "http://[::1]:9/poster.jpg",
            "http://user:pass@127.0.0.1/poster.jpg",
            "http://127.0.0.1:9/a b.jpg",
        ):
            assert await ctx.metadata._download_image(url) is None, url

    asyncio.run(blocked())

    jpeg = _jpeg_bytes()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/ok.jpg"):
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.end_headers()
                self.wfile.write(jpeg)
            elif self.path.startswith("/redirect"):
                self.send_response(302)
                self.send_header("Location", "/ok.jpg")
                self.end_headers()
            elif self.path.startswith("/loop"):
                self.send_response(302)
                self.send_header("Location", "/loop")
                self.end_headers()
            elif self.path.startswith("/to-file"):
                self.send_response(302)
                self.send_header("Location", "file:///etc/passwd")
                self.end_headers()
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, *args):
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setattr(ctx.settings, "allow_private_metadata_images", True)
    try:

        async def check() -> None:
            assert await ctx.metadata._download_image(f"{base}/redirect") == jpeg
            assert await ctx.metadata._download_image(f"{base}/loop") is None
            assert await ctx.metadata._download_image(f"{base}/to-file") is None
            assert await ctx.metadata._download_image("http://user:pass@127.0.0.1/x.jpg") is None

        asyncio.run(check())
    finally:
        server.shutdown()
        server.server_close()

    monkeypatch.setattr(ctx.settings, "allow_private_metadata_images", False)
    assert asyncio.run(ctx.metadata._download_image(f"{base}/ok.jpg")) is None


@pytest.mark.asyncio
async def test_metadata_cast_limit_chunked_lookup_and_nfo_cast_cap(bare_ctx):
    from solune_metadata_nfo import parse_nfo

    async with bare_ctx.sessionmaker() as session:
        item = MediaItem(kind="movie", title="群演", status="discovered")
        session.add(item)
        await session.flush()
        cast = [{"name": f"演员{i}", "role": "actor", "character": f"角色{i}"} for i in range(260)]
        await bare_ctx.metadata._replace_credits(session, item, cast)
        await session.commit()
        credits = (
            (await session.execute(select(MediaCredit).where(MediaCredit.item_id == item.id))).scalars().all()
        )
        assert len(credits) == 200
        assert len({row.person_id for row in credits}) == 200

    xml = (
        "<movie><title>大规模演职员</title>"
        + "".join(f"<actor><name>A{i}</name><role>R</role></actor>" for i in range(260))
        + "</movie>"
    )
    parsed = parse_nfo(xml)
    assert len(parsed["cast"]) == 200
    assert parsed["cast"][0]["name"] == "A0" and parsed["cast"][-1]["name"] == "A199"


# --------------------------------------------------------------------------- #
# Probe / subtitle extraction / danmaku / range hard limits
# --------------------------------------------------------------------------- #


def test_probe_output_limit_and_trimmed_raw(tmp_path, ffmpeg_available):
    from solune.probe import run_ffprobe

    script = tmp_path / "huge_probe.py"
    script.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        'sys.stdout.write(\'{"format":{"format_name":"matroska"},"streams":[\' + '
        '\'{"codec_type":"video","codec_name":"h264"},\' * 300000 + '
        '\'{"codec_type":"audio","codec_name":"aac"}]}\')\n',
        encoding="utf-8",
    )
    script.chmod(0o755)
    fake = Settings(data_dir=tmp_path / "probe-data", ffprobe=str(script))
    assert asyncio.run(run_ffprobe(fake, tmp_path / "huge.mkv")) is None

    if not ffmpeg_available:
        pytest.skip("ffmpeg/ffprobe are not installed")
    video = tmp_path / "probe.mp4"
    make_video(video, duration=0.5)
    probe = asyncio.run(run_ffprobe(Settings(data_dir=tmp_path / "probe-real"), video))
    assert probe is not None
    assert set(probe.raw) == {"format", "streams"}
    allowed = {
        "index",
        "codec_type",
        "codec_name",
        "profile",
        "width",
        "height",
        "channels",
        "sample_rate",
        "bit_rate",
        "disposition",
        "tags",
    }
    assert probe.raw["streams"]
    assert all(set(stream) <= allowed for stream in probe.raw["streams"])
    assert len(str(probe.raw)) < 64 * 1024


def test_danmaku_skips_malformed_entries_and_handles_overflow():
    from solune.danmaku import DanmakuService, normalize_comment
    from solune.plugins.registry import Registration

    normalized = normalize_comment({"time": 1, "mode": float("inf"), "color": 1, "text": "正常"})
    assert normalized is not None and normalized["mode"] == 1
    assert normalize_comment({"time": 1, "mode": 10**400, "text": "大数"})["mode"] == 1

    class Bad(dict):
        def get(self, *_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError("malformed entry")

    class Provider:
        async def fetch_comments(self, _context: dict[str, Any]) -> list[Any]:
            return [
                Bad(),
                {"time": 1, "mode": 2, "color": 1, "text": "第一条"},
                {"time": 2, "text": "第二条"},
            ]

    registry = SimpleNamespace(
        list=lambda point: (
            [Registration(point="danmaku.provider", name="fake", impl=Provider(), plugin_id="test.v0120")]
            if point == "danmaku.provider"
            else []
        )
    )
    service = DanmakuService(SimpleNamespace(registry=registry))
    item = MediaItem(id="v0120-danmaku", kind="movie", title="弹幕测试")
    result = asyncio.run(service.fetch(None, item))
    assert [comment["text"] for comment in result["comments"]] == ["第一条", "第二条"]
    assert result["providers"] == ["fake"]


def test_stream_range_oversized_numbers_return_416(admin_client, movie_library):
    tc = admin_client
    item = movie_library["item"]
    file_id = item["files"][0]["id"]
    size = item["files"][0]["size"]
    url = f"/api/v1/media/files/{file_id}/stream"
    huge = "9" * 5000
    for header in (f"bytes=0-{huge}", f"bytes={huge}-"):
        response = tc.get(url, headers={"Range": header})
        assert response.status_code == 416
        assert response.headers["content-range"] == f"bytes */{size}"
    normal = tc.get(url, headers={"Range": "bytes=0-9"})
    assert normal.status_code == 206


# --------------------------------------------------------------------------- #
# Local storage symlink escape / images cache / live transcode remote cap
# --------------------------------------------------------------------------- #


def test_local_walk_skips_escaping_symlink_files_and_keeps_internal_ones(tmp_path):
    from solune.storage import LocalStorageBackend

    root = tmp_path / "root"
    root.mkdir()
    inside = root / "inside.mkv"
    inside.write_bytes(b"inside")
    outside = tmp_path / "outside.mkv"
    outside.write_bytes(b"outside")
    (root / "alias.mkv").symlink_to(inside)
    (root / "escape.mkv").symlink_to(outside)
    backend = LocalStorageBackend()
    found = list(backend.walk(str(root), {"mkv"}))
    assert sorted(entry.rel_path for entry in found) == ["alias.mkv", "inside.mkv"]
    assert "escape.mkv" in backend.last_walk_failures


def test_image_cache_budget_and_photo_variant_cleanup(tmp_path):
    from solune.images import ImageService

    images_dir = tmp_path / "images"
    service = ImageService(images_dir, tmp_path / "photos", max_bytes=32_000)
    for index in range(12):
        buffer = io.BytesIO()
        Image.new("RGB", (200, 300), (index * 15 % 255, 40, 60)).save(buffer, "JPEG", quality=90)
        service.import_bytes(buffer.getvalue())
    service._enforce_cache_limit()
    assert service.cache_size_bytes() <= 32_000
    assert any(path.suffix == ".src" for path in images_dir.rglob("*"))
    assert any(path.suffix == ".jpg" for path in images_dir.rglob("*"))

    photo = tmp_path / "photo.jpg"
    Image.new("RGB", (120, 90), (1, 2, 3)).save(photo, "JPEG")
    photo_service = ImageService(tmp_path / "i2", tmp_path / "p2")
    first = photo_service.photo_variant("file-1", photo, "sm")
    assert first is not None and first.exists()
    stat = photo.stat()
    os.utime(photo, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    second = photo_service.photo_variant("file-1", photo, "sm")
    assert second is not None and second.exists() and second != first
    assert not first.exists()


def test_remote_storage_download_limits_sdk_and_plugins(tmp_path, monkeypatch):
    from solune_storage_cloud import CloudAdapter
    from solune_storage_webdav import WebdavBackend

    import solune_plugin_sdk.storage as sdk_storage

    assert remote_download_limit(5) == 5
    monkeypatch.setattr(sdk_storage, "MAX_REMOTE_DOWNLOAD_BYTES", 10)
    assert remote_download_limit(0) == 10
    with pytest.raises(RuntimeError):
        remote_download_limit(11)
    target = tmp_path / "limited.bin"
    with pytest.raises(RuntimeError):
        write_limited_chunks([b"1234", b"5678"], target, max_bytes=6)
    assert target.read_bytes() == b"1234"
    with pytest.raises(RuntimeError):
        write_limited_chunks([], target, max_bytes=6, declared_size=7)

    class Bound(RemoteCacheBackend):
        seen: int | None = None

        def remote_exists(self, root_path: str) -> bool:
            return True

        def list_remote(self, root_path: str) -> list[RemoteFile]:
            return [RemoteFile(rel_path="a.mp4", remote_id="id", size=4, mtime=1.0)]

        def download_remote(
            self,
            remote_id: str,
            root_path: str,
            rel_path: str,
            local_path: Path,
            max_bytes: int | None = None,
        ) -> None:
            self.seen = max_bytes
            Path(local_path).write_bytes(b"DATA")

    backend = Bound({}, cache_root=tmp_path / "cache", storage_id="r")
    walked = list(backend.walk("/", {"mp4"}))
    assert walked and backend.seen == 4

    class Huge(Bound):
        def list_remote(self, root_path: str) -> list[RemoteFile]:
            return [RemoteFile(rel_path="b.mp4", remote_id="id", size=11, mtime=1.0)]

    huge = Huge({}, cache_root=tmp_path / "cache2", storage_id="r2")
    assert list(huge.walk("/", {"mp4"})) == []
    assert "b.mp4" in huge.last_walk_failures

    class Resp:
        status_code = 200
        headers = {"content-length": "8"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_bytes(self, size: int = 65536):
            yield b"12345"
            yield b"678"

    webdav_client = SimpleNamespace(stream=lambda method, url: Resp())
    webdav = WebdavBackend(
        {"url": "https://dav.test/root"}, cache_root=tmp_path / "webdav", client=webdav_client
    )
    with pytest.raises(RuntimeError, match="超过"):
        webdav.download_remote("https://dav.test/root/a.mp4", "/", "a.mp4", tmp_path / "wd.bin", max_bytes=4)

    class CloudResp(Resp):
        headers: dict[str, str] = {}

    cloud_client = SimpleNamespace(stream=lambda method, url, headers=None: CloudResp())
    adapter = CloudAdapter({}, client=cloud_client)
    with pytest.raises(RuntimeError, match="超过"):
        adapter.download_to("https://cdn.test/x", tmp_path / "cloud.bin", max_bytes=4)


# --------------------------------------------------------------------------- #
# Process sandbox / marketplace rollback / scan lock
# --------------------------------------------------------------------------- #


def test_process_sandbox_bwrap_limits_and_startup_failure_cleanup(tmp_path, monkeypatch):
    from solune.plugins.process import ProcessRpc
    from solune.plugins.sandbox import SandboxSpec

    manifest = {
        "plugin": {"id": "v0120.bwrap"},
        "process": {"command": [sys.executable, "worker.py"], "sandbox": "auto"},
    }
    spec = SandboxSpec.from_manifest(
        plugin_id="v0120.bwrap", manifest=manifest, cwd=tmp_path, command=[sys.executable, "worker.py"]
    )
    monkeypatch.setattr("solune.plugins.sandbox.shutil.which", lambda name: "/usr/bin/bwrap")
    argv, _env, preexec, backend = spec.launch()
    assert backend == "bwrap" and argv[0] == "/usr/bin/bwrap"
    assert callable(preexec) and spec.preexec("none") is None

    monkeypatch.setattr(SandboxSpec, "bubblewrap_args", lambda self: ["/bin/false"])
    assert asyncio.run(spec.bwrap_usable()) is False
    monkeypatch.setattr(
        SandboxSpec,
        "bubblewrap_args",
        lambda self: [sys.executable, "-c", "import sys; sys.exit(0)"],
    )
    assert asyncio.run(spec.bwrap_usable()) is True

    worker = tmp_path / "worker.py"
    worker.write_text(
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    msg = json.loads(line)\n"
        "    if msg.get('method') == 'ping':\n"
        "        print(json.dumps({'id': msg['id'], 'error': 'boom'}), flush=True)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(SandboxSpec, "bubblewrap_args", lambda self: [sys.executable, "worker.py"])

    async def usable(self, timeout: float = 5.0) -> bool:  # noqa: ASYNC109
        return True

    monkeypatch.setattr(SandboxSpec, "bwrap_usable", usable)
    rpc = ProcessRpc("v0120.proc", tmp_path, [sys.executable, "worker.py"], sandbox=spec)

    async def run_no_downgrade() -> None:
        with pytest.raises(RuntimeError, match="boom"):
            await asyncio.wait_for(rpc.start(), timeout=5.0)
        assert rpc.process is None and rpc._pending == {} and rpc._reader_task is None
        assert rpc._stderr_task is None
        assert spec.mode == "auto"

    asyncio.run(run_no_downgrade())

    async def unusable(self, timeout: float = 5.0) -> bool:  # noqa: ASYNC109
        return False

    monkeypatch.setattr(SandboxSpec, "bwrap_usable", unusable)
    spec2 = SandboxSpec.from_manifest(
        plugin_id="v0120.bwrap2",
        manifest={"plugin": {"id": "v0120.bwrap2"}, "process": {"command": [sys.executable, "worker.py"]}},
        cwd=tmp_path,
        command=[sys.executable, "worker.py"],
    )
    rpc2 = ProcessRpc("v0120.proc2", tmp_path, [sys.executable, "worker.py"], sandbox=spec2)

    async def run_fallback_cleanup() -> None:
        with pytest.raises(RuntimeError, match="boom"):
            await asyncio.wait_for(rpc2.start(), timeout=5.0)
        assert spec2.mode == "limits"
        assert rpc2.process is None and rpc2._pending == {}
        assert rpc2._reader_task is None and rpc2._stderr_task is None

    asyncio.run(run_fallback_cleanup())


def test_marketplace_failed_update_rolls_back_previous_plugin(admin_client, monkeypatch):
    from solune.marketplace import MarketError

    tc = admin_client
    ctx = tc.app.state.ctx
    plugin_id = "theme.v0120rollback"

    def zip_for(version: str, *, broken: bool = False) -> bytes:
        manifest = (
            "[plugin]\n"
            f'id = "{plugin_id}"\n'
            f'name = "Rollback {version}"\n'
            f'version = "{version}"\n'
            'solune_api = ">=1.0,<2.0"\n'
            'type = ["capability"]\n'
            + ('depends_on = ["missing.dependency"]\n' if broken else "")
            + "\n[[capabilities]]\n"
            'point = "theme"\n'
            'name = "rollback"\n'
            "\n[capabilities.meta]\n"
            'label = "Rollback"\n'
            'tokens = { "--sol-gold" = "#123456" }\n'
        )
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("solune-plugin.toml", manifest)
        return buffer.getvalue()

    import hashlib as _hashlib

    versions = {"1.0.0": zip_for("1.0.0")}
    versions["2.0.0"] = zip_for("2.0.0", broken=True)
    index = {
        "version": 1,
        "name": "Test",
        "plugins": [
            {
                "id": plugin_id,
                "name": "Rollback",
                "version": "1.0.0",
                "sha256": _hashlib.sha256(versions["1.0.0"]).hexdigest(),
            },
            {
                "id": plugin_id,
                "name": "Rollback",
                "version": "2.0.0",
                "sha256": _hashlib.sha256(versions["2.0.0"]).hexdigest(),
            },
        ],
    }
    monkeypatch.setattr(ctx.settings, "market_allow_unsigned", True)

    async def fake_fetch_index(force: bool = False) -> dict[str, Any]:
        return index

    async def fake_download(entry: dict[str, Any]) -> bytes:
        return versions[str(entry["version"])]

    monkeypatch.setattr(ctx.marketplace, "fetch_index", fake_fetch_index)
    monkeypatch.setattr(ctx.marketplace, "_download_package", fake_download)

    async def run() -> None:
        try:
            installed = await ctx.marketplace.install(plugin_id, "1.0.0")
            assert installed["ok"] is True and installed["status"] == "running"
            await ctx.runtime.update_config(plugin_id, {"accent": "#123456"})
            with pytest.raises(MarketError, match="回滚"):
                await ctx.marketplace.update(plugin_id)
            state = ctx.runtime.states[plugin_id]
            assert state.status == "running" and state.record.version == "1.0.0"
            plugin_file = ctx.settings.plugins_dir / plugin_id / "solune-plugin.toml"
            assert 'version = "1.0.0"' in plugin_file.read_text(encoding="utf-8")
            assert not list(ctx.settings.plugins_dir.glob(".market-backup-*"))
            config = await ctx.runtime.get_config(plugin_id)
            assert config.get("accent") == "#123456"
        finally:
            if plugin_id in ctx.runtime.states:
                await ctx.marketplace.uninstall(plugin_id)

    tc.portal.call(run)  # type: ignore[attr-defined]


def test_scanner_extracts_backdrop_outside_write_transaction(admin_client, ffmpeg_available, monkeypatch):
    if not ffmpeg_available:
        pytest.skip("ffmpeg is required")
    tc = admin_client
    ctx = tc.app.state.ctx
    original = ctx.scanner._make_backdrop
    lock_free: list[bool] = []

    async def checking(abs_path: str, duration_ms: int) -> str | None:
        conn = sqlite3.connect(str(ctx.settings.db_path), timeout=0.2)
        try:
            conn.execute("BEGIN IMMEDIATE")
            lock_free.append(True)
            conn.rollback()
        except sqlite3.OperationalError:
            lock_free.append(False)
        finally:
            conn.close()
        return await original(abs_path, duration_ms)

    monkeypatch.setattr(ctx.scanner, "_make_backdrop", checking)
    root = tc.tmp_path / "v0120-lock"  # type: ignore[attr-defined]
    make_video(root / "背景测试 (2024)" / "背景测试.2024.mp4", duration=1.0)
    library, result = create_library_via_api(tc, "v0120lock", "movie", root)
    assert result["failed"] == 0
    assert lock_free == [True]
    item = get_item(tc, top_items(tc, library["id"])[0]["id"])
    assert item["backdrop"]


# --------------------------------------------------------------------------- #
# Auth proxy IP / logout / role sessions / query bounds / search total / visibility
# --------------------------------------------------------------------------- #


def test_trusted_proxy_ip_resolution_and_atomic_logout(admin_client):
    from solune.api.deps import _resolve_client_ip

    assert (
        _resolve_client_ip(
            "203.0.113.9",
            real_ip="198.51.100.1",
            forwarded_for="198.51.100.2",
            trusted_proxies=["127.0.0.1"],
        )
        == "203.0.113.9"
    )
    assert (
        _resolve_client_ip(
            "127.0.0.1",
            real_ip=None,
            forwarded_for="198.51.100.7, 203.0.113.5",
            trusted_proxies=["127.0.0.1", "10.0.0.0/8"],
        )
        == "203.0.113.5"
    )
    assert (
        _resolve_client_ip(
            "10.0.0.5",
            real_ip="198.51.100.9",
            forwarded_for="198.51.100.8",
            trusted_proxies=["10.0.0.0/8", "127.0.0.1"],
        )
        == "198.51.100.9"
    )
    assert (
        _resolve_client_ip("::1", real_ip="not-an-ip", forwarded_for=None, trusted_proxies=["::1"]) == "::1"
    )

    tc = admin_client
    tc.headers.pop("Authorization", None)
    login = tc.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "solune-admin-123"},
    ).json()
    token = login["refreshToken"]
    assert tc.post("/api/v1/auth/logout", json={"refreshToken": token}).status_code == 200
    # Repeating logout with the revoked token must not raise StaleDataError.
    assert tc.post("/api/v1/auth/logout", json={"refreshToken": token}).status_code == 200
    assert tc.post("/api/v1/auth/refresh", json={"refreshToken": token}).status_code == 401


def test_admin_role_change_stops_sessions_and_query_bounds(admin_client, movie_library):
    tc = admin_client
    ctx = tc.app.state.ctx
    guest = create_user_and_login(tc, "v0120guest", "guest-pass-12345")
    item = movie_library["item"]
    file_id = item["files"][0]["id"]
    session_id = "v0120-role-session"

    async def seed() -> None:
        async with ctx.sessionmaker() as session:
            session.add(
                PlaybackSession(
                    id=session_id,
                    user_id=guest["user"]["id"],
                    item_id=item["id"],
                    file_id=file_id,
                    mode="remux",
                    token="token",
                    status="active",
                )
            )
            await session.commit()

    tc.portal.call(seed)  # type: ignore[attr-defined]
    response = tc.patch(f"/api/v1/admin/users/{guest['user']['id']}", json={"role": "admin"})
    assert response.status_code == 200, response.text

    async def status() -> str | None:
        async with ctx.sessionmaker() as session:
            row = await session.get(PlaybackSession, session_id)
            return row.status if row is not None else None

    assert tc.portal.call(status) == "stopped"  # type: ignore[attr-defined]

    library_id = movie_library["library"]["id"]
    huge = 10**30
    assert tc.get(f"/api/v1/libraries/{library_id}/items", params={"page": huge}).status_code == 422
    assert tc.get(f"/api/v1/libraries/{library_id}/items", params={"year_from": huge}).status_code == 422
    assert tc.get("/api/v1/admin/review", params={"offset": huge}).status_code == 422
    assert tc.get("/api/v1/admin/items", params={"page": huge}).status_code == 422
    assert tc.patch(f"/api/v1/admin/libraries/{library_id}", json={"sortOrder": huge}).status_code == 422


def test_search_total_is_stable_across_page_windows(admin_client):
    tc = admin_client
    ctx = tc.app.state.ctx

    async def seed() -> None:
        async with ctx.sessionmaker() as session:
            for index in range(60):
                item = MediaItem(
                    kind="movie",
                    title=f"BulkSearchToken {index:03d}",
                    sort_title=f"bulksearchtoken {index:03d}",
                    status="ready",
                )
                session.add(item)
                await session.flush()
                await ctx.search.index_item(session, item)
            await session.commit()

    tc.portal.call(seed)  # type: ignore[attr-defined]
    small = tc.get("/api/v1/search", params={"q": "BulkSearchToken", "limit": 10}).json()
    large = tc.get("/api/v1/search", params={"q": "BulkSearchToken", "limit": 100}).json()
    deep = tc.get("/api/v1/search", params={"q": "BulkSearchToken", "limit": 10, "offset": 50}).json()
    assert small["total"] == large["total"] == deep["total"] == 60
    assert len(small["items"]) == 10 and small["hasMore"] is True
    assert len(deep["items"]) == 10 and deep["hasMore"] is False


def test_related_items_and_playback_selection_respect_library_visibility(admin_client):
    from solune.api.playback import _episodes_with_files

    tc = admin_client
    guest = create_user_and_login(tc, "v0120vis", "vis-guest-pass-1")
    ctx = tc.app.state.ctx

    async def seed() -> tuple[str, str]:
        async with ctx.sessionmaker() as session:
            public_lib = Library(
                name="公开剧集库",
                kind="series",
                visibility="public",
                allowed_user_ids=[],
            )
            restricted_lib = Library(
                name="受限剧集库",
                kind="series",
                visibility="restricted",
                allowed_user_ids=[],
            )
            session.add_all([public_lib, restricted_lib])
            await session.flush()
            public_series = MediaItem(
                library_id=public_lib.id, kind="series", title="公开剧集", status="ready"
            )
            restricted_series = MediaItem(
                library_id=restricted_lib.id, kind="series", title="受限剧集", status="ready"
            )
            session.add_all([public_series, restricted_series])
            await session.flush()
            leaked = MediaItem(
                library_id=public_lib.id,
                kind="series.episode",
                title="公开条目",
                series_id=restricted_series.id,
                status="ready",
            )
            hidden_child = MediaItem(
                library_id=restricted_lib.id,
                kind="series.episode",
                title="受限子集",
                parent_id=public_series.id,
                series_id=public_series.id,
                status="ready",
            )
            session.add_all([leaked, hidden_child])
            await session.commit()
            return public_series.id, leaked.id

    public_id, leaked_id = tc.portal.call(seed)  # type: ignore[attr-defined]

    leaked_detail = tc.get(f"/api/v1/items/{leaked_id}", headers=guest["headers"])
    assert leaked_detail.status_code == 200
    assert "series" not in leaked_detail.json()["item"]

    children = tc.get(f"/api/v1/items/{public_id}/children", headers=guest["headers"]).json()
    assert children["total"] == 0 and children["items"] == []
    admin_children = tc.get(f"/api/v1/items/{public_id}/children").json()
    assert admin_children["total"] == 1

    async def check_playback() -> list[MediaItem]:
        async with ctx.sessionmaker() as session:
            user = await session.get(User, guest["user"]["id"])
            return await _episodes_with_files(session, series_id=public_id, user=user)

    assert tc.portal.call(check_playback) == []  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- #
# Script guards
# --------------------------------------------------------------------------- #


def test_seed_demo_refuses_dangerous_force_targets():
    script = Path(__file__).resolve().parents[2] / "scripts" / "seed_demo.py"
    namespace: dict[str, Any] = {"__name__": "seed_demo_v0120", "__file__": str(script)}
    exec(compile(script.read_text(encoding="utf-8"), str(script), "exec"), namespace)
    for target in (Path.cwd(), Path("/"), Path.home()):
        with pytest.raises(RuntimeError, match="protected directory"):
            namespace["build"](target, force=True)


def test_v0120_native_shell_and_admin_contracts():
    root = Path(__file__).resolve().parents[2]
    android = (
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
        / "MainActivity.java"
    ).read_text(encoding="utf-8")
    for needle in (
        "SoluneBridgeWebViewClient",
        "bridge.setWebViewClient",
        "shouldInterceptRequest",
        'getAssets().open("public" + path)',
        "/error.js",
        "/shell.js",
    ):
        assert needle in android, needle

    ios = (root / "mobile" / "capacitor" / "ios" / "App" / "App" / "AppDelegate.swift").read_text(
        encoding="utf-8"
    )
    for needle in (
        "SoluneNavigationGuard",
        "solunePageAllowed",
        "soluneNormalizeServerUrl",
        "soluneActiveServerKey",
        "Untrusted page origin",
        "setServer",
        "clearServer",
        "openSetup",
        "navigationGuard.original = original",
        "webView?.navigationDelegate = navigationGuard",
        "webView.allowsBackForwardNavigationGestures = false",
        "UIApplication.shared.open(url",
    ):
        assert needle in ios, needle

    tauri = (root / "desktop" / "tauri" / "src-tauri" / "src" / "main.rs").read_text(encoding="utf-8")
    for needle in (
        ".menu(|app| build_menu(app))",
        "download_dir()",
        "effective_geometry_size",
        "trim_end_matches",
        "on_download(|webview, event| handle_download(&webview, event))",
    ):
        assert needle in tauri, needle
    assert ".menu(menu)" not in tauri

    native = (root / "frontend" / "web" / "src" / "lib" / "native.ts").read_text(encoding="utf-8")
    assert "SoluneLink" in native and "openSetup" in native
    shell = (root / "native" / "shell" / "shell.js").read_text(encoding="utf-8")
    for needle in ("SoluneLink", "setServer", "clearServer"):
        assert needle in shell, needle

    release_verify = (root / "scripts" / "verify_release.py").read_text(encoding="utf-8")
    assert "solune:{re.escape(version)}(?![0-9A-Za-z._-])" in release_verify
    dist_verify = (root / "scripts" / "verify_python_dist.py").read_text(encoding="utf-8")
    assert "PKG-INFO missing" in dist_verify and "metadata version mismatch" in dist_verify
    smoke = (root / "scripts" / "smoke_python_dist.py").read_text(encoding="utf-8")
    assert "official plugins failed to start" in smoke
    installer = (root / "deploy" / "install.sh").read_text(encoding="utf-8")
    assert "未发现归属于当前安装目录的 systemd 单元，已保留运行时目录" in installer


def test_release_asset_assembly_rejects_unexpected_files(tmp_path):
    script = Path(__file__).resolve().parents[2] / "scripts" / "assemble_release_assets.py"
    version = re.search(
        r'__version__\s*=\s*"([^"]+)"',
        (Path(__file__).resolve().parents[2] / "backend" / "src" / "solune" / "__init__.py").read_text(
            encoding="utf-8"
        ),
    ).group(1)
    names = [
        f"solune-{version}-py3-none-any.whl",
        f"solune-{version}.tar.gz",
        f"Solune_{version}_amd64.deb",
        f"Solune-{version}-1.x86_64.rpm",
        f"Solune_{version}_amd64.AppImage",
        f"Solune_{version}_x64-setup.exe",
        f"Solune_{version}_x64_en-US.msi",
        f"Solune_{version}_universal.dmg",
        f"Solune-{version}-android.apk",
        f"Solune-{version}-android.aab",
    ]
    input_dir = tmp_path / "dist"
    input_dir.mkdir()
    for name in names:
        (input_dir / name).write_bytes(b"artifact")
    (input_dir / "internal-notes.txt").write_text("do not publish", encoding="utf-8")
    output = tmp_path / "release"
    env = {
        **os.environ,
        "PYTHONPATH": str(Path(__file__).resolve().parents[2] / "scripts"),
    }
    import subprocess

    result = subprocess.run(
        [
            sys.executable,
            str(script),
            "--input",
            str(input_dir),
            "--output",
            str(output),
            "--version",
            version,
        ],
        capture_output=True,
        text=True,
        env=env,
    )
    assert result.returncode != 0
    assert "unexpected artifact file 'internal-notes.txt'" in result.stderr
    assert not (output / "internal-notes.txt").exists()
