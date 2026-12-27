"""M4 remaining roadmap coverage: storage plugins, PG FTS, intro auto-detect, VAAPI/queue,
poster templates, TMDB/Douban fields, ASS raw subtitles, base_path, process sandbox."""

from __future__ import annotations

import asyncio
import io
import json
import math
import struct
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import (
    create_library_via_api,
    get_item,
    make_video,
    top_items,
    wait_job,
)
from fastapi.testclient import TestClient

from solune.config import Settings
from solune.db import POSTGRES_FTS_DDL, fts_ddl_for_dialect
from solune.hardware import (
    H264_CANDIDATES,
    candidate_order,
    detect_hardware,
    selftest_args,
)
from solune.intro_detect import (
    DetectionResult,
    Segment,
    classify_chapter_title,
    detect_cross_episode,
    extract_frames,
    find_aligned_segment,
    frame_fingerprint,
    frame_similarity,
    parse_chapters,
    pcm_to_frames,
)
from solune.playback import TranscodeManager, build_ffmpeg_args
from solune.posters import POSTER_TEMPLATES, render_share_poster
from solune.search import SearchService, build_fts_statement, build_pinyin_fts_statement
from solune.storage import LocalStorageBackend, RemoteCacheBackend, RemoteFile, safe_join
from solune.subtitles import srt_to_ass, subtitle_to_ass

# --------------------------------------------------------------------------- #
# Storage backend contract + plugin unit tests
# --------------------------------------------------------------------------- #


class _FakeRemote(RemoteCacheBackend):
    plugin_id = "test.remote"

    def __init__(self, files: list[tuple[str, bytes]], **kwargs: Any) -> None:
        super().__init__({}, **kwargs)
        self.files = files
        self.downloads: list[str] = []

    def remote_exists(self, root_path: str) -> bool:
        return root_path == "/ok"

    def list_remote(self, root_path: str) -> list[RemoteFile]:
        return [
            RemoteFile(rel_path=rel, remote_id=rel, size=len(data), mtime=10.0) for rel, data in self.files
        ]

    def download_remote(self, remote_id: str, root_path: str, rel_path: str, local_path: Path) -> None:
        self.downloads.append(remote_id)
        if remote_id.endswith("broken.mp4"):
            raise RuntimeError("download failed")
        data = dict(self.files)[rel_path]
        Path(local_path).write_bytes(data)


def test_remote_cache_backend_walk_manifest_resolve_and_guards(tmp_path: Path):
    cache = tmp_path / "cache"
    backend = _FakeRemote(
        [
            ("Movies/a.mp4", b"VIDEO-A"),
            ("Movies/a.zh.srt", b"SUB"),
            ("Movies/.hidden.mp4", b"NO"),
            ("Movies/broken.mp4", b"BAD"),
            ("Movies/skip.mp4", b"SKIP"),
        ],
        cache_root=cache,
        storage_id="r1",
    )
    assert backend.exists("/ok") is True and backend.exists("/missing") is False
    found = list(backend.walk("/Movies", {"mp4"}, ["skip*"]))
    assert [f.rel_path for f in found] == ["Movies/a.mp4"]
    local = Path(found[0].abs_path)
    assert local.read_bytes() == b"VIDEO-A"
    assert local.with_name("a.zh.srt").read_bytes() == b"SUB"
    assert (cache / "manifest.json").is_file()
    # cached resolve returns local file without a new download
    assert backend.resolve("/Movies", "Movies/a.mp4") == local
    before = len(backend.downloads)
    assert backend.resolve("/Movies", "Movies/a.mp4") == local
    assert len(backend.downloads) == before
    # deleting the cache file re-downloads using the manifest remote id
    local.unlink()
    assert backend.resolve("/Movies", "Movies/a.mp4").read_bytes() == b"VIDEO-A"
    assert len(backend.downloads) == before + 1
    # missing manifest entry stays missing
    assert backend.resolve("/Movies", "Movies/unknown.mp4").is_file() is False
    with pytest.raises(ValueError):
        backend.resolve("/Movies", "../../etc/passwd")
    # cancellation callback stops the walk early
    assert list(backend.walk("/Movies", {"mp4"}, should_cancel=lambda: True)) == []


def test_local_storage_backend_walk_and_safe_join(tmp_path: Path):
    root = tmp_path / "lib"
    (root / "sub").mkdir(parents=True)
    (root / "movie.mp4").write_bytes(b"x" * 10)
    (root / "sub" / "ep.mkv").write_bytes(b"y" * 12)
    (root / "sub" / "note.txt").write_text("no")
    (root / ".hidden").mkdir()
    (root / ".hidden" / "secret.mp4").write_bytes(b"z")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "pkg.mp4").write_bytes(b"z")
    backend = LocalStorageBackend()
    found = [f.rel_path for f in backend.walk(str(root), {"mp4", "mkv"})]
    assert found == ["movie.mp4", "sub/ep.mkv"]
    assert backend.exists(str(root)) is True and backend.exists(str(root / "nope")) is False
    assert backend.resolve(str(root), "movie.mp4").name == "movie.mp4"
    assert backend.resolve(str(root)) == root.resolve()
    with pytest.raises(ValueError):
        safe_join(root, "../outside")
    assert list(LocalStorageBackend().walk(str(tmp_path / "missing"), {"mp4"})) == []
    # empty file and excluded directory are skipped
    (root / "empty.mp4").write_bytes(b"")
    (root / "ignored").mkdir()
    (root / "ignored" / "x.mp4").write_bytes(b"abc")
    found2 = [f.rel_path for f in backend.walk(str(root), {"mp4"}, ["ignored"])]
    assert "empty.mp4" not in found2 and "ignored/x.mp4" not in found2


def test_webdav_plugin_parsing_and_backend(tmp_path: Path):
    from solune_storage_webdav import (
        StorageWebdavPlugin,
        WebdavBackend,
        parse_http_date,
        parse_multistatus,
    )

    xml = """<?xml version="1.0"?>
<d:multistatus xmlns:d="DAV:">
  <d:response><d:href>/dav/root/</d:href><d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop></d:propstat></d:response>
  <d:response><d:href>/dav/root/%E7%94%B5%E5%BD%B1/</d:href><d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop></d:propstat></d:response>
  <d:response><d:href>/dav/root/%E7%94%B5%E5%BD%B1/a.mp4</d:href><d:propstat><d:prop><d:resourcetype/><d:getcontentlength>12</d:getcontentlength><d:getlastmodified>Wed, 21 Oct 2015 07:28:00 GMT</d:getlastmodified></d:prop></d:propstat></d:response>
  <d:response><d:href>/dav/other/ignored.mp4</d:href><d:propstat><d:prop><d:getcontentlength>3</d:getcontentlength></d:prop></d:propstat></d:response>
</d:multistatus>"""
    parsed = parse_multistatus(xml, "https://dav.test", "/dav/root")
    assert len(parsed) == 2
    rels = [row[1] for row in parsed]
    assert "电影/a.mp4" in rels
    assert any(row[2] for row in parsed)
    file_row = next(row for row in parsed if row[1] == "电影/a.mp4")
    assert file_row[3] == 12 and file_row[4] > 0
    assert parse_http_date("not a date") == 0.0
    assert parse_http_date("Wed, 21 Oct 2015 07:28:00") > 0

    tree = {
        "https://dav.test/dav/root/": """<d:multistatus xmlns:d="DAV:">
          <d:response><d:href>/dav/root/</d:href><d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop></d:propstat></d:response>
          <d:response><d:href>/dav/root/Movies/</d:href><d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop></d:propstat></d:response>
        </d:multistatus>""",
        "https://dav.test/dav/root/Movies/": """<d:multistatus xmlns:d="DAV:">
          <d:response><d:href>/dav/root/Movies/a.mp4</d:href><d:propstat><d:prop><d:resourcetype/><d:getcontentlength>4</d:getcontentlength></d:prop></d:propstat></d:response>
        </d:multistatus>""",
    }

    class _Stream:
        def __init__(self, data: bytes, status: int = 200):
            self.data = data
            self.status_code = status

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_bytes(self, size: int = 65536):
            yield self.data

    class _FakeClient:
        def __init__(self):
            self.closed = False

        def request(self, method: str, url: str, **kwargs):
            assert method == "PROPFIND"
            if url.rstrip("/") == "https://dav.test/dav/root":
                if kwargs["headers"]["Depth"] == "0":
                    return SimpleNamespace(status_code=207, text='<d:multistatus xmlns:d="DAV:"/>')
                return SimpleNamespace(status_code=207, text=tree["https://dav.test/dav/root/"])
            if url in tree:
                return SimpleNamespace(status_code=207, text=tree[url])
            if url.rstrip("/").endswith("Movies"):
                return SimpleNamespace(status_code=207, text=tree["https://dav.test/dav/root/Movies/"])
            return SimpleNamespace(status_code=404, text="")

        def stream(self, method: str, url: str):
            return _Stream(b"DATA")

        def close(self):
            self.closed = True

    backend = WebdavBackend(
        {"url": "https://dav.test/dav/root"}, cache_root=tmp_path / "dav", client=_FakeClient()
    )
    assert backend.remote_exists("/") is True
    files = backend.list_remote("/")
    assert any(f.rel_path == "Movies/a.mp4" and f.remote_id.endswith("a.mp4") for f in files)
    walked = list(backend.walk("/", {"mp4"}))
    assert walked and Path(walked[0].abs_path).read_bytes() == b"DATA"

    bad_client = _FakeClient()
    bad_client.request = lambda *a, **k: SimpleNamespace(status_code=500, text="")  # type: ignore[method-assign]
    assert (
        WebdavBackend({"url": "https://x"}, cache_root=tmp_path / "dav2", client=bad_client).exists("/")
        is False
    )
    with pytest.raises(ValueError):
        WebdavBackend({}, cache_root=tmp_path / "dav3")

    class _Ctx:
        def __init__(self):
            self.registered: list[tuple] = []

        def register(self, *args, **kwargs):
            self.registered.append((args, kwargs))

    ctx = _Ctx()
    asyncio.run(StorageWebdavPlugin().setup(ctx))  # type: ignore[arg-type]
    assert ctx.registered and ctx.registered[0][0][0] == "storage.backend"


def test_smb_plugin_backend_and_guards(tmp_path: Path):
    from solune_storage_smb import SmbBackend, StorageSmbPlugin, unc_join

    assert unc_join("\\\\nas\\media", "Movies", "a.mp4") == "\\\\nas\\media\\Movies\\a.mp4"
    with pytest.raises(ValueError):
        unc_join("\\\\nas\\media", "..", "x")

    class _Entry:
        def __init__(self, name: str, is_dir: bool = False, size: int = 0):
            self.name = name
            self._is_dir = is_dir
            self._size = size

        def is_dir(self):
            return self._is_dir

        def stat(self):
            if self.name == "bad.mp4":
                raise OSError("broken")
            return SimpleNamespace(st_size=self._size, st_mtime=123.0)

    class _FakeFs:
        def scandir(self, path: str, **kwargs):
            if path.endswith("missing"):
                raise OSError("missing")
            if path.endswith("Movies"):
                return iter([_Entry("a.mp4", size=4), _Entry("bad.mp4", size=1), _Entry("Sub", True)])
            if path.endswith("Sub"):
                return iter([_Entry("b.mkv", size=4)])
            return iter([_Entry("Movies", True)])

        def open_file(self, path: str, mode: str = "rb", **kwargs):
            if path.endswith("bad.mp4"):
                raise OSError("broken")
            return io.BytesIO(b"DATA")

    backend = SmbBackend(
        {"server": "nas", "share": "media"}, cache_root=tmp_path / "smb", storage_id="s1", fs=_FakeFs()
    )
    assert backend.remote_exists("/") is True
    assert backend.remote_exists("/missing") is False
    files = backend.list_remote("/")
    assert {f.rel_path for f in files} == {"Movies/a.mp4", "Movies/bad.mp4", "Movies/Sub/b.mkv"}
    walked = list(backend.walk("/", {"mp4", "mkv"}))
    assert {Path(f.rel_path).name for f in walked} == {"a.mp4", "b.mkv"}
    assert Path(walked[0].abs_path).is_file()
    with pytest.raises(ValueError):
        SmbBackend({}, cache_root=tmp_path / "smb2", fs=_FakeFs())

    class _Ctx:
        def __init__(self):
            self.registered: list[tuple] = []

        def register(self, *args, **kwargs):
            self.registered.append((args, kwargs))

    ctx = _Ctx()
    asyncio.run(StorageSmbPlugin().setup(ctx))  # type: ignore[arg-type]
    assert ctx.registered and ctx.registered[0][0][0] == "storage.backend"


def test_cloud_storage_adapters_and_plugin(tmp_path: Path):
    from solune_storage_cloud import (
        AliyunAdapter,
        Cloud115Adapter,
        CloudBackend,
        QuarkAdapter,
        StorageCloudPlugin,
    )

    class _Resp:
        def __init__(self, payload: Any = None, status: int = 200):
            self._payload = payload
            self.status_code = status

        def json(self):
            if isinstance(self._payload, Exception):
                raise self._payload
            return self._payload

    class _Stream(_Resp):
        def __init__(self):
            self.status_code = 200
            self.headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_bytes(self, size: int = 65536):
            yield b"STREAM"

    class _Client:
        def __init__(self, handler):
            self.handler = handler
            self.calls: list[tuple] = []

        def post(self, url, **kwargs):
            self.calls.append(("POST", url, kwargs))
            return self.handler("POST", url, kwargs)

        def get(self, url, **kwargs):
            self.calls.append(("GET", url, kwargs))
            return self.handler("GET", url, kwargs)

        def stream(self, method, url, **kwargs):
            self.calls.append((method, url, kwargs))
            return _Stream()

        def close(self):
            pass

    # ---- Aliyun ----
    def aliyun_handler(method, url, kwargs):
        if "oauth/token" in url:
            return _Resp({"access_token": "tok"})
        if url.endswith("/adrive/v3/file/list"):
            body = kwargs.get("json") or {}
            if body.get("parent_file_id") == "root":
                return _Resp(
                    {
                        "items": [
                            {"type": "folder", "name": "Movies", "file_id": "f1"},
                            {"type": "file", "name": "top.mp4", "file_id": "top", "size": 3},
                        ],
                        "next_marker": "",
                    }
                )
            return _Resp(
                {
                    "items": [
                        {
                            "type": "file",
                            "name": "a.mp4",
                            "file_id": "file-a",
                            "size": 5,
                            "updated_at": "2024-01-01T00:00:00Z",
                        }
                    ]
                }
            )
        if "get_download_url" in url:
            return _Resp({"url": "https://download/file"})
        if url.startswith("https://download"):
            return _Resp({})
        return _Resp({}, 404)

    aliyun = AliyunAdapter({"refresh_token": "r", "drive_id": "d"}, client=_Client(aliyun_handler))
    tree = aliyun.list_tree("/Movies")
    assert tree and tree[0].rel_path == "a.mp4" and tree[0].size == 5 and tree[0].mtime > 0
    out = tmp_path / "aliyun.mp4"
    aliyun.download(tree[0].remote_id, out)
    assert out.read_bytes() == b"STREAM"
    assert aliyun.remote_exists("/Movies") is True
    aliyun.close()
    with pytest.raises(RuntimeError):
        AliyunAdapter({}, client=_Client(aliyun_handler)).list_tree("/")
    with pytest.raises(RuntimeError):
        AliyunAdapter({"refresh_token": "r"}, client=_Client(aliyun_handler)).list_tree("/")

    # ---- 115 ----
    def cloud115_handler(method, url, kwargs):
        if url.endswith("/files") and kwargs.get("params", {}).get("cid") == "0":
            return _Resp(
                {
                    "state": True,
                    "data": [
                        {"n": "Movies", "cid": "c1", "is_dir": 1},
                        {"n": "root.mp4", "fid": "f0", "s": 2, "te": "1700000000"},
                    ],
                }
            )
        if url.endswith("/files") and kwargs.get("params", {}).get("cid") == "c1":
            return _Resp({"state": True, "data": [{"n": "a.mkv", "fid": "f1", "s": 7, "te": "1700000000"}]})
        if url.endswith("/files/download"):
            return _Resp({})
        if url.startswith("https://115.dl"):
            return _Resp({})
        return _Resp({"state": False, "error": "bad"}, 200)

    c115 = Cloud115Adapter({"cookie": "c=1", "base_url": "https://115.api"}, client=_Client(cloud115_handler))
    files115 = c115.list_tree("/Movies")
    assert files115 and files115[0].rel_path == "a.mkv" and files115[0].remote_id == "f1"
    c115.download("f1", tmp_path / "115.mkv")
    assert (tmp_path / "115.mkv").read_bytes() == b"STREAM"
    assert c115.remote_exists("/") is True
    with pytest.raises(RuntimeError):
        Cloud115Adapter({"cookie": "x"}, client=_Client(lambda *a: _Resp({"state": False}, 200))).list_tree(
            "/"
        )
    with pytest.raises(RuntimeError):
        Cloud115Adapter({}, client=_Client(cloud115_handler))
    with pytest.raises(RuntimeError):
        Cloud115Adapter({"cookie": "x"}, client=_Client(lambda *a: _Resp(None, 500))).list_tree("/")

    # ---- Quark ----
    def quark_handler(method, url, kwargs):
        if "file/sort" in url and kwargs.get("params", {}).get("pdir_fid") == "0":
            return _Resp(
                {
                    "code": 0,
                    "data": {
                        "list": [
                            {"fid": "d1", "file_name": "Shows", "dir": True, "file_type": 0},
                            {"fid": "f0", "file_name": "root.mp4", "dir": False, "size": 2},
                        ]
                    },
                }
            )
        if "file/sort" in url and kwargs.get("params", {}).get("pdir_fid") == "d1":
            return _Resp(
                {
                    "code": 0,
                    "data": {
                        "list": [
                            {
                                "fid": "f1",
                                "file_name": "ep.mp4",
                                "dir": False,
                                "size": 9,
                                "updated_at": 1700000000000,
                            }
                        ]
                    },
                }
            )
        if "file/download" in url:
            return _Resp({"code": 0, "data": [{"download_url": "https://quark.dl/file"}]})
        if url.startswith("https://quark.dl"):
            return _Resp({})
        return _Resp({"code": 1, "message": "bad"})

    quark = QuarkAdapter({"cookie": "q=1", "base_url": "https://quark.api"}, client=_Client(quark_handler))
    filesq = quark.list_tree("/Shows")
    assert filesq and filesq[0].rel_path == "ep.mp4" and filesq[0].size == 9 and filesq[0].mtime > 0
    quark.download("f1", tmp_path / "quark.mp4")
    assert (tmp_path / "quark.mp4").read_bytes() == b"STREAM"
    assert quark.remote_exists("/Shows") is True
    with pytest.raises(RuntimeError):
        QuarkAdapter({"cookie": "x"}, client=_Client(lambda *a: _Resp({"code": 1}, 500))).list_tree("/")
    with pytest.raises(RuntimeError):
        QuarkAdapter({}, client=_Client(quark_handler))
    with pytest.raises(RuntimeError):
        QuarkAdapter({"cookie": "x"}, client=_Client(lambda *a: _Resp({"code": 1}, 500))).list_tree("/")

    # ---- CloudBackend + plugin setup ----
    fake_adapter = SimpleNamespace(
        list_tree=lambda path: [RemoteFile(rel_path="a.mp4", remote_id="id", size=4, mtime=1.0)],
        remote_exists=lambda path: True,
        download=lambda remote_id, local: Path(local).write_bytes(b"DATA"),
        close=lambda: None,
        provider="aliyun",
    )
    backend = CloudBackend(
        {"provider": "aliyun"}, cache_root=tmp_path / "cloud", storage_id="c1", adapter=fake_adapter
    )
    assert backend.list_remote("/")[0].remote_id == "id"
    assert backend.exists("/") is True
    walked = list(backend.walk("/", {"mp4"}))
    assert walked and Path(walked[0].abs_path).read_bytes() == b"DATA"
    with pytest.raises(ValueError):
        CloudBackend({"provider": "unknown"}, cache_root=tmp_path / "cloud2")

    class _Ctx:
        def __init__(self):
            self.registered: list[tuple] = []

        def register(self, *args, **kwargs):
            self.registered.append((args, kwargs))

    ctx = _Ctx()
    asyncio.run(StorageCloudPlugin().setup(ctx))  # type: ignore[arg-type]
    assert ctx.registered and ctx.registered[0][0][0] == "storage.backend"


def test_admin_storage_api_and_remote_library_scan(admin_client, tmp_path: Path):
    tc = admin_client
    listed = tc.get("/api/v1/admin/storages").json()
    assert any(row["pluginId"] == "local" for row in listed["items"])
    available = {row["pluginId"] for row in listed["availablePlugins"]}
    assert {"local", "storage.webdav", "storage.smb", "storage.cloud"} <= available

    assert (
        tc.post("/api/v1/admin/storages", json={"pluginId": "nope", "name": "x", "config": {}}).status_code
        == 422
    )
    created = tc.post(
        "/api/v1/admin/storages",
        json={
            "pluginId": "storage.webdav",
            "name": " NAS ",
            "config": {"url": "https://dav.test", "username": "u"},
            "enabled": True,
        },
    )
    assert created.status_code == 200, created.text
    storage = created.json()["storage"]
    assert storage["name"] == "NAS" and storage["builtin"] is False
    storage_id = storage["id"]
    patched = tc.patch(
        f"/api/v1/admin/storages/{storage_id}",
        json={"name": "家庭 NAS", "config": {"url": "https://dav.test/v2"}, "enabled": False},
    )
    assert patched.json()["storage"]["name"] == "家庭 NAS" and patched.json()["storage"]["enabled"] is False
    assert tc.patch("/api/v1/admin/storages/missing", json={"name": "x"}).status_code == 404
    local = next(row for row in listed["items"] if row["pluginId"] == "local")
    assert tc.delete("/api/v1/admin/storages/local").status_code == 422
    _ = local

    # Remote path validation + full scan/stream through a fake remote backend.
    # A disabled storage cannot be used by new library paths; re-enable it for the scan flow.
    disabled_lib = tc.post(
        "/api/v1/admin/libraries",
        json={
            "name": "停用库",
            "kind": "movie",
            "paths": [{"rootPath": "/ok", "storageId": storage_id}],
        },
    )
    assert disabled_lib.status_code == 422 and "停用" in disabled_lib.json()["error"]["message"]
    re_enabled = tc.patch(f"/api/v1/admin/storages/{storage_id}", json={"enabled": True})
    assert re_enabled.status_code == 200 and re_enabled.json()["storage"]["enabled"] is True
    ctx = tc.app.state.ctx
    root = tmp_path / "remote-src"
    video = root / "电影 (2024)" / "远程电影.mp4"
    make_video(video, duration=1.0)
    cache_dir = tmp_path / "remote-cache"
    fake_backend = _FakeRemote(
        [("电影 (2024)/远程电影.mp4", video.read_bytes())],
        cache_root=cache_dir,
        storage_id=storage_id,
    )
    original_backend_for = ctx.storages.backend_for

    def fake_backend_for(plugin_id, config=None, *, storage_id="local"):  # type: ignore[no-untyped-def]
        if plugin_id == "storage.webdav":
            return fake_backend
        return original_backend_for(plugin_id, config, storage_id=storage_id)

    ctx.storages.backend_for = fake_backend_for  # type: ignore[method-assign]
    rejected = tc.post(
        "/api/v1/admin/libraries",
        json={
            "name": "远程库",
            "kind": "movie",
            "paths": [{"rootPath": "/bad", "storageId": storage_id}],
        },
    )
    assert rejected.status_code == 422 and rejected.json()["error"]["code"] == "invalid_path"
    lib_response = tc.post(
        "/api/v1/admin/libraries",
        json={
            "name": "远程库",
            "kind": "movie",
            "paths": [{"rootPath": "/ok", "storageId": storage_id}],
        },
    )
    assert lib_response.status_code == 200, lib_response.text
    library = lib_response.json()["library"]
    assert library["paths"][0]["storageId"] == storage_id and library["paths"][0]["rootPath"] == "/ok"
    scan = tc.post(f"/api/v1/admin/libraries/{library['id']}/scan", json={"full": False})
    job = wait_job(tc, scan.json()["jobId"])
    assert job["status"] == "succeeded" and job["result"]["new"] == 1
    item = get_item(tc, top_items(tc, library["id"])[0]["id"])
    assert item["files"][0]["id"]
    stream = tc.get(f"/api/v1/media/files/{item['files'][0]['id']}/stream")
    assert stream.status_code == 200 and len(stream.content) > 100
    # storage in use cannot be deleted
    assert tc.delete(f"/api/v1/admin/storages/{storage_id}").status_code == 422
    assert tc.delete(f"/api/v1/admin/libraries/{library['id']}").status_code == 200
    assert tc.delete(f"/api/v1/admin/storages/{storage_id}").status_code == 200
    assert tc.get("/api/v1/admin/libraries").json()["storages"]


# --------------------------------------------------------------------------- #
# PostgreSQL FTS dialect + SearchService branch tests
# --------------------------------------------------------------------------- #


class _Rows:
    def __init__(self, rows: list[tuple]):
        self.rows = rows

    def all(self):
        return self.rows


class _PgBind:
    dialect = SimpleNamespace(name="postgresql")


class _FakePgSession:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.fail_fts = False

    def get_bind(self):
        return _PgBind()

    async def execute(self, statement, params=None):
        sql = str(statement)
        self.calls.append((sql, dict(params or {})))
        if "SELECT p.name" in sql:
            return _Rows([("演员甲",), ("导演乙",)])
        if "to_tsquery" in sql:
            if self.fail_fts:
                raise RuntimeError("bad tsquery")
            return _Rows([("pg-fts",)])
        if "SELECT item_id FROM media_fts_py WHERE" in sql:
            return _Rows([("pg-py",)])
        if "SELECT id FROM media_items" in sql:
            return _Rows([("pg-like",)])
        return _Rows([])


def test_postgres_fts_sql_builders_and_search_service():
    assert POSTGRES_FTS_DDL[0].startswith("CREATE TABLE IF NOT EXISTS media_fts")
    assert any("tsvector" in stmt and "GIN" in stmt for stmt in POSTGRES_FTS_DDL)
    assert "fts5" in fts_ddl_for_dialect("sqlite")[0]
    assert fts_ddl_for_dialect("postgresql") == POSTGRES_FTS_DDL
    stmt = build_fts_statement("postgresql", ["你好", "世界"], "and", 5)
    assert stmt.params["expr"] == "你好 & 世界" and "ts_rank" in stmt.sql
    or_stmt = build_fts_statement("postgres", ["a", "b"], "or", 5)
    assert or_stmt.params["expr"] == "a | b"
    empty = build_fts_statement("postgresql", [], "and", 5)
    assert "1 = 0" in empty.sql
    sqlite_stmt = build_fts_statement("sqlite", ["a", 'b"c'], "or", 5)
    assert "OR" in sqlite_stmt.params["expr"] and '""' in sqlite_stmt.params["expr"]
    py = build_pinyin_fts_statement("sqlite", "qing", 5)
    assert py.params["expr"] == '"qing"'

    service = SearchService()
    fake = _FakePgSession()
    item = SimpleNamespace(
        id="item-pg",
        title="让子弹飞",
        original_title="",
        aliases=[],
        genres=["剧情"],
        tags=[],
        overview="简介",
    )

    async def run():
        await service.index_item(fake, item)
        assert any("ON CONFLICT (item_id)" in sql for sql, _ in fake.calls)
        ids = await service.search_ids(fake, "hello world")
        assert ids[0] == "pg-py" and "pg-fts" in ids and "pg-like" in ids
        ids_cn = await service.search_ids(fake, "让子弹飞")
        assert "pg-fts" in ids_cn
        fake.fail_fts = True
        fallback = await service._fts_ids(fake, ["坏查询"], "and", 5)
        assert fallback == []
        assert service._quoted('x"y') == '"x""y"'

    asyncio.run(run())

    class _Broken:
        def get_bind(self):
            raise RuntimeError("detached")

    assert SearchService.dialect_of(_Broken()) == "sqlite"  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# Intro / outro auto detection
# --------------------------------------------------------------------------- #


def _tone(freq: float, seconds: float = 1.0, rate: int = 4000, amp: int = 9000) -> bytes:
    samples = [int(amp * math.sin(2 * math.pi * freq * i / rate)) for i in range(int(rate * seconds))]
    return struct.pack(f"<{len(samples)}h", *samples)


def test_intro_detection_fingerprints_alignment_and_chapters():
    for title, kind in (
        ("Opening", "intro"),
        ("OP 01", "intro"),
        ("片头曲", "intro"),
        ("Ending", "outro"),
        ("ED", "outro"),
        ("片尾", "outro"),
        ("End Credits", "outro"),
        ("Main Story", None),
        ("", None),
    ):
        assert classify_chapter_title(title) == kind

    chapters = parse_chapters(
        {
            "chapters": [
                {"start_time": "0.0", "end_time": "20.0", "tags": {"title": "Opening"}},
                {"start_time": "20.0", "end_time": "100.0", "tags": {"title": "Main"}},
                {"start_time": "100.0", "end_time": "130.0", "tags": {"title": "片尾曲"}},
                {"start_time": "130.0", "end_time": "140.0", "title": "ED"},
                {"start_time": "bad", "end_time": "x", "tags": {"title": "OP"}},
                {"start_time": "5", "end_time": "5", "tags": {"title": "Intro"}},
            ]
        }
    )
    assert chapters["intro"].to_dict() == {
        "startMs": 0,
        "endMs": 20000,
        "source": "chapters",
        "confidence": 1.0,
        "count": 1,
    }
    assert chapters["outro"].start_ms == 100000 and chapters["outro"].end_ms == 130000
    assert parse_chapters({"chapters": "bad"}) == {}

    frame220 = frame_fingerprint(list(struct.unpack("<4000h", _tone(220))))
    frame220b = frame_fingerprint(list(struct.unpack("<4000h", _tone(220, amp=4000))))
    frame500 = frame_fingerprint(list(struct.unpack("<4000h", _tone(500))))
    assert frame220 and frame220b and frame500
    assert frame_similarity(frame220, frame220) > 0.99
    assert frame_similarity(frame220, frame220b) > 0.95
    assert frame_similarity(frame220, frame500) < 0.9
    assert frame_similarity(None, frame220) == 0.0
    assert frame_fingerprint([]) is None
    assert frame_fingerprint([0] * 4000) is None
    frames = pcm_to_frames(_tone(220, seconds=2.0))
    assert len(frames) == 2 and all(f is not None for f in frames)
    assert pcm_to_frames(b"") == []

    A = [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    B = [0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    C = [0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    D = [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0]
    E = [0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]
    F = [0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0]
    a = [C, C] + [A] * 6 + [D, D]
    b = [E, E, E] + [A] * 6 + [F]
    match = find_aligned_segment(a, b, max_shift=6, max_len=20)
    assert match is not None
    a_start, a_end, b_start, b_end, confidence = match
    assert a_start == 2 and a_end == 8 and b_start == 3 and b_end == 9 and confidence > 0.99
    assert find_aligned_segment([A, A, A], [A, A, A], max_shift=2, max_len=10) is None
    assert find_aligned_segment([B] * 8, [A] * 8, max_shift=1, max_len=10) is None

    episodes = [
        [C, C] + [A] * 6 + [D, D, D, D],
        [E, E, E] + [A] * 6 + [F, F, F],
    ]
    intro = detect_cross_episode(episodes, window_seconds=30, kind="intro")
    assert intro is not None
    # Different cold-open offsets are aggregated to a median segment length of 6s.
    assert intro.end_ms - intro.start_ms == 6000 and intro.source == "fingerprint"
    assert intro.count == 2
    outro = detect_cross_episode(
        episodes, window_seconds=30, kind="outro", episode_durations_ms=[12000, 12000]
    )
    assert outro is not None and outro.end_ms > outro.start_ms
    assert detect_cross_episode(episodes[:1], window_seconds=30) is None
    assert detect_cross_episode([[B] * 8, [A] * 8], window_seconds=30) is None


def test_intro_detection_service_chapters_and_api(admin_client, series_library, monkeypatch):
    tc = admin_client
    ctx = tc.app.state.ctx
    series = series_library["series"]

    async def fake_chapters(ffprobe_bin: str, source: str, timeout: float = 20.0):  # noqa: ASYNC109
        _ = ffprobe_bin, timeout
        assert str(source)
        return {
            "intro": Segment(start_ms=5000, end_ms=95000, source="chapters", confidence=1.0, count=1),
        }

    async def fake_extract(*args, **kwargs):
        return [[1.0] + [0.0] * 7] * 3

    monkeypatch.setattr("solune.intro_detect.probe_chapters", fake_chapters)
    monkeypatch.setattr("solune.intro_detect.extract_frames", fake_extract)
    response = tc.post(f"/api/v1/items/{series['id']}/skip-marks/auto")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["detection"]["episodes"] == 2
    assert data["suggested"]["intro"]["source"] == "chapters"
    assert data["suggested"]["intro"]["startMs"] == 5000 and data["suggested"]["intro"]["endMs"] == 95000
    assert data["auto"]["intro"]["source"] == "chapters"
    # cached on subsequent GET
    fetched = tc.get(f"/api/v1/items/{series['id']}/skip-marks").json()
    assert fetched["suggested"]["intro"]["source"] == "chapters"

    # refresh recomputes; empty result keeps notes
    async def empty_detect(session, item):
        return DetectionResult(episodes=0, notes=["没有可分析的视频文件"])

    monkeypatch.setattr(ctx.intro, "detect", empty_detect)
    refreshed = tc.post(f"/api/v1/items/{series['id']}/skip-marks/auto", params={"refresh": True}).json()
    assert refreshed["detection"]["notes"] == ["没有可分析的视频文件"]
    # episodes delegate to the series target
    episode_id = series_library["episodes"][0]["id"]
    assert tc.post(f"/api/v1/items/{episode_id}/skip-marks/auto").status_code == 200


def test_intro_extract_frames_real_ffmpeg(tmp_path: Path, ffmpeg_available):
    if not ffmpeg_available:
        pytest.skip("ffmpeg required")
    video = tmp_path / "tone.mp4"
    make_video(video, duration=2.0)
    frames = asyncio.run(
        extract_frames("ffmpeg", str(video), start_seconds=0.0, duration_seconds=1.5, timeout=20.0)
    )
    assert len(frames) >= 1
    assert (
        asyncio.run(
            extract_frames("ffmpeg", str(tmp_path / "missing.mp4"), start_seconds=0.0, duration_seconds=1.0)
        )
        == []
    )
    assert (
        asyncio.run(extract_frames("/nonexistent/ffmpeg", str(video), start_seconds=0, duration_seconds=1))
        == []
    )


# --------------------------------------------------------------------------- #
# VAAPI / concurrency slots / transcode stats
# --------------------------------------------------------------------------- #


def test_vaapi_encoder_detection_and_ffmpeg_args(monkeypatch):
    assert any(key == "vaapi" and encoder == "h264_vaapi" for key, encoder, _ in H264_CANDIDATES)
    assert candidate_order(["h264_nvenc", "h264_vaapi"], "auto")[0][0] == "nvenc"
    assert [row[0] for row in candidate_order(["h264_nvenc", "h264_vaapi"], "vaapi")] == ["vaapi"]
    assert candidate_order(["h264_nvenc"], "nope") == []
    settings = Settings(
        data_dir="/tmp/solune-vaapi-test", hwaccel="vaapi", hwaccel_device="/dev/dri/renderD129"
    )
    args = selftest_args(settings, "h264_vaapi")
    assert "-vaapi_device" in args and "/dev/dri/renderD129" in args
    assert "format=nv12,hwupload" in args and "-pix_fmt" not in args
    plain = selftest_args(settings, "h264_nvenc")
    assert "-pix_fmt" in plain and "yuv420p" in plain

    ffmpeg_output = "Encoders:\n V....D h264_nvenc\n V....D h264_qsv\n V....D h264_vaapi\n"
    checked: list[str] = []

    async def fake_run(cmd, limit=20.0):
        _ = limit
        if "-encoders" in cmd:
            return 0, ffmpeg_output
        return 0, ""

    async def fake_selftest(cfg, encoder):
        checked.append(encoder)
        return encoder != "h264_nvenc"

    monkeypatch.setattr("solune.hardware._run_quiet", fake_run)
    monkeypatch.setattr("solune.hardware.selftest_encoder", fake_selftest)
    info = asyncio.run(detect_hardware(Settings(data_dir="/tmp/solune-hw", hwaccel="auto")))
    assert checked == ["h264_nvenc", "h264_qsv"]
    assert info.encoder == "h264_qsv" and info.acceleration == "qsv"

    async def only_vaapi(cfg, encoder):
        checked.append(encoder)
        return encoder == "h264_vaapi"

    monkeypatch.setattr("solune.hardware.selftest_encoder", only_vaapi)
    info_vaapi = asyncio.run(detect_hardware(Settings(data_dir="/tmp/solune-hw2", hwaccel="auto")))
    assert info_vaapi.encoder == "h264_vaapi" and info_vaapi.acceleration == "vaapi"

    profile = {"id": "1080p", "max_height": 720, "maxrate_kbps": 2800, "crf": 23, "preset": "veryfast"}
    vaapi_args = build_ffmpeg_args(
        "ffmpeg",
        "in.mkv",
        Path("/tmp/hls"),
        mode="transcode",
        video_copy=False,
        audio_copy=False,
        profile=profile,
        source_height=1080,
        video_encoder="h264_vaapi",
        hwaccel_device="/dev/dri/renderD128",
    )
    assert vaapi_args[: vaapi_args.index("-i")].count("-vaapi_device") == 1
    assert "/dev/dri/renderD128" in vaapi_args
    assert "h264_vaapi" in vaapi_args
    vf_index = vaapi_args.index("-vf")
    assert vaapi_args[vf_index + 1] == "scale=-2:720,format=nv12,hwupload"
    simple = build_ffmpeg_args(
        "ffmpeg",
        "in.mkv",
        Path("/tmp/hls"),
        mode="transcode",
        video_copy=False,
        audio_copy=False,
        profile={**profile, "max_height": 1080},
        source_height=720,
        video_encoder="h264_vaapi",
    )
    assert simple[simple.index("-vf") + 1] == "format=nv12,hwupload"


def test_transcode_manager_slots_snapshot_and_cpu(tmp_path: Path):
    settings = Settings(
        data_dir=tmp_path / "data",
        transcode_max_concurrent=1,
        transcode_idle_seconds=30,
    )
    settings.ensure_dirs()
    ctx = SimpleNamespace(settings=settings)
    manager = TranscodeManager(ctx)  # type: ignore[arg-type]
    assert manager.snapshot() == {"maxConcurrent": 1, "active": 0, "queued": 0, "sessions": []}
    assert manager._proc_cpu_seconds(None) is None
    assert manager._proc_cpu_seconds(99999999) is None
    assert manager._proc_cpu_seconds(__import__("os").getpid()) is not None

    async def run():
        manager.start()
        await manager._acquire_slot("s1")
        assert manager.snapshot()["active"] == 1
        manager._session_meta["s1"] = {
            "mode": "transcode",
            "encoder": "libx264",
            "profileId": "1080p",
            "startedAt": __import__("time").monotonic(),
            "cpuBase": None,
            "pid": __import__("os").getpid(),
        }
        hls_dir = settings.transcodes_dir / "s1"
        hls_dir.mkdir(parents=True, exist_ok=True)
        (hls_dir / "seg_00001.m4s").write_bytes(b"12345")
        snap = manager.snapshot()
        assert snap["sessions"][0]["segments"] == 1 and snap["sessions"][0]["bytes"] == 5
        second = asyncio.create_task(manager._acquire_slot("s2"))
        await asyncio.sleep(0)
        assert "s2" in manager._queued and manager.snapshot()["queued"] == 1
        manager._release_slot("s1")
        await asyncio.wait_for(second, timeout=1.0)
        assert "s2" in manager._slot_holders
        manager._release_slot("s2")
        manager._release_slot("missing")
        await manager.stop()

    asyncio.run(run())


# --------------------------------------------------------------------------- #
# Share poster templates
# --------------------------------------------------------------------------- #


def test_poster_templates_render_and_api(admin_client, movie_library):
    tc = admin_client
    item = movie_library["item"]
    assert {entry["id"] for entry in POSTER_TEMPLATES} == {"classic", "cinema", "minimal", "aurora"}
    for template in ("classic", "cinema", "minimal", "aurora", "unknown"):
        data = render_share_poster(
            title="一部名字很长很长的电影测试标题",
            year=2024,
            rating=8.6,
            genres=["科幻", "剧情"],
            tagline="当光影与旋律收进一个家",
            image_path=None,
            template=template,
            accent="#5B8CFF" if template == "unknown" else "bad",
        )
        assert data.startswith(b"\xff\xd8") and len(data) > 5000
    # invalid template falls back to classic; invalid accent falls back to template default
    assert render_share_poster(title="无题", template="nope", accent="zzz")[:2] == b"\xff\xd8"
    templates = tc.get("/api/v1/posters/templates")
    assert templates.status_code == 200 and len(templates.json()["items"]) == 4
    for template in ("classic", "minimal", "cinema", "aurora"):
        response = tc.get(
            f"/api/v1/items/{item['id']}/share-poster",
            params={"template": template, "accent": "#5B8CFF"},
        )
        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "image/jpeg"
        assert response.content.startswith(b"\xff\xd8")
    assert tc.get(f"/api/v1/items/{item['id']}/share-poster", params={"template": "bad"}).status_code == 422
    assert tc.get(f"/api/v1/items/{item['id']}/share-poster", params={"accent": "red"}).status_code == 422


# --------------------------------------------------------------------------- #
# ASS raw subtitle endpoint + srt->ass conversion
# --------------------------------------------------------------------------- #


def test_srt_to_ass_conversion_and_raw_ass_endpoint(admin_client, tmp_path: Path):
    srt = "1\n00:00:00,500 --> 00:00:02,000\n<i>你好</i>\n第二行\n\n2\n00:01:02,250 --> 00:01:04,000\nHello\n"
    ass = srt_to_ass(srt, title="demo")
    assert "[Script Info]" in ass and "Title: demo" in ass
    assert "Dialogue: 0,0:00:00.50,0:00:02.00,Default,,0,0,0,,你好\\N第二行" in ass
    assert "Dialogue: 0,0:01:02.25,0:01:04.00,Default,,0,0,0,,Hello" in ass
    existing = "[Events]\nDialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,特效"
    assert subtitle_to_ass(existing, "ass") == existing
    short = subtitle_to_ass("1\n00:02,000 --> 00:04,000\n短格式\n", "srt")
    assert "0:00:02.00,0:00:04.00" in short
    assert srt_to_ass("").endswith("\n")

    # Scan a movie with an external ASS track and verify raw + VTT endpoints.
    tc = admin_client
    root = tmp_path / "ass-lib"
    folder = root / "字幕测试 (2024)"
    folder.mkdir(parents=True)
    make_video(folder / "字幕测试.2024.mp4", duration=1.5)
    ass_content = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,{\\b1}特效字幕{\\b0}\n"
    )
    (folder / "字幕测试.2024.zh-Hans.ass").write_text(ass_content, encoding="utf-8")
    library, result = create_library_via_api(tc, "ASS 字幕库", "movie", root)
    assert result["failed"] == 0
    item = get_item(tc, top_items(tc, library["id"])[0]["id"])
    decision = tc.post(
        "/api/v1/playback/decide",
        json={
            "itemId": item["id"],
            "capabilities": {"containers": ["mp4"], "videoCodecs": ["h264"], "audioCodecs": ["aac"]},
            "preferences": {},
        },
    )
    assert decision.status_code == 200, decision.text
    subs = decision.json()["subtitles"]
    assert len(subs) == 1
    sub = subs[0]
    assert sub["ass"] is True and sub["format"] == "ass" and "assUrl" in sub and "format=ass" in sub["assUrl"]
    token = decision.json()["url"].split("token=")[1] if "token=" in decision.json()["url"] else ""
    # use raw token query from sub URL for auth
    from urllib.parse import parse_qs, urlparse

    token = parse_qs(urlparse(sub["assUrl"]).query)["token"][0]
    raw = tc.get(f"/api/v1/media/subtitles/{sub['id']}", params={"format": "ass", "token": token})
    assert raw.status_code == 200
    assert raw.headers["content-type"].startswith("text/x-ssa")
    assert "{\\b1}特效字幕" in raw.text
    vtt = tc.get(f"/api/v1/media/subtitles/{sub['id']}", params={"token": token})
    assert vtt.status_code == 200 and vtt.text.startswith("WEBVTT")
    assert "特效字幕" in vtt.text
    # missing stream / subtitle file
    assert tc.get("/api/v1/media/subtitles/nope", params={"token": token}).status_code == 404


# --------------------------------------------------------------------------- #
# Sub-path deployment (base_path)
# --------------------------------------------------------------------------- #


def test_base_path_middleware_spa_injection_and_manifest(tmp_path: Path):
    from solune.main import create_app

    web = tmp_path / "web"
    admin = tmp_path / "admin"
    (web / "assets").mkdir(parents=True)
    (web / "assets" / "app.js").write_text("console.log('bp')", encoding="utf-8")
    (web / "index.html").write_text("<html><head><title>W</title></head><body>WEB</body></html>")
    (web / "manifest.webmanifest").write_text(
        json.dumps({"name": "Solune", "start_url": "/", "scope": "/", "icons": [{"src": "/branding/i.png"}]})
    )
    (web / "branding").mkdir()
    (web / "branding" / "logo.svg").write_text("<svg/>")
    admin.mkdir()
    (admin / "index.html").write_text(
        "<html><head><title>A</title></head><body>ADMIN</body></html>", encoding="utf-8"
    )
    assert Settings(base_path="solune/").base_path == "/solune"
    assert Settings(base_path="/").base_path == ""
    settings = Settings(
        data_dir=tmp_path / "data",
        web_dist=web,
        admin_dist=admin,
        base_path="/solune/",
        secret_key="base-path-test-secret-0123456789",
    )
    app = create_app(settings)
    with TestClient(app) as tc:
        # root redirects browsers to the configured prefix
        root = tc.get("/", follow_redirects=False)
        assert root.status_code == 307 and root.headers["location"] == "/solune/"
        admin_redirect = tc.get("/admin", follow_redirects=False)
        assert admin_redirect.status_code == 307 and admin_redirect.headers["location"] == "/solune/admin/"
        # API works with or without the prefix (reverse proxy may strip or keep it)
        assert tc.get("/solune/api/v1/auth/status").json()["siteName"] == "拾光"
        assert tc.get("/api/v1/auth/status").status_code == 200
        assert tc.get("/healthz").status_code == 200
        assert tc.get("/solune/healthz").status_code == 200
        # SPA html has runtime config + base tag for both apps
        web_html = tc.get("/solune/").text
        assert '<base href="/solune/" />' in web_html
        assert '"basePath": "/solune"' in web_html and "WEB" in web_html
        admin_html = tc.get("/solune/admin/").text
        assert '<base href="/solune/admin/" />' in admin_html and "ADMIN" in admin_html
        deep = tc.get("/solune/collections/abc")
        assert deep.status_code == 200 and '"adminPath": "/solune/admin/"' in deep.text
        # manifest URLs and public assets are prefixed
        manifest = tc.get("/solune/manifest.webmanifest").json()
        assert manifest["start_url"] == "/solune/" and manifest["scope"] == "/solune/"
        assert manifest["icons"][0]["src"] == "/solune/branding/i.png"
        assert tc.get("/solune/branding/logo.svg").text == "<svg/>"
        assert tc.get("/solune/assets/app.js").status_code == 200
        assert tc.get("/solune/assets/app.js").text == "console.log('bp')"
        assert tc.get("/solune/api/v1/missing").status_code == 404
        # setup login cookie path is scoped to the prefix
        setup = tc.post(
            "/solune/api/v1/auth/setup",
            json={"username": "admin", "password": "solune-admin-123", "displayName": "管理员"},
        )
        assert setup.status_code == 200, setup.text
        cookie_header = setup.headers.get("set-cookie", "")
        assert "Path=/solune/api/v1/auth" in cookie_header
        me = tc.get(
            "/solune/api/v1/auth/me", headers={"Authorization": f"Bearer {setup.json()['accessToken']}"}
        )
        assert me.status_code == 200


# --------------------------------------------------------------------------- #
# Process plugin OS-level sandbox
# --------------------------------------------------------------------------- #


def test_process_sandbox_spec_launch_and_status(tmp_path: Path, monkeypatch):
    from solune.plugins.process import ProcessPlugin, _clean_env
    from solune.plugins.sandbox import SandboxSpec, clean_env, sandbox_status

    assert _clean_env("p1") == clean_env("p1")
    manifest = {
        "plugin": {"id": "x.y"},
        "permissions": {"net.outbound": ["api.example.com"]},
        "process": {
            "command": ["python", "worker.py"],
            "sandbox": "auto",
            "memory_mb": 256,
            "cpu_seconds": 10,
            "file_size_mb": 8,
            "max_processes": 12,
            "max_files": 64,
        },
    }
    spec = SandboxSpec.from_manifest(
        plugin_id="x.y", manifest=manifest, cwd=tmp_path, command=["python", "worker.py"]
    )
    assert spec.allow_network is True and spec.memory_mb == 256 and spec.cpu_seconds == 10
    assert spec.max_files == 64 and spec.max_processes == 12 and spec.file_size_mb == 8

    no_net = SandboxSpec.from_manifest(
        plugin_id="x.y",
        manifest={"plugin": {"id": "x.y"}, "process": {"command": ["x"]}},
        cwd=tmp_path,
        command=["x"],
    )
    assert no_net.allow_network is False and no_net.memory_mb == 512
    with pytest.raises(ValueError):
        SandboxSpec.from_manifest(
            plugin_id="x.y",
            manifest={"plugin": {"id": "x.y"}, "process": {"sandbox": "seccomp-bad"}},
            cwd=tmp_path,
            command=["x"],
        )

    # auto without bwrap → rlimit backend; explicit none → none; explicit bwrap missing → error
    monkeypatch.setattr("solune.plugins.sandbox.shutil.which", lambda name: None)
    assert no_net.resolve_backend() == ("limits" if __import__("sys").platform != "win32" else "none")
    argv, env, preexec, backend = no_net.launch()
    assert argv == ["x"] and env["SOLUNE_PLUGIN_ID"] == "x.y" and backend in {"limits", "none"}
    if backend == "limits":
        assert callable(preexec)
        assert no_net.preexec("none") is None
    none_spec = SandboxSpec.from_manifest(
        plugin_id="x.y",
        manifest={"plugin": {"id": "x.y"}, "process": {"command": ["x"], "sandbox": "none"}},
        cwd=tmp_path,
        command=["x"],
    )
    assert none_spec.resolve_backend() == "none"
    assert none_spec.launch()[2] is None
    bwrap_spec = SandboxSpec.from_manifest(
        plugin_id="x.y",
        manifest={"plugin": {"id": "x.y"}, "process": {"command": ["x"], "sandbox": "bwrap"}},
        cwd=tmp_path,
        command=["x"],
    )
    with pytest.raises(RuntimeError):
        bwrap_spec.resolve_backend()

    # with bwrap present: build sandbox command with read-only binds and conditional network sharing
    monkeypatch.setattr("solune.plugins.sandbox.shutil.which", lambda name: "/usr/bin/bwrap")
    assert no_net.resolve_backend() == "bwrap"
    args = no_net.bubblewrap_args()
    assert args[0] == "/usr/bin/bwrap" and "--unshare-all" in args and "--unshare-net" in args
    assert "--share-net" not in args
    assert "--clearenv" in args and "--ro-bind" in args and "--tmpfs" in args
    assert str(tmp_path) in args and "--chdir" in args
    assert args[-2] == "--" and args[-1] == "x"
    # virtualenv + uv-managed CPython runtime prefixes are both bound read-only
    fake_base = tmp_path / "python-runtime"
    fake_base.mkdir()
    monkeypatch.setattr("solune.plugins.sandbox.sys.base_prefix", str(fake_base))
    assert str(fake_base) in no_net.bubblewrap_args()
    net_args = spec.bubblewrap_args()
    assert "--share-net" in net_args and "--unshare-net" not in net_args
    argv, env, preexec, backend = spec.launch()
    assert backend == "bwrap" and argv[0] == "/usr/bin/bwrap" and callable(preexec)
    assert spec.preexec("none") is None
    spec.env["SECRET_TOKEN"] = "visible-to-child"
    assert "--setenv" in spec.bubblewrap_args()

    status = sandbox_status()
    assert status["bubblewrap"] is True and "defaultBackend" in status
    monkeypatch.setattr("solune.plugins.sandbox.shutil.which", lambda name: None)
    status2 = sandbox_status()
    assert status2["bubblewrap"] is False

    # manifest command validation
    plugin = ProcessPlugin(tmp_path / "solune-plugin.toml", manifest={"plugin": {"id": "x"}})
    plugin.manifest = {"plugin": {"id": "x"}, "process": {"command": "not-a-list"}}
    with pytest.raises(ValueError):
        plugin._command()


def test_process_rpc_bwrap_failure_auto_falls_back_to_limits(tmp_path: Path, monkeypatch):
    import sys

    from solune.plugins.process import ProcessRpc
    from solune.plugins.sandbox import SandboxSpec

    worker = tmp_path / "worker.py"
    worker.write_text(
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    msg = json.loads(line)\n"
        "    out = {'id': msg.get('id'), 'result': 'pong' if msg.get('method') == 'ping' else None}\n"
        "    sys.stdout.write(json.dumps(out) + '\\n'); sys.stdout.flush()\n",
        encoding="utf-8",
    )
    manifest = {"plugin": {"id": "fallback.test"}, "process": {"command": [sys.executable, "worker.py"]}}
    sandbox = SandboxSpec.from_manifest(
        plugin_id="fallback.test", manifest=manifest, cwd=tmp_path, command=[sys.executable, "worker.py"]
    )
    monkeypatch.setattr("solune.plugins.sandbox.shutil.which", lambda name: "/usr/bin/bwrap")
    monkeypatch.setattr(SandboxSpec, "bubblewrap_args", lambda self: ["/bin/false"])
    rpc = ProcessRpc("fallback.test", tmp_path, [sys.executable, "worker.py"], sandbox=sandbox)

    async def run():
        await rpc.start()
        try:
            assert rpc.sandbox_backend == "limits" and sandbox.mode == "limits"
            assert await rpc.call("ping", {}) == "pong"
        finally:
            await rpc.close()

    asyncio.run(run())
