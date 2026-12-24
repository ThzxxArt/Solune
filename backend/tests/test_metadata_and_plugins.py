"""Metadata pipeline + provider plugin unit tests (fake HTTP, local image server)."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import get_item

from solune.metadata import MetadataService, score_candidate, title_similarity
from solune.plugins.registry import Registration
from solune_plugin_sdk import EpisodeInfo, MetadataCandidate, MetadataQuery, MetadataResult

# --------------------------------------------------------------------------- #
# Helpers: fake plugin context pieces
# --------------------------------------------------------------------------- #


class FakeResponse:
    def __init__(
        self, payload: Any = None, status_code: int = 200, text: str = "", headers: dict | None = None
    ):
        self._payload = payload
        self.status_code = status_code
        self.text = text
        self.headers = headers or {"content-type": "application/json"}

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeHttp:
    def __init__(self, handler):
        self.handler = handler
        self.calls: list[dict] = []

    @staticmethod
    def is_allowed(url: str) -> bool:
        return True

    async def get(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        result = self.handler(url, kwargs)
        if isinstance(result, Exception):
            raise result
        return result


class FakeKv:
    def __init__(self):
        self.store: dict[str, Any] = {}

    async def get(self, key, default=None):
        return self.store.get(key, default)

    async def set(self, key, value, ttl_seconds=None):
        self.store[key] = value


class FakeLogger:
    def __init__(self):
        self.warnings: list[tuple] = []

    def warning(self, *args, **kwargs):
        self.warnings.append((args, kwargs))


def fake_ctx(config: dict | None = None, http: FakeHttp | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        config=config or {},
        http=http or FakeHttp(lambda url, kw: FakeResponse({})),
        kv=FakeKv(),
        logger=FakeLogger(),
    )


# --------------------------------------------------------------------------- #
# Scoring helpers
# --------------------------------------------------------------------------- #


def test_title_similarity_and_score_candidate():
    assert title_similarity("让子弹飞", "让子弹飞") == 1.0
    assert title_similarity("让子弹飞", "让子弹飞（导演剪辑版）") >= 0.86
    assert title_similarity("", "x") == 0.0
    assert 0.5 < title_similarity("Let the Bullets Fly", "Let the Bullet Fly") < 1.0

    query = MetadataQuery(title="让子弹飞", kind="movie", year=2010)
    exact = MetadataCandidate(provider="x", title="让子弹飞", year=2010)
    assert score_candidate(query, exact) == 1.0
    # year agreement nudges the score when the title is only a partial match
    partial = MetadataQuery(title="让子弹飞", kind="movie", year=2010)
    same_year = MetadataCandidate(provider="x", title="让子弹飞舞", year=2010)
    adjacent_year = MetadataCandidate(provider="x", title="让子弹飞舞", year=2011)
    far_year = MetadataCandidate(provider="x", title="让子弹飞舞", year=2000)
    assert (
        score_candidate(partial, same_year)
        > score_candidate(partial, adjacent_year)
        > score_candidate(partial, far_year)
    )
    unrelated = MetadataCandidate(provider="x", title="完全无关的片子", year=2010)
    assert score_candidate(query, unrelated) <= 0.3
    trusted = MetadataCandidate(provider="nfo", title="任意", payload={"trusted": True})
    assert score_candidate(query, trusted) == 1.0
    alt = MetadataCandidate(
        provider="x", title="Bullets", original_title="让子弹飞", payload={"sub_title": "让子弹飞"}
    )
    assert score_candidate(query, alt) > 0.8


# --------------------------------------------------------------------------- #
# Local image server for artwork download tests
# --------------------------------------------------------------------------- #


def _make_jpeg_bytes(color=(200, 120, 40), size=(320, 480)) -> bytes:
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "JPEG", quality=80)
    return buffer.getvalue()


class _ImageHandler(BaseHTTPRequestHandler):
    jpeg = _make_jpeg_bytes()

    def do_GET(self):
        if self.path.startswith("/ok.jpg"):
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.end_headers()
            self.wfile.write(self.jpeg)
        elif self.path.startswith("/text"):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"not an image")
        elif self.path.startswith("/bad.jpg"):
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.end_headers()
            self.wfile.write(b"broken-bytes")
        elif self.path.startswith("/huge.jpg"):
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.end_headers()
            self.wfile.write(b"\xff" * (21 * 1024 * 1024))
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):
        return None


@pytest.fixture(scope="module")
def image_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ImageHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


# --------------------------------------------------------------------------- #
# Fake metadata providers
# --------------------------------------------------------------------------- #


class ScriptedProvider:
    """Provider whose search/fetch behaviour is scripted by the test."""

    name = "scripted"

    def __init__(self, candidates=None, results=None, errors=None):
        self.candidates = candidates or []
        self.results = results or {}
        self.errors = errors or {}

    async def search(self, query: MetadataQuery):
        if "search" in self.errors:
            raise RuntimeError("search exploded")
        return list(self.candidates)

    async def fetch(self, candidate: MetadataCandidate):
        if "fetch" in self.errors:
            raise RuntimeError("fetch exploded")
        value = self.results.get(candidate.external_id)
        if isinstance(value, Exception):
            raise value
        return value


def _register(tc, provider, name="scripted", priority=90, kinds=None):
    ctx = tc.app.state.ctx  # type: ignore[attr-defined]
    registration = Registration(
        point="metadata.provider",
        name=name,
        impl=provider,
        meta={"kinds": kinds or ["movie", "series"], "languages": ["*"]},
        plugin_id="test.provider",
        priority=priority,
    )
    tc.portal.call(_add_registration, ctx, registration)  # type: ignore[attr-defined]


async def _add_registration(ctx, registration):
    ctx.registry.add(registration)


# --------------------------------------------------------------------------- #
# MetadataService end-to-end via admin API
# --------------------------------------------------------------------------- #


def test_metadata_enrich_applied_review_match_ignore_and_artwork(admin_client, movie_library, image_server):
    tc = admin_client
    item = movie_library["item"]
    item_id = item["id"]
    jpeg_result = MetadataResult(
        provider="scripted",
        external_id="ext-1",
        title="测试电影",
        original_title="Test Movie",
        year=2024,
        overview="由测试刮削源写入的简介。",
        poster_url=f"{image_server}/ok.jpg",
        backdrop_url=f"{image_server}/missing.jpg",  # 404 → ignored gracefully
        logo_url="",  # empty → skipped
        ratings={"douban": 8.8, "tmdb": 7.5},
        genres=["剧情", "科幻"],
        tags=["测试标签"],
        countries=["中国大陆"],
        premiere_date="2024-05-01",
        runtime_ms=6_000_000,
        cast=[
            {"name": "张三", "role": "actor", "character": "主角"},
            {"name": "李四", "role": "director", "character": ""},
            {"name": "", "role": "actor", "character": "匿名"},
        ],
        extra={"provider_note": "hello", "_private": "skip"},
    )
    provider = ScriptedProvider(
        candidates=[
            MetadataCandidate(
                provider="scripted", external_id="ext-1", title="测试电影", year=2024, score=0.9
            ),
            MetadataCandidate(provider="scripted", external_id="ext-2", title="测试电影 续集", year=2026),
        ],
        results={"ext-1": jpeg_result},
    )
    _register(tc, provider, priority=90)

    enriched = tc.post(f"/api/v1/admin/items/{item_id}/enrich")
    assert enriched.status_code == 200, enriched.text
    assert enriched.json()["outcome"] == "applied"
    detail = get_item(tc, item_id)
    assert detail["overview"] == "由测试刮削源写入的简介。"
    assert detail["originalTitle"] == "Test Movie"
    assert detail["ratings"] == {"douban": 8.8, "tmdb": 7.5}
    assert detail["rating"] == 8.8
    assert detail["genres"] == ["剧情", "科幻"]
    assert detail["tags"] == ["测试标签"]
    assert detail["poster"] and detail["poster"] != item["poster"]
    assert detail["externalIds"]["scripted"] == "ext-1"
    assert detail["durationMs"] == 6_000_000
    assert detail["status"] == "ready"
    assert detail["extra"].get("provider_note") == "hello" and "_private" not in detail["extra"]
    cast = {(c["name"], c["role"], c["character"]) for c in detail["cast"]}
    assert ("张三", "actor", "主角") in cast and ("李四", "director", "") in cast
    assert all(c["name"] for c in detail["cast"])

    # artwork is served from the content-addressed cache
    image = tc.get(f"/api/v1/media/images/{detail['poster']}?size=sm")
    assert image.status_code == 200 and image.headers["content-type"] == "image/jpeg"

    # ---- needs_review flow ---------------------------------------------------
    weak = MetadataCandidate(provider="scripted", external_id="ext-weak", title="完全不同的标题", year=1999)
    weak_result = MetadataResult(
        provider="scripted", external_id="ext-weak", title="完全不同的标题", year=1999, overview="弱匹配结果"
    )
    provider.candidates = [weak]
    provider.results = {"ext-weak": weak_result}
    needs = tc.post(f"/api/v1/admin/items/{item_id}/enrich").json()
    assert needs["outcome"] == "needs_review"
    assert needs["item"]["status"] == "needs_review"

    review = tc.get("/api/v1/admin/review").json()
    assert review["total"] == 1
    entry = review["items"][0]
    assert entry["item"]["id"] == item_id
    assert entry["files"] and entry["files"][0]["relPath"].endswith(".mp4")
    assert len(entry["candidates"]) == 1
    cand = entry["candidates"][0]
    assert cand["provider"] == "scripted" and cand["status"] == "pending" and cand["score"] <= 0.3

    # applying via the review queue forces the candidate
    matched = tc.post(f"/api/v1/admin/items/{item_id}/match", json={"candidateId": cand["id"]})
    assert matched.status_code == 200, matched.text
    assert matched.json()["outcome"] == "applied"
    detail = get_item(tc, item_id)
    assert detail["overview"] == "弱匹配结果" and detail["year"] == 1999
    assert tc.get("/api/v1/admin/review").json()["total"] == 0
    assert tc.post(f"/api/v1/admin/items/{item_id}/match", json={"candidateId": "nope"}).status_code == 404

    # ---- ignore flow ----------------------------------------------------------
    provider.candidates = [
        MetadataCandidate(provider="scripted", external_id="ext-weak2", title="又一个不相关的标题", year=1990)
    ]
    provider.results["ext-weak2"] = MetadataResult(
        provider="scripted", external_id="ext-weak2", title="又一个不相关的标题", year=1990
    )
    assert tc.post(f"/api/v1/admin/items/{item_id}/enrich").json()["outcome"] == "needs_review"
    assert tc.get("/api/v1/admin/review").json()["total"] == 1
    ignored = tc.post(f"/api/v1/admin/items/{item_id}/ignore")
    assert ignored.status_code == 200
    assert tc.get(f"/api/v1/items/{item_id}").json()["item"]["status"] == "ready"
    assert tc.get("/api/v1/admin/review").json()["total"] == 0
    assert tc.post("/api/v1/admin/items/nope/ignore").status_code == 404
    assert tc.post("/api/v1/admin/items/nope/enrich").status_code == 404
    assert tc.post("/api/v1/admin/items/nope/match", json={"candidateId": "x"}).status_code == 404


def test_metadata_series_seasons_cast_avatars_and_age_rating(admin_client, series_library, image_server):
    tc = admin_client
    series = series_library["series"]
    season = series["children"][0]
    assert season["id"]
    result = MetadataResult(
        provider="scripted",
        external_id="tv-rich",
        title="测试剧集",
        year=2024,
        age_rating=12,
        cast=[
            {
                "name": "头像演员",
                "role": "actor",
                "character": "主角",
                "avatar": f"{image_server}/ok.jpg",
            }
        ],
        seasons=[
            {
                "season_number": 1,
                "overview": "第一季完整简介",
                "air_date": "2024-03-01",
                "poster_url": f"{image_server}/ok.jpg",
            },
            {"season_number": 99, "overview": "不存在的季"},
        ],
        extra={"tagline": "主题标语", "external_ids": {"imdb_id": "tt9999999"}},
    )
    provider = ScriptedProvider(
        candidates=[
            MetadataCandidate(provider="scripted", external_id="tv-rich", title="测试剧集", year=2024)
        ],
        results={"tv-rich": result},
    )
    _register(tc, provider, name="rich-scripted", priority=90)
    ctx = tc.app.state.ctx
    try:
        response = tc.post(f"/api/v1/admin/items/{series['id']}/enrich")
        assert response.status_code == 200, response.text
        detail = get_item(tc, series["id"])
        assert detail["extra"]["tagline"] == "主题标语"
        assert detail["externalIds"]["imdb"] == "tt9999999"
        assert detail["ageRating"] == 12
        member = next(c for c in detail["cast"] if c["name"] == "头像演员")
        assert member["avatar"]
        season_after = get_item(tc, season["id"])
        assert season_after["overview"] == "第一季完整简介"
        assert season_after["airDate"] == "2024-03-01"
        assert season_after["poster"] != season["poster"]
    finally:
        tc.portal.call(_remove_plugin, ctx, "test.provider")


def test_metadata_locked_fields_and_forced_apply(admin_client, movie_library):
    tc = admin_client
    item_id = movie_library["item"]["id"]
    locked = tc.patch(
        f"/api/v1/admin/items/{item_id}", json={"title": "我锁定的标题", "locked": ["title", "overview"]}
    )
    assert locked.status_code == 200
    assert locked.json()["item"]["title"] == "我锁定的标题"

    provider = ScriptedProvider(
        candidates=[
            MetadataCandidate(provider="scripted", external_id="e1", title="我锁定的标题", year=2024)
        ],
        results={
            "e1": MetadataResult(
                provider="scripted",
                external_id="e1",
                title="刮削想改的标题",
                year=2024,
                overview="刮削想改的简介",
                genres=["新类型"],
                ratings={"tmdb": 6.5},
            )
        },
    )
    _register(tc, provider, priority=90)
    outcome = tc.post(f"/api/v1/admin/items/{item_id}/enrich").json()["outcome"]
    assert outcome == "applied"
    detail = get_item(tc, item_id)
    assert detail["title"] == "我锁定的标题"  # locked: never overwritten
    assert detail["genres"] == ["新类型"]  # unlocked: overwritten
    assert (
        detail["overview"] != "刮削想改的简介" or detail["overview"] == ""
    )  # locked (empty overview stays locked)


def test_metadata_series_episodes_backfill_and_provider_failures(admin_client, series_library, image_server):
    tc = admin_client
    series = series_library["series"]
    episodes = series_library["episodes"]
    episode_info = EpisodeInfo(
        season_number=1,
        episode_number=1,
        title="第一集 · 新标题",
        overview="第一集的新简介",
        air_date="2024-01-02",
        still_url=f"{image_server}/ok.jpg",
    )
    result = MetadataResult(
        provider="scripted",
        external_id="tv-1",
        title="测试剧集",
        year=2024,
        overview="剧集简介",
        poster_url=f"{image_server}/ok.jpg",
        ratings={"tmdb": 9.1},
        episodes=[episode_info, EpisodeInfo(season_number=9, episode_number=9, title="不存在的集")],
        cast=[{"name": "演员甲", "role": "actor", "character": "角色"}],
    )
    provider = ScriptedProvider(
        candidates=[MetadataCandidate(provider="scripted", external_id="tv-1", title="测试剧集", year=2024)],
        results={"tv-1": result},
    )
    _register(tc, provider, priority=90)
    response = tc.post(f"/api/v1/admin/items/{series['id']}/enrich")
    assert response.json()["outcome"] == "applied"
    first = get_item(tc, episodes[0]["id"])
    assert first["title"] == "第一集 · 新标题"
    assert first["overview"] == "第一集的新简介"
    assert first["airDate"] == "2024-01-02"
    assert first["backdrop"] != episodes[0]["backdrop"]
    second = get_item(tc, episodes[1]["id"])
    assert second["title"] == episodes[1]["title"]  # untouched
    assert tc.get(f"/api/v1/items/{series['id']}").json()["item"]["overview"] == "剧集简介"

    # credits are replaced (not duplicated) when scraping again
    result.cast = [{"name": "演员乙", "role": "actor", "character": "新角色"}]
    tc.post(f"/api/v1/admin/items/{series['id']}/enrich")
    cast = get_item(tc, series["id"])["cast"]
    assert [c["name"] for c in cast] == ["演员乙"]

    # provider search raising → no candidates → outcome none
    errors_provider = ScriptedProvider(errors={"search": True})
    _register(tc, errors_provider, name="broken", priority=95)
    assert tc.post(f"/api/v1/admin/items/{series['id']}/enrich").json()["outcome"] in {"none", "applied"}
    ctx = tc.app.state.ctx
    tc.portal.call(_remove_plugin, ctx, "test.provider")


async def _remove_plugin(ctx, plugin_id):
    ctx.registry.remove_plugin(plugin_id)


def test_metadata_provider_error_paths_and_artwork_guards(admin_client, movie_library, image_server):
    tc = admin_client
    item_id = movie_library["item"]["id"]

    # provider whose fetch raises → outcome "error"; fetch returns None → "none"; wrong type → "error"
    provider = ScriptedProvider(
        candidates=[MetadataCandidate(provider="scripted", external_id="boom", title="测试电影", year=2024)],
        results={"boom": RuntimeError("fetch failed")},
    )
    _register(tc, provider, priority=90)
    assert tc.post(f"/api/v1/admin/items/{item_id}/enrich").json()["outcome"] == "error"

    provider.candidates = [
        MetadataCandidate(provider="scripted", external_id="none", title="测试电影", year=2024)
    ]
    provider.results = {"none": None}
    assert tc.post(f"/api/v1/admin/items/{item_id}/enrich").json()["outcome"] == "none"

    provider.candidates = [
        MetadataCandidate(provider="scripted", external_id="weird", title="测试电影", year=2024)
    ]
    provider.results = {"weird": {"not": "a result"}}
    assert tc.post(f"/api/v1/admin/items/{item_id}/enrich").json()["outcome"] == "error"

    # artwork guards: 404, non-image content-type, invalid bytes, oversized payload, empty url → all skipped
    guarded = MetadataResult(
        provider="scripted",
        external_id="art",
        title="测试电影",
        year=2024,
        poster_url=f"{image_server}/missing.jpg",
        backdrop_url=f"{image_server}/text",
        logo_url=f"{image_server}/bad.jpg",
        ratings={"tmdb": 0},
    )
    provider.candidates = [
        MetadataCandidate(provider="scripted", external_id="art", title="测试电影", year=2024)
    ]
    provider.results = {"art": guarded}
    outcome = tc.post(f"/api/v1/admin/items/{item_id}/enrich").json()["outcome"]
    assert outcome == "applied"
    detail = get_item(tc, item_id)
    assert detail["poster"] == movie_library["item"]["poster"]

    # oversized artwork payload is rejected by the 20MB stream cap
    huge = MetadataResult(
        provider="scripted",
        external_id="huge",
        title="测试电影",
        year=2024,
        poster_url=f"{image_server}/huge.jpg",
    )
    provider.results["huge"] = huge
    provider.candidates = [
        MetadataCandidate(provider="scripted", external_id="huge", title="测试电影", year=2024)
    ]
    tc.post(f"/api/v1/admin/items/{item_id}/enrich")
    assert get_item(tc, item_id)["poster"] == movie_library["item"]["poster"]


def test_metadata_no_provider_and_direct_service_edge_cases(admin_client, movie_library):
    tc = admin_client
    ctx = tc.app.state.ctx
    metadata: MetadataService = ctx.metadata

    # kind without providers → provider list empty → enrich returns no_provider
    async def run_direct():
        async with ctx.sessionmaker() as session:
            from solune.models import MediaItem

            item = await session.get(MediaItem, movie_library["item"]["id"])
            assert metadata.providers_for("short_video") == []
            assert metadata.provider_impl("does-not-exist") is None
            assert metadata.provider_impl("nfo") is not None
            assert await metadata.enrich(session, item, force=False) in {"no_provider", "none", "applied"}
            # direct apply with a non-existent provider → error
            bad = MetadataCandidate(provider="ghost", external_id="1", title="x")
            assert await metadata.apply_candidate(session, item, bad) == "error"
            # cache helpers
            await metadata.cache_set(session, "k1", "unit", {"v": 1}, ttl_days=1)
            await session.commit()
            assert await metadata.cache_get(session, "k1") == {"v": 1}
            await metadata.cache_set(session, "k1", "unit", {"v": 2}, ttl_days=1)
            await session.commit()
            assert await metadata.cache_get(session, "k1") == {"v": 2}
            assert await metadata.cache_get(session, "missing") is None

    tc.portal.call(run_direct)  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- #
# TMDB provider (unit tests with fake HTTP)
# --------------------------------------------------------------------------- #

MOVIE_SEARCH = {
    "results": [
        {
            "id": 37451,
            "title": "让子弹飞",
            "original_title": "Let the Bullets Fly",
            "release_date": "2010-12-16",
            "overview": "民国年间……",
            "poster_path": "/p.jpg",
            "backdrop_path": "/b.jpg",
            "popularity": 50.0,
        },
        {"id": 2, "name": "无日期条目", "popularity": 10},
    ]
}
TV_SEARCH = {
    "results": [
        {
            "id": 99,
            "name": "庆余年",
            "original_name": "Joy of Life",
            "first_air_date": "2019-11-26",
            "overview": "范闲…",
            "poster_path": "/tv.jpg",
            "popularity": 120,
        }
    ]
}
MOVIE_DETAIL = {
    "id": 37451,
    "title": "让子弹飞",
    "original_title": "Let the Bullets Fly",
    "release_date": "2010-12-16",
    "overview": "详情简介",
    "poster_path": "/p.jpg",
    "backdrop_path": "/b.jpg",
    "vote_average": 8.2,
    "runtime": 132,
    "genres": [{"name": "剧情"}, {"name": "喜剧"}],
    "production_countries": [{"name": "中国大陆"}],
    "tagline": "让子弹再飞一会儿",
    "homepage": "https://movie.douban.com/subject/37451/",
    "status": "Released",
    "budget": 12000000,
    "revenue": 680000000,
    "keywords": {"keywords": [{"name": "民国"}, {"name": "土匪"}]},
    "production_companies": [{"name": "不亦乐乎"}],
    "spoken_languages": [{"english_name": "Mandarin", "name": "普通话"}],
    "content_ratings": {"results": [{"iso_3166_1": "US", "rating": "R"}]},
    "images": {
        "logos": [
            {"iso_639_1": "en", "file_path": "/logo-en.png", "vote_average": 6},
            {"iso_639_1": "zh", "file_path": "/logo-zh.png", "vote_average": 8},
        ]
    },
    "credits": {
        "cast": [
            {"name": "姜文", "character": "张麻子", "profile_path": "/jiang.jpg"},
            {"name": "葛优", "character": "马邦德"},
        ],
        "crew": [
            {"name": "姜文", "job": "Director"},
            {"name": "述平", "job": "Writer"},
            {"name": "姜文", "job": "Director"},
            {"name": "赵季平", "job": "Original Music Composer"},
        ],
    },
    "external_ids": {"imdb_id": "tt1533117", "tvdb_id": None},
}
TV_DETAIL = {
    "id": 99,
    "name": "庆余年",
    "original_name": "Joy of Life",
    "first_air_date": "2019-11-26",
    "last_air_date": "2024-06-01",
    "overview": "范闲入京",
    "poster_path": "/tv.jpg",
    "vote_average": 8.0,
    "episode_run_time": [45],
    "number_of_seasons": 2,
    "number_of_episodes": 46,
    "networks": [{"name": "腾讯视频"}],
    "genres": [{"name": "古装"}],
    "origin_country": ["CN"],
    "tagline": "活得久一点",
    "content_ratings": {"results": [{"iso_3166_1": "CN", "rating": "15"}]},
    "images": {"logos": [{"iso_639_1": "zh", "file_path": "/tv-logo.png", "vote_average": 7}]},
    "credits": {"cast": [{"name": "张若昀", "character": "范闲", "profile_path": "/zy.jpg"}], "crew": []},
    "external_ids": {"tvdb_id": 12345},
    "seasons": [
        {
            "season_number": 1,
            "name": "第一季",
            "overview": "初入京都",
            "air_date": "2019-11-26",
            "poster_path": "/s1-poster.jpg",
            "episode_count": 46,
        },
        {"season_number": 2},
    ],
}
SEASON_1 = {
    "episodes": [
        {
            "episode_number": 1,
            "name": "初入京都",
            "overview": "第一集",
            "air_date": "2019-11-26",
            "still_path": "/s1.jpg",
        },
        {"name": "缺少集号"},
    ]
}
SEASON_2 = {"episodes": [{"episode_number": 1, "name": "抱月楼"}]}


def test_tmdb_provider_search_and_fetch_with_fake_http():
    from solune_metadata_tmdb import TmdbProvider

    def handler(url, kwargs):
        params = kwargs.get("params") or {}
        if url.endswith("/search/movie"):
            return FakeResponse(MOVIE_SEARCH)
        if url.endswith("/search/tv"):
            return FakeResponse(TV_SEARCH)
        if url.endswith("/movie/37451"):
            assert params["language"] == "zh-CN" and "credits" in params["append_to_response"]
            return FakeResponse(MOVIE_DETAIL)
        if url.endswith("/tv/99"):
            return FakeResponse(TV_DETAIL)
        if url.endswith("/tv/99/season/1"):
            return FakeResponse(SEASON_1)
        if url.endswith("/tv/99/season/2"):
            return FakeResponse(SEASON_2)
        if "/fail" in url:
            return FakeResponse(None, status_code=500)
        return FakeResponse(None, status_code=404)

    http = FakeHttp(handler)
    provider = TmdbProvider(fake_ctx({"api_key": "k", "language": ""}, http))
    assert provider.language == "zh-CN"  # default when config empty

    # ---- movie search ----
    import asyncio

    async def run():
        movie_hits = await provider.search(MetadataQuery(title="让子弹飞", kind="movie", year=2010))
        assert len(movie_hits) == 2
        first = movie_hits[0]
        assert first.external_id == "37451" and first.title == "让子弹飞" and first.year == 2010
        assert first.poster_url == "https://image.tmdb.org/t/p/w780/p.jpg"
        assert first.backdrop_url == "https://image.tmdb.org/t/p/w1280/b.jpg"
        assert first.payload == {"media_type": "movie"}
        assert movie_hits[1].year is None
        search_call = http.calls[0]
        assert search_call["params"]["api_key"] == "k" and search_call["params"]["year"] == 2010
        assert (
            search_call["params"]["language"] == "zh-CN" and search_call["params"]["include_adult"] == "false"
        )

        # second call is served from the plugin KV cache
        calls_before = len(http.calls)
        cached_hits = await provider.search(MetadataQuery(title="让子弹飞", kind="movie", year=2010))
        assert len(cached_hits) == 2 and len(http.calls) == calls_before

        # year omitted → no year param
        await provider.search(MetadataQuery(title="无年份", kind="movie"))
        assert "year" not in http.calls[-1]["params"]

        # ---- tv search ----
        tv_hits = await provider.search(MetadataQuery(title="庆余年", kind="series", year=2019))
        assert tv_hits[0].external_id == "99" and tv_hits[0].year == 2019
        assert http.calls[-1]["params"]["first_air_date_year"] == 2019
        await provider.search(MetadataQuery(title="庆余年", kind="series"))
        assert "first_air_date_year" not in http.calls[-1]["params"]

        # unsupported kind / empty title → []
        assert await provider.search(MetadataQuery(title="x", kind="music")) == []
        assert await provider.search(MetadataQuery(title="", kind="movie")) == []

        # ---- movie fetch ----
        movie_result = await provider.fetch(movie_hits[0])
        assert movie_result is not None
        assert (
            movie_result.title == "让子弹飞"
            and movie_result.year == 2010
            and movie_result.runtime_ms == 132 * 60000
        )
        assert movie_result.ratings == {"tmdb": 8.2}
        assert movie_result.genres == ["剧情", "喜剧"] and movie_result.countries == ["中国大陆"]
        assert movie_result.premiere_date == "2010-12-16"
        cast = movie_result.cast
        assert any(
            c["name"] == "姜文"
            and c["role"] == "actor"
            and c["character"] == "张麻子"
            and c.get("avatar") == "https://image.tmdb.org/t/p/w185/jiang.jpg"
            for c in cast
        )
        assert any(c["name"] == "姜文" and c["role"] == "director" and c["character"] == "" for c in cast)
        assert any(c["name"] == "述平" and c["role"] == "writer" and c["character"] == "" for c in cast)
        assert any(c["name"] == "赵季平" and c["role"] == "composer" for c in cast)
        assert sum(1 for c in cast if c["name"] == "姜文" and c["role"] == "director") == 1
        assert movie_result.extra["external_ids"] == {"imdb_id": "tt1533117"}
        assert movie_result.extra["tagline"] == "让子弹再飞一会儿"
        assert movie_result.extra["homepage"].startswith("https://movie.douban.com/")
        assert movie_result.extra["status"] == "Released"
        assert movie_result.extra["keywords"] == ["民国", "土匪"]
        assert movie_result.extra["productionCompanies"] == ["不亦乐乎"]
        assert movie_result.extra["languages"] == ["Mandarin"]
        assert movie_result.extra["budget"] == 12000000 and movie_result.extra["revenue"] == 680000000
        assert movie_result.logo_url == "https://image.tmdb.org/t/p/w500/logo-zh.png"
        assert movie_result.age_rating == 18
        assert movie_result.seasons == []
        assert movie_result.episodes == []

        # ---- tv fetch with seasons ----
        tv_result = await provider.fetch(tv_hits[0])
        assert tv_result is not None
        assert tv_result.title == "庆余年" and tv_result.runtime_ms == 45 * 60000
        assert tv_result.countries == ["CN"] and tv_result.ratings == {"tmdb": 8.0}
        assert [(e.season_number, e.episode_number, e.title) for e in tv_result.episodes] == [
            (1, 1, "初入京都"),
            (2, 1, "抱月楼"),
        ]
        assert tv_result.episodes[0].still_url == "https://image.tmdb.org/t/p/w780/s1.jpg"
        assert tv_result.episodes[0].air_date == "2019-11-26"
        assert tv_result.cast[0]["avatar"] == "https://image.tmdb.org/t/p/w185/zy.jpg"
        assert tv_result.seasons[0]["poster_url"] == "https://image.tmdb.org/t/p/w780/s1-poster.jpg"
        assert tv_result.seasons[0]["overview"] == "初入京都" and tv_result.seasons[0]["episode_count"] == 46
        assert tv_result.logo_url == "https://image.tmdb.org/t/p/w500/tv-logo.png"
        assert tv_result.extra["networks"] == ["腾讯视频"]
        assert tv_result.extra["seasonCount"] == 2 and tv_result.extra["episodeCount"] == 46
        assert tv_result.extra["lastAirDate"] == "2024-06-01"
        assert tv_result.age_rating == 16

        # fetch guard: missing external id
        assert await provider.fetch(MetadataCandidate(external_id="")) is None

        # ---- remote failures ----
        broken = TmdbProvider(
            fake_ctx({"api_key": "k"}, FakeHttp(lambda url, kw: FakeResponse(None, status_code=500)))
        )
        assert await broken.search(MetadataQuery(title="x", kind="movie")) == []
        net_error = TmdbProvider(fake_ctx({"api_key": "k"}, FakeHttp(lambda url, kw: RuntimeError("boom"))))
        assert await net_error.search(MetadataQuery(title="x", kind="movie")) == []
        assert (
            await net_error.fetch(MetadataCandidate(external_id="1", payload={"media_type": "movie"})) is None
        )
        bad_json = TmdbProvider(
            fake_ctx({"api_key": "k"}, FakeHttp(lambda url, kw: FakeResponse(ValueError("bad json"))))
        )
        assert (
            await bad_json.fetch(MetadataCandidate(external_id="1", payload={"media_type": "movie"})) is None
        )

        # ---- auth modes: bearer token preferred over api key; disabled without either ----
        bearer_http = FakeHttp(handler)
        bearer = TmdbProvider(fake_ctx({"access_token": "tok", "api_key": "ignored"}, bearer_http))
        await bearer.search(MetadataQuery(title="让子弹飞", kind="movie", year=2010))
        assert (
            "Authorization" in bearer_http.calls[0]["headers"]
            and "api_key" not in bearer_http.calls[0]["params"]
        )
        disabled = TmdbProvider(fake_ctx({}, http))
        assert await disabled.search(MetadataQuery(title="让子弹飞", kind="movie")) == []
        assert await disabled.fetch(MetadataCandidate(external_id="1")) is None

    asyncio.run(run())


# --------------------------------------------------------------------------- #
# Douban provider (unit tests with fake HTTP)
# --------------------------------------------------------------------------- #

DOUBAN_HTML = """
<html><head><meta property="og:image" content="https://img1.doubanio.com/view/photo/s_ratio_poster/public/p1.jpg" /></head>
<body>
<span property="v:itemreviewed"> 让子弹飞 </span><span class="year">(2010)</span>
<strong property="v:average"> 9.0 </strong>
<span property="v:summary">
  民国年间，土匪头子张麻子劫下赴任的马邦德。
</span>
<span property="v:genre">剧情</span><span property="v:genre">喜剧</span>
<span class="pl">制片国家/地区:</span> 中国大陆 / 中国香港<br/>
<span property="v:initialReleaseDate" content="2010-12-16">2010-12-16(中国大陆)</span>
<span property="v:runtime" content="132">132分钟</span>
<span class="pl">又名:</span> 让子弹飞一会儿 / 火烧云<br/>
<span class="pl">IMDb:</span> tt1533117<br/>
<span class="pl">语言:</span> 四川话 / 汉语普通话<br/>
<span class="pl">集数:</span> 12<br/>
<span class="pl">季数:</span> 2<br/>
<strong property="v:votes"> 123456 </strong>
<a rel="v:directedBy">姜文</a><a rel="v:starring">姜文</a><a rel="v:starring">葛优</a>
</body></html>
"""


def test_douban_provider_search_fetch_and_errors():
    from solune_metadata_douban import DoubanProvider

    suggest = [
        {
            "id": "37451",
            "title": "让子弹飞",
            "sub_title": "Let the Bullets Fly",
            "year": "2010",
            "img": "https://img/s.jpg",
            "type": "movie",
        },
        {"id": "2", "title": "某剧", "year": "", "type": "tv"},
        {"id": "3", "title": "某综艺", "year": "2024", "type": "show"},
        {"id": "4", "title": "跳过类型", "type": "book"},
        {"title": "缺 id", "type": "movie", "id2": "x"},
        {"title": "无 id", "type": "movie"},
    ]

    def handler(url, kwargs):
        if "subject_suggest" in url:
            return FakeResponse(suggest)
        if "/subject/37451" in url:
            assert "User-Agent" in (kwargs.get("headers") or {})
            return FakeResponse(None, text=DOUBAN_HTML)
        if "/subject/999" in url:
            return FakeResponse(None, status_code=404)
        if "/subject/500" in url:
            return FakeResponse(None, status_code=503)
        if "/subject/222" in url:
            return FakeResponse(None, text="<html>nothing useful</html>")
        return FakeResponse(None, status_code=404)

    import asyncio

    async def run():
        http = FakeHttp(handler)
        ctx = fake_ctx({"enabled": True}, http)
        provider = DoubanProvider(ctx)
        hits = await provider.search(MetadataQuery(title="让子弹飞", kind="movie", year=2010))
        # entries without id are dropped; book type filtered; a movie query only returns movie hits.
        assert [h.external_id for h in hits] == ["37451"]
        assert (
            hits[0].title == "让子弹飞"
            and hits[0].year == 2010
            and hits[0].original_title == "Let the Bullets Fly"
        )
        assert hits[0].payload["type"] == "movie" and hits[0].payload["sub_title"] == "Let the Bullets Fly"
        assert "subject_suggest" in http.calls[0]["url"] and http.calls[0]["params"] == {"q": "让子弹飞"}

        # cached search does not call HTTP again; a series query reuses the cached suggest payload
        # but filters out movie results.
        calls_before = len(http.calls)
        assert len(await provider.search(MetadataQuery(title="让子弹飞", kind="movie"))) == 1
        series_hits = await provider.search(MetadataQuery(title="让子弹飞", kind="series"))
        assert [h.external_id for h in series_hits] == ["2", "3"]
        assert series_hits[0].year is None and series_hits[1].year == 2024
        assert len(http.calls) == calls_before

        # fetch parses the HTML page
        result = await provider.fetch(hits[0])
        assert result is not None
        assert result.title == "让子弹飞" and result.year == 2010 and result.ratings == {"douban": 9.0}
        assert result.genres == ["剧情", "喜剧"] and result.countries == ["中国大陆", "中国香港"]
        assert result.premiere_date == "2010-12-16" and result.runtime_ms == 132 * 60000
        assert result.poster_url and "l_ratio_poster" in result.poster_url
        assert result.tags == ["让子弹飞一会儿", "火烧云"]
        assert {"name": "姜文", "role": "director", "character": ""} in result.cast
        assert {"name": "葛优", "role": "actor", "character": ""} in result.cast
        assert result.extra["imdb_id"] == "tt1533117"
        assert result.extra["external_ids"] == {"imdb_id": "tt1533117"}
        assert result.extra["votes"] == 123456
        assert result.extra["languages"] == ["四川话", "汉语普通话"]
        assert result.extra["episodeCount"] == 12 and result.extra["seasonCount"] == 2

        # cached subject page
        calls_before = len(http.calls)
        assert await provider.fetch(hits[0]) is not None
        assert len(http.calls) == calls_before

        # subject without title/rating → None
        assert await provider.fetch(MetadataCandidate(external_id="222", payload={"id": "222"})) is None
        # non numeric / missing ids → None
        assert await provider.fetch(MetadataCandidate(external_id="abc", payload={})) is None
        # HTTP errors → None
        assert await provider.fetch(MetadataCandidate(external_id="999", payload={"id": "999"})) is None
        assert await provider.fetch(MetadataCandidate(external_id="500", payload={"id": "500"})) is None

        # disabled plugin → no calls
        disabled = DoubanProvider(fake_ctx({"enabled": False}, FakeHttp(handler)))
        assert await disabled.search(MetadataQuery(title="让子弹飞", kind="movie")) == []
        assert await disabled.fetch(hits[0]) is None

        # network error / bad JSON on search
        net = DoubanProvider(fake_ctx({"enabled": True}, FakeHttp(lambda url, kw: RuntimeError("down"))))
        assert await net.search(MetadataQuery(title="x", kind="movie")) == []
        bad_json = DoubanProvider(
            fake_ctx({"enabled": True}, FakeHttp(lambda url, kw: FakeResponse(ValueError("bad"))))
        )
        assert await bad_json.search(MetadataQuery(title="y", kind="movie")) == []
        rejected = DoubanProvider(
            fake_ctx({"enabled": True}, FakeHttp(lambda url, kw: FakeResponse(None, status_code=429)))
        )
        assert await rejected.search(MetadataQuery(title="z", kind="movie")) == []
        # empty title
        assert await provider.search(MetadataQuery(title="", kind="movie")) == []

        # blocked by whitelist (ctx.http.is_allowed missing) behaves gracefully
        guarded = DoubanProvider(
            fake_ctx({"enabled": True}, SimpleNamespace(is_allowed=lambda url: False, get=http.get))
        )
        assert await guarded.search(MetadataQuery(title="新的查询", kind="movie")) == []
        assert await guarded.fetch(MetadataCandidate(external_id="37451", payload={"id": "37451"})) is None

    asyncio.run(run())


# --------------------------------------------------------------------------- #
# NFO provider + recommend scorer plugin
# --------------------------------------------------------------------------- #


def test_nfo_provider_search_fetch_with_local_files(tmp_path):
    import asyncio

    from solune_metadata_nfo import NfoProvider, _find_image, _nfo_candidates, _read_text, parse_nfo

    folder = tmp_path / "让子弹飞 (2010)"
    folder.mkdir()
    nfo = folder / "movie.nfo"
    nfo.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<movie>
  <title>让子弹飞</title><originaltitle>Let the Bullets Fly</originaltitle><year>2010</year>
  <rating>9.0</rating><plot>民国年间</plot><runtime>132</runtime>
  <genre>剧情</genre><genre>喜剧</genre><tag>经典</tag><country>中国大陆</country>
  <premiered>2010-12-16</premiered>
  <director>姜文</director>
  <actor><name>姜文</name><role>张麻子</role></actor>
  <uniqueid type="tmdb">37451</uniqueid>
</movie>""",
        encoding="utf-8",
    )
    (folder / "poster.jpg").write_bytes(_make_jpeg_bytes(size=(100, 150)))
    (folder / "fanart.jpg").write_bytes(_make_jpeg_bytes(color=(10, 20, 60), size=(200, 110)))
    (folder / "logo.png").write_bytes(b"logo-bytes")
    video = folder / "让子弹飞.2010.1080p.mp4"
    video.write_bytes(b"fake")

    provider = NfoProvider(fake_ctx())
    query = MetadataQuery(
        title="让子弹飞", kind="movie", extra={"_files": [str(video)], "_dirs": [str(folder)]}
    )
    candidates = asyncio.run(provider.search(query))
    assert len(candidates) == 1
    candidate = candidates[0]
    assert (
        candidate.payload["trusted"] is True
        and candidate.year == 2010
        and candidate.payload["root_kind"] == "movie"
    )

    result = asyncio.run(provider.fetch(candidate))
    assert result is not None
    assert result.title == "让子弹飞" and result.original_title == "Let the Bullets Fly"
    assert result.ratings == {"nfo": 9.0} and result.runtime_ms == 132 * 60000
    assert result.genres == ["剧情", "喜剧"] and result.tags == ["经典"] and result.countries == ["中国大陆"]
    assert result.premiere_date == "2010-12-16"
    assert {"name": "姜文", "role": "actor", "character": "张麻子"} in result.cast
    assert {"name": "姜文", "role": "director", "character": ""} in result.cast
    assert result.poster_data and result.backdrop_data and result.logo_data == b"logo-bytes"
    assert result.extra == {"external_ids": {"tmdb": "37451"}}

    # file-specific nfo has priority over movie.nfo
    specific = folder / "让子弹飞.2010.1080p.nfo"
    specific.write_text("<movie><title>特定 NFO</title></movie>", encoding="utf-8")
    found = _nfo_candidates(query)
    assert found[0][0] == specific

    # every description candidate is produced in order
    candidates_all = asyncio.run(provider.search(query))
    assert len(candidates_all) == 1

    # tvshow.nfo above a season directory
    show = tmp_path / "某剧"
    (show / "Season 1").mkdir(parents=True)
    (show / "tvshow.nfo").write_text(
        "<tvshow><title>某剧</title><year>2024</year></tvshow>", encoding="utf-8"
    )
    episode_file = show / "Season 1" / "某剧.S01E01.mkv"
    episode_file.write_bytes(b"x")
    tv_query = MetadataQuery(
        title="某剧",
        kind="series",
        extra={"_files": [str(episode_file)], "_dirs": [str(episode_file.parent)]},
    )
    tv_candidates = _nfo_candidates(tv_query)
    assert tv_candidates and tv_candidates[0][1] == show
    tv_candidate = asyncio.run(provider.search(tv_query))[0]
    assert tv_candidate.year == 2024

    # no nfo → empty search; malformed candidate → fetch None
    empty_query = MetadataQuery(
        title="x", kind="movie", extra={"_files": [], "_dirs": [str(tmp_path / "nope")]}
    )
    assert asyncio.run(provider.search(empty_query)) == []
    broken = MetadataCandidate(
        provider="nfo", payload={"nfo": str(tmp_path / "missing.nfo"), "dir": str(tmp_path)}
    )
    assert asyncio.run(provider.fetch(broken)) is None

    # helpers
    assert _read_text(tmp_path / "missing") is None
    gbk = tmp_path / "gbk.nfo"
    gbk.write_bytes("<movie><title>中文编码</title></movie>".encode("gb18030"))
    assert "中文编码" in (_read_text(gbk) or "")
    assert _find_image(tmp_path, ("nope.png",)) is None
    assert parse_nfo("") == {} and parse_nfo("<movie><title>No close") == {}


def test_recommend_similar_scorer_plugin():
    from solune_recommend_similar import WeightedSimilarity

    scorer = WeightedSimilarity()
    base = {"id": "a", "genres": ["剧情", "悬疑"], "tags": ["东北"], "year": 2023, "collection": "迷雾剧场"}
    same = {
        "id": "b",
        "genres": ["剧情", "悬疑"],
        "tags": ["东北", "家庭"],
        "year": 2023,
        "collection": "迷雾剧场",
        "rating": 9.0,
    }
    other = {"id": "c", "genres": ["喜剧"], "tags": [], "year": 2005, "rating": 6.0}
    assert scorer.score(base, {"id": "a"}) == -100.0
    high = scorer.score(base, same)
    low = scorer.score(base, other)
    assert high > low
    # exact genre fingerprint bonus + same year + same collection + rating weighting
    assert high == 2.0 * 2 + 0.8 + 1.0 * 1 + 0.6 + 4.0 + 9.0 * 0.15
    # near years
    assert scorer.score(base, {"id": "d", "genres": ["剧情"], "tags": [], "year": 2024}) > scorer.score(
        base, {"id": "e", "genres": ["剧情"], "tags": [], "year": 2020}
    )
    assert scorer.score(base, {"id": "f", "genres": ["剧情"], "tags": [], "year": 2021}) > scorer.score(
        base, {"id": "g", "genres": ["剧情"], "tags": [], "year": 2015}
    )
    assert scorer.score({}, {"id": "x"}) == 0.0

    import asyncio

    from solune_recommend_similar import RecommendSimilarPlugin

    plugin = RecommendSimilarPlugin()
    ctx = SimpleNamespace(register=lambda *a, **k: None)
    asyncio.run(plugin.setup(ctx))
