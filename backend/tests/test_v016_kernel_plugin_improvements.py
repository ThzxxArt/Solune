"""v0.1.6 kernel and built-in plugin regression tests."""

from __future__ import annotations

import asyncio
import codecs
import json
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import create_user_and_login, get_item, wait_job

from solune_plugin_sdk import MetadataQuery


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
    def is_allowed(url: str) -> bool:
        return True

    async def get(self, url, **kwargs):
        self.calls.append({"method": "GET", "url": url, **kwargs})
        result = self.handler("GET", url, kwargs)
        if isinstance(result, Exception):
            raise result
        return result

    async def post(self, url, **kwargs):
        self.calls.append({"method": "POST", "url": url, **kwargs})
        result = self.handler("POST", url, kwargs)
        if isinstance(result, Exception):
            raise result
        return result

    async def aclose(self):
        return None


class CaptureCtx:
    def __init__(self, config: dict | None = None, handler=None) -> None:
        self.config = config or {}
        self.http = FakeHttp(handler or (lambda method, url, kw: FakeResponse({})))
        self.kv = SimpleNamespace(
            store={},
            get=self._get,
            set=self._set,
        )
        self.registered: list[dict[str, Any]] = []
        self.warnings: list[str] = []
        self.logger = SimpleNamespace(
            warning=self._warn, info=lambda *a, **k: None, exception=lambda *a, **k: None
        )

    async def _get(self, key, default=None):
        return self.kv.store.get(key, default)

    async def _set(self, key, value, ttl_seconds=None):
        self.kv.store[key] = value

    def _warn(self, message: str, **kwargs: Any) -> None:
        self.warnings.append(message)

    def register(self, point: str, name: str, impl: Any = None, **kwargs: Any) -> None:
        self.registered.append({"point": point, "name": name, "impl": impl, **kwargs})


# --------------------------------------------------------------------------- #
# Kernel access control
# --------------------------------------------------------------------------- #


def test_parental_rating_is_inherited_from_series_and_parent(admin_client, series_library):
    tc = admin_client
    series = series_library["series"]
    season = series_library["season"]
    episode = get_item(tc, series_library["episodes"][0]["id"])
    file_id = episode["files"][0]["id"]
    assert tc.patch(f"/api/v1/admin/items/{series['id']}", json={"ageRating": 18}).status_code == 200

    guest = create_user_and_login(tc)
    headers = guest["headers"]
    assert (
        tc.patch("/api/v1/auth/me", headers=headers, json={"preferences": {"parentalMaxAge": 12}}).status_code
        == 200
    )
    for item_id in (series["id"], season["id"], episode["id"]):
        assert tc.get(f"/api/v1/items/{item_id}", headers=headers).status_code == 404
    assert (
        tc.post("/api/v1/playback/decide", headers=headers, json={"itemId": episode["id"]}).status_code == 404
    )
    assert tc.post("/api/v1/playback/decide", headers=headers, json={"fileId": file_id}).status_code == 404
    stream = tc.get(
        f"/api/v1/media/files/{file_id}/stream",
        params={"token": guest["token"]},
        headers={"Authorization": ""},
    )
    assert stream.status_code == 404
    assert tc.get(f"/api/v1/items/{episode['id']}/skip-marks", headers=headers).status_code == 404

    # A public share link must apply the inherited rating as well.
    collection = tc.post("/api/v1/me/collections", json={"name": "分级测试"}).json()["collection"]
    assert (
        tc.post(
            f"/api/v1/me/collections/{collection['id']}/items", json={"itemId": episode["id"]}
        ).status_code
        == 200
    )
    shared = tc.post(f"/api/v1/me/collections/{collection['id']}/share").json()
    public = tc.get(f"/api/v1/shared/collections/{shared['shareToken']}")
    assert public.status_code == 200 and public.json()["collection"]["items"] == []

    # Raising the guest limit to 18 restores access; admins remain unrestricted.
    tc.patch("/api/v1/auth/me", headers=headers, json={"preferences": {"parentalMaxAge": 18}})
    assert tc.get(f"/api/v1/items/{episode['id']}", headers=headers).status_code == 200
    assert (
        tc.post("/api/v1/playback/decide", headers=headers, json={"itemId": episode["id"]}).status_code == 200
    )
    assert tc.get(f"/api/v1/items/{episode['id']}").status_code == 200
    assert get_item(tc, series["id"])["id"] == series["id"]


def test_disabled_local_storage_is_rejected_for_new_library_paths(admin_client):
    tc = admin_client
    root = tc.tmp_path / "disabled-local"  # type: ignore[attr-defined]
    root.mkdir()
    created = tc.post(
        "/api/v1/admin/storages",
        json={"pluginId": "local", "name": "停用本地存储", "config": {}, "enabled": False},
    )
    assert created.status_code == 200, created.text
    storage_id = created.json()["storage"]["id"]
    rejected = tc.post(
        "/api/v1/admin/libraries",
        json={
            "name": "停用存储库",
            "kind": "movie",
            "paths": [{"rootPath": str(root), "storageId": storage_id}],
        },
    )
    assert rejected.status_code == 422 and "停用" in rejected.json()["error"]["message"]
    assert tc.patch(f"/api/v1/admin/storages/{storage_id}", json={"enabled": True}).status_code == 200
    accepted = tc.post(
        "/api/v1/admin/libraries",
        json={
            "name": "重新启用存储库",
            "kind": "movie",
            "paths": [{"rootPath": str(root), "storageId": storage_id}],
        },
    )
    assert accepted.status_code == 200, accepted.text


# --------------------------------------------------------------------------- #
# Background jobs
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_job_cancel_wins_over_retry_and_concurrent_dedupe(bare_ctx):
    ctx = bare_ctx
    queue = ctx.jobs
    started = asyncio.Event()
    release = asyncio.Event()
    active = 0
    peak = 0

    async def stubborn(payload, progress):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            started.set()
            await release.wait()
            raise RuntimeError("failed after cancel")
        finally:
            active -= 1

    queue.tasks.register("t.v016.cancel", stubborn, max_concurrent=1)
    await queue.start()
    try:
        job = await queue.submit("t.v016.cancel", {"case": 1}, max_attempts=3)
        second = await queue.submit("t.v016.cancel", {"case": 2}, max_attempts=1)
        await asyncio.wait_for(started.wait(), timeout=3)
        assert await queue.cancel(job.id) is True
        release.set()
        deadline = asyncio.get_running_loop().time() + 3
        current = None
        while asyncio.get_running_loop().time() < deadline:
            current = await queue.get(job.id)
            if current is not None and current.status in {"cancelled", "failed", "succeeded"}:
                break
            await asyncio.sleep(0.02)
        assert current is not None and current.status == "cancelled"
        assert current.attempts == 1 and job.id not in queue._cancelled
        deadline = asyncio.get_running_loop().time() + 3
        while asyncio.get_running_loop().time() < deadline:
            second_done = await queue.get(second.id)
            if second_done is not None and second_done.status in {"succeeded", "failed", "cancelled"}:
                break
            await asyncio.sleep(0.02)
        assert peak == 1  # max_concurrent=1 is enforced across both default-queue workers

        gate = asyncio.Event()

        async def gated(payload, progress):
            await gate.wait()
            return {"ok": True}

        queue.tasks.register("t.v016.dedupe", gated, max_concurrent=2)
        results = await asyncio.gather(
            *[queue.submit("t.v016.dedupe", {"same": True}, dedupe=True) for _ in range(8)]
        )
        assert len({row.id for row in results}) == 1
        gate.set()
    finally:
        await queue.stop()


# --------------------------------------------------------------------------- #
# Subtitle decoding, SQL guard, process RPC, HTTP guard
# --------------------------------------------------------------------------- #


def test_subtitle_decoding_prefers_bom_utf16_and_supports_utf32():
    from solune.subtitles import decode_subtitle_bytes

    text = "WEBVTT\n\n00:00:00,000 --> 00:00:01,000\n你好"
    assert decode_subtitle_bytes(text.encode("utf-8")) == text
    assert decode_subtitle_bytes(codecs.BOM_UTF8 + text.encode("utf-8")) == text
    assert decode_subtitle_bytes(codecs.BOM_UTF16_LE + text.encode("utf-16-le")) == text
    assert decode_subtitle_bytes(codecs.BOM_UTF16_BE + text.encode("utf-16-be")) == text
    assert decode_subtitle_bytes(codecs.BOM_UTF32_LE + text.encode("utf-32-le")) == text
    assert decode_subtitle_bytes(text.encode("gb18030")) == text


@pytest.mark.asyncio
async def test_plugin_db_ignores_literals_and_splits_scripts_safely(bare_ctx):
    from solune.plugins.runtime import PluginDB

    db = PluginDB("v016.demo", bare_ctx.sessionmaker)
    assert db._prepare("SELECT 'from users -- /* x */' AS note FROM {p}notes")
    assert db._prepare("SELECT ';' AS semi FROM {p}notes")
    with pytest.raises(PermissionError):
        db._prepare("SELECT * FROM users WHERE title = 'from users'")
    with pytest.raises(PermissionError):
        db._prepare("SELECT * FROM {p}notes; DELETE FROM {p}notes; SELECT 1")

    await db.executescript("CREATE TABLE {p}notes (id INTEGER PRIMARY KEY, title TEXT); -- create")
    await db.executescript(
        "INSERT INTO {p}notes (title) VALUES ('a;b'); "
        "INSERT INTO {p}notes (title) VALUES ('/* not a comment */');"
    )
    rows = await db.fetch_all("SELECT title FROM {p}notes ORDER BY id")
    assert rows == [{"title": "a;b"}, {"title": "/* not a comment */"}]
    # A semicolon in a string literal does not split the statement.
    await db.execute("UPDATE {p}notes SET title = 'x;y' WHERE id = 1")
    assert (await db.fetch_one("SELECT title FROM {p}notes WHERE id = 1")) == {"title": "x;y"}


def test_process_rpc_dict_parsers_tolerate_malformed_fields():
    from solune.plugins.process import candidate_from_dict, result_from_dict

    candidate = candidate_from_dict(
        {
            "externalId": "e1",
            "year": "not-a-year",
            "score": "not-a-score",
            "payload": "bad",
        }
    )
    assert candidate.external_id == "e1" and candidate.year is None and candidate.score == 0.0
    assert candidate.payload == {}

    result = result_from_dict(
        {
            "year": "bad",
            "runtime_ms": "bad",
            "age_rating": "bad",
            "ratings": {"good": "8.5", "bad": "nope", "none": None},
            "episodes": [
                {"seasonNumber": "bad", "episodeNumber": "bad"},
                {"seasonNumber": 1, "episodeNumber": 2, "title": "ok"},
            ],
            "extra": "bad",
        }
    )
    assert result.year is None and result.runtime_ms is None and result.age_rating is None
    assert result.ratings == {"good": 8.5}
    assert len(result.episodes) == 1 and result.episodes[0].episode_number == 2
    assert result.extra == {}


def test_guarded_http_strips_credentials_from_list_headers_on_cross_host_redirect():
    import httpx

    from solune.plugins.runtime import GuardedHttp

    seen: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append({key.lower(): value for key, value in request.headers.items()})
        if request.url.host == "allowed.example":
            return httpx.Response(302, headers={"location": "https://cdn.example/final"})
        return httpx.Response(200, json={"ok": True})

    async def run() -> None:
        http = GuardedHttp("v016.http", ["allowed.example", "cdn.example"])
        await http.aclose()
        http._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        response = await http.get(
            "https://allowed.example/start",
            headers=[
                ("Authorization", "Bearer secret"),
                ("X-Custom", "keep"),
            ],
        )
        assert response.status_code == 200
        assert seen[0].get("authorization") == "Bearer secret"
        assert "authorization" not in seen[1]
        assert seen[1].get("x-custom") == "keep"
        await http.aclose()

    asyncio.run(run())


# --------------------------------------------------------------------------- #
# Built-in plugins
# --------------------------------------------------------------------------- #


def test_nfo_reader_handles_utf16_bom(tmp_path):
    from solune_metadata_nfo import _read_text

    text = "<movie><title>你好 NFO</title></movie>"
    le = tmp_path / "le.nfo"
    be = tmp_path / "be.nfo"
    le.write_bytes(codecs.BOM_UTF16_LE + text.encode("utf-16-le"))
    be.write_bytes(codecs.BOM_UTF16_BE + text.encode("utf-16-be"))
    assert _read_text(le) == text and _read_text(be) == text


def test_tmdb_search_retries_without_year_when_empty():
    from solune_metadata_tmdb import TmdbProvider

    calls: list[dict[str, Any]] = []

    def handler(method, url, kwargs):
        calls.append(kwargs.get("params", {}))
        if str(kwargs.get("params", {}).get("year")) == "2024":
            return FakeResponse({"results": []})
        return FakeResponse(
            {"results": [{"id": 7, "title": "片名", "release_date": "2023-05-01", "popularity": 20}]}
        )

    provider = TmdbProvider(CaptureCtx({"api_key": "k"}, handler))
    found = asyncio.run(provider.search(MetadataQuery(title="片名", kind="movie", year=2024)))
    assert len(calls) == 2 and "year" not in calls[1]
    assert found and found[0].external_id == "7" and found[0].year == 2023


def test_ai_plugin_custom_endpoint_without_key_and_year_range_order():
    from solune_ai_openai import AiProvider, normalize_interpretation

    normalized = normalize_interpretation({"keywords": "科幻", "yearFrom": 2022, "yearTo": 2018})
    assert normalized["yearFrom"] == 2018 and normalized["yearTo"] == 2022

    def handler(method, url, kwargs):
        assert "Authorization" not in (kwargs.get("headers") or {})
        return FakeResponse(
            {"choices": [{"message": {"content": '{"keywords": ["三体"], "kinds": ["series"]}'}}]}
        )

    ctx = CaptureCtx({"api_key": "", "base_url": "http://localhost:11434/v1"}, handler)
    result = asyncio.run(AiProvider(ctx).interpret("三体"))
    assert result is not None and result["keywords"] == ["三体"]
    # Official endpoint still requires an API key.
    assert asyncio.run(AiProvider(CaptureCtx({"api_key": ""}, handler)).interpret("三体")) is None


def test_cloud_and_assrt_parser_edge_cases(tmp_path):
    from solune_storage_cloud import Cloud115Adapter, QuarkAdapter
    from solune_subtitles_assrt import AssrtProvider

    class CappedClient:
        def __init__(self) -> None:
            self.offsets: list[int] = []

        def get(self, url, **kwargs):
            offset = int(kwargs.get("params", {}).get("offset", 0))
            self.offsets.append(offset)
            if offset == 0:
                rows = [{"fid": str(i), "n": f"f{i}.mp4"} for i in range(100)]
            elif offset == 100:
                rows = [{"fid": "100", "n": "last.mp4"}]
            else:
                rows = []
            return FakeResponse({"state": True, "data": {"list": rows}})

    client = CappedClient()
    adapter = Cloud115Adapter({"cookie": "c=1", "base_url": "https://115.test"}, client=client)
    assert len(adapter._list_folder("0")) == 101
    assert client.offsets == [0, 100, 101]
    assert Cloud115Adapter._is_folder({"is_dir": "0", "fid": "1"}) is False
    assert Cloud115Adapter._is_folder({"is_dir": "1"}) is True
    assert QuarkAdapter._is_folder({"dir": "0", "file_type": 1}) is False
    assert QuarkAdapter._is_folder({"dir": "true"}) is True

    def assrt_handler(method, url, kwargs):
        if url.endswith("/sub/detail"):
            return FakeResponse(
                {"sub": {"filelist": [{"url": "https://assrt.test/direct.srt", "f": "direct.srt"}]}}
            )
        if url == "https://assrt.test/direct.srt":
            return FakeResponse(None, content=b"1\n00:00:00,000 --> 00:00:01,000\nok\n")
        return FakeResponse(None, status_code=404)

    provider = AssrtProvider(CaptureCtx({"enabled": True, "token": "t"}, assrt_handler))
    downloaded = asyncio.run(provider.download("9", {"id": 9}))
    assert downloaded["filename"] == "direct.srt" and downloaded["content"].startswith(b"1\n")


def test_dandanplay_skips_duplicate_search_when_original_title_only():
    from solune_danmaku_dandanplay import DandanplayProvider

    calls: list[str] = []

    def handler(method, url, kwargs):
        calls.append(url)
        if "search/episodes" in url:
            return FakeResponse({"animes": []})
        return FakeResponse({"comments": []})

    provider = DandanplayProvider(CaptureCtx({"enabled": True, "app_id": "a", "app_secret": "b"}, handler))
    assert asyncio.run(provider.fetch_comments({"title": "", "originalTitle": "OnlyOriginal"})) == []
    assert len(calls) == 1


def test_collection_privacy_switch_revokes_share_token(admin_client):
    tc = admin_client
    created = tc.post("/api/v1/me/collections", json={"name": "隐私片单"}).json()["collection"]
    shared = tc.post(f"/api/v1/me/collections/{created['id']}/share").json()
    token = shared["shareToken"]
    assert tc.get(f"/api/v1/shared/collections/{token}").status_code == 200
    updated = tc.patch(f"/api/v1/me/collections/{created['id']}", json={"isPublic": False})
    assert updated.status_code == 200
    assert updated.json()["collection"]["shareToken"] is None
    assert updated.json()["collection"]["isPublic"] is False
    assert tc.get(f"/api/v1/shared/collections/{token}").status_code == 404
    # Re-enabling public without minting a new share must not revive the old link.
    assert tc.patch(f"/api/v1/me/collections/{created['id']}", json={"isPublic": True}).status_code == 200
    assert tc.get(f"/api/v1/shared/collections/{token}").status_code == 404


def test_admin_rejects_overlapping_and_empty_library_paths(admin_client):
    tc = admin_client
    root = tc.tmp_path / "overlap-root"  # type: ignore[attr-defined]
    sub = root / "nested"
    sub.mkdir(parents=True)
    rejected = tc.post(
        "/api/v1/admin/libraries",
        json={
            "name": "重叠路径库",
            "kind": "movie",
            "paths": [{"rootPath": str(root)}, {"rootPath": str(sub)}],
        },
    )
    assert rejected.status_code == 422 and rejected.json()["error"]["code"] == "duplicate_path"
    created = tc.post(
        "/api/v1/admin/libraries",
        json={"name": "正常库", "kind": "movie", "paths": [{"rootPath": str(root)}]},
    )
    assert created.status_code == 200, created.text
    library_id = created.json()["library"]["id"]
    empty = tc.patch(f"/api/v1/admin/libraries/{library_id}", json={"paths": []})
    assert empty.status_code == 422
    overlap = tc.patch(
        f"/api/v1/admin/libraries/{library_id}",
        json={"paths": [{"rootPath": str(root)}, {"rootPath": str(sub)}]},
    )
    assert overlap.status_code == 422 and overlap.json()["error"]["code"] == "duplicate_path"


def test_scanner_syncs_external_subtitles_on_rescan(admin_client, movie_library):
    tc = admin_client
    library = movie_library["library"]
    item = movie_library["item"]
    video = movie_library["folder"] / "测试电影.2024.1080p.mp4"
    subtitle = video.with_name(video.stem + ".zh-Hans.srt")
    subtitle.write_text("1\n00:00:00,000 --> 00:00:01,000\n外挂新增\n", encoding="utf-8")

    def rescan() -> None:
        scan = tc.post(f"/api/v1/admin/libraries/{library['id']}/scan", json={}).json()
        job = wait_job(tc, scan["jobId"])
        assert job["status"] == "succeeded", job

    rescan()
    decision = tc.post("/api/v1/playback/decide", json={"itemId": item["id"]}).json()
    subtitles = [entry for entry in decision["subtitles"] if entry["language"] == "zh-Hans"]
    assert len(subtitles) == 1 and "外挂新增" in tc.get(subtitles[0]["url"]).text

    subtitle.unlink()
    rescan()
    decision = tc.post("/api/v1/playback/decide", json={"itemId": item["id"]}).json()
    assert decision["subtitles"] == []


def test_online_subtitle_download_reuses_existing_track(admin_client, movie_library):
    from solune.models import MediaFile
    from solune.plugins.registry import Registration

    tc = admin_client
    ctx = tc.app.state.ctx
    item = movie_library["item"]

    class Provider:
        async def search(self, context):
            return []

        async def download(self, result_id, payload):
            return {
                "content": b"1\n00:00:00,000 --> 00:00:01,000\nreuse\n",
                "filename": "reuse.srt",
                "language": "zh-Hans",
                "title": "复用字幕",
            }

    ctx.registry.add(
        Registration(point="subtitle.provider", name="fake-reuse", impl=Provider(), plugin_id="test.reuse")
    )
    first = tc.post(
        f"/api/v1/items/{item['id']}/subtitles/download",
        json={"provider": "fake-reuse", "resultId": "same-result"},
    )
    second = tc.post(
        f"/api/v1/items/{item['id']}/subtitles/download",
        json={"provider": "fake-reuse", "resultId": "same-result"},
    )
    assert first.status_code == 200 and second.status_code == 200, (first.text, second.text)
    assert first.json()["subtitle"]["streamId"] == second.json()["subtitle"]["streamId"]

    async def count_streams() -> int:
        from sqlalchemy import func, select

        from solune.models import MediaStream

        async with ctx.sessionmaker() as session:
            file = (
                (await session.execute(select(MediaFile).where(MediaFile.item_id == item["id"]).limit(1)))
                .scalars()
                .first()
            )
            assert file is not None
            return int(
                (
                    await session.execute(
                        select(func.count())
                        .select_from(MediaStream)
                        .where(MediaStream.file_id == file.id, MediaStream.is_external.is_(True))
                    )
                ).scalar_one()
            )

    assert tc.portal.call(count_streams) == 1  # type: ignore[attr-defined]


def test_semver_constraints_and_migrations_url_percent_escaping(monkeypatch):
    from solune import migrations_runner
    from solune_plugin_sdk import version_satisfies

    assert version_satisfies("1.9.0", "~1") is True
    assert version_satisfies("2.0.0", "~1") is False
    assert version_satisfies("0.9.0", "^0") is True
    assert version_satisfies("1.0.0", "^0") is False
    assert version_satisfies("0.2.9", "^0.2") is True
    assert version_satisfies("0.3.0", "^0.2") is False
    assert version_satisfies("0.0.4", "^0.0.3") is False

    captured: dict[str, str] = {}

    def fake_upgrade(cfg, revision):
        captured["url"] = cfg.get_main_option("sqlalchemy.url")
        captured["revision"] = revision

    monkeypatch.setattr(migrations_runner.command, "upgrade", fake_upgrade)
    url = "postgresql+psycopg://user:p%40ss%23word@localhost/solune"
    migrations_runner._upgrade(url)
    assert captured == {"url": url, "revision": "head"}


def test_nfo_nested_ratings_collection_and_case_insensitive_artwork(tmp_path):
    from solune_metadata_nfo import POSTER_NAMES, _find_image, parse_nfo

    parsed = parse_nfo(
        """<movie><title>合集电影</title>
        <ratings><rating name="imdb" max="10"><value>8.3</value></rating></ratings>
        <set><name>测试合集</name></set></movie>"""
    )
    assert parsed["rating"] == 8.3 and parsed["collection"] == "测试合集"

    folder = tmp_path / "art"
    folder.mkdir()
    (folder / "Poster.JPG").write_bytes(b"CASE-INSENSITIVE-POSTER")
    assert _find_image(folder, POSTER_NAMES) == b"CASE-INSENSITIVE-POSTER"


def test_douban_bad_subject_page_is_not_cached():
    from solune_metadata_douban import DoubanProvider

    calls = {"n": 0}

    def handler(method, url, kwargs):
        calls["n"] += 1
        return FakeResponse(None, content=b"<html>challenge page</html>")

    ctx = CaptureCtx({"enabled": True, "base_url": "https://douban.test"}, handler)
    ctx.http.handler = lambda method, url, kw: handler(method, url, kw)
    provider = DoubanProvider(ctx)
    candidate = None
    from solune_plugin_sdk import MetadataCandidate

    candidate = MetadataCandidate(external_id="222", payload={"id": "222"})
    assert asyncio.run(provider.fetch(candidate)) is None
    assert asyncio.run(provider.fetch(candidate)) is None
    assert calls["n"] == 2
    assert ctx.kv.store == {}


def test_recommend_scorer_normalizes_inputs_and_ignores_non_finite_ratings():
    from solune_recommend_similar import WeightedSimilarity

    scorer = WeightedSimilarity()
    base = {"id": None, "genres": "Action", "tags": ["Sci-Fi"], "year": "bad", "collection": " Trilogy "}
    candidate = {
        "id": None,
        "genres": [" action "],
        "tags": ("sci-fi", {"bad": "shape"}),
        "rating": "nan",
        "collection": "trilogy",
    }
    score = scorer.score(base, candidate)
    assert score > 0
    assert scorer.score({"id": "x"}, {"id": "x"}) == -100.0
    assert scorer.score({"id": "a", "rating": 0}, {"id": "b", "rating": float("inf")}) == 0.0


def test_assrt_multi_file_pack_returns_selectable_results():
    from solune_subtitles_assrt import AssrtProvider, normalize_search

    payload = {
        "sub": {
            "subs": [
                {
                    "id": 9,
                    "native_name": "字幕包",
                    "lang": {"lang": "zh-cn"},
                    "filelist": [{"f": "e01.ass"}, {"f": "e02.srt"}],
                }
            ]
        }
    }
    results = normalize_search(payload, {})
    assert [item["id"] for item in results] == ["9:0", "9:1"]
    assert [item["format"] for item in results] == ["ass", "srt"]

    requested: list[str] = []

    def handler(method, url, kwargs):
        if url.endswith("/sub/detail"):
            return FakeResponse(
                {
                    "sub": {
                        "subs": [
                            {
                                "id": 9,
                                "filelist": [
                                    {"url": "https://assrt.test/e01.ass", "f": "e01.ass"},
                                    {"url": "https://assrt.test/e02.srt", "f": "e02.srt"},
                                ],
                            }
                        ]
                    }
                }
            )
        requested.append(url)
        return FakeResponse(None, content=b"1\n00:00:00,000 --> 00:00:01,000\nok\n")

    provider = AssrtProvider(CaptureCtx({"enabled": True, "token": "t"}, handler))
    downloaded = asyncio.run(provider.download("9:1", {"id": 9, "file_name": "e02.srt"}))
    assert downloaded["filename"] == "e02.srt"
    assert requested and requested[-1].endswith("/e02.srt")


def test_remote_cache_walk_fails_loudly_on_media_download_error(tmp_path):
    from solune_plugin_sdk.storage import RemoteCacheBackend, RemoteFile

    class BrokenRemote(RemoteCacheBackend):
        def remote_exists(self, root_path):
            return True

        def list_remote(self, root_path):
            return [RemoteFile(rel_path="movie.mp4", remote_id="m1", size=10, mtime=1.0)]

        def download_remote(self, remote_id, root_path, rel_path, local_path):
            raise TimeoutError("network down")

    backend = BrokenRemote({}, cache_root=tmp_path / "cache", storage_id="remote-fail")
    assert list(backend.walk("/root", {"mp4"})) == []
    assert backend.last_walk_failures == {"movie.mp4"}


def test_scan_nested_category_directory_and_bare_episode_name(admin_client, ffmpeg_available):
    tc = admin_client
    if not ffmpeg_available:
        pytest.skip("ffmpeg is required")
    from conftest import make_video

    root = tc.tmp_path / "nested-series"  # type: ignore[attr-defined]
    season = root / "分类" / "测试嵌套剧" / "Season 1"
    season.mkdir(parents=True)
    make_video(season / "S01E01.mkv", duration=1.0)
    make_video(season / "02.mkv", duration=1.0)
    created = tc.post(
        "/api/v1/admin/libraries",
        json={"name": "嵌套剧集库", "kind": "series", "paths": [{"rootPath": str(root)}]},
    )
    assert created.status_code == 200, created.text
    library = created.json()["library"]
    scan = tc.post(f"/api/v1/admin/libraries/{library['id']}/scan", json={}).json()
    job = wait_job(tc, scan["jobId"])
    assert job["status"] == "succeeded" and job["result"]["failed"] == 0
    top = tc.get(f"/api/v1/libraries/{library['id']}/items").json()["items"]
    assert [item["title"] for item in top] == ["测试嵌套剧"]
    series = get_item(tc, top[0]["id"])
    season_item = get_item(tc, series["children"][0]["id"])
    assert [entry["episodeNumber"] for entry in season_item["children"]] == [1, 2]
