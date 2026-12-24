"""v0.1.3 official plugin improvements and regression tests."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from solune_plugin_sdk.storage import RemoteCacheBackend, RemoteFile


class FakeResponse:
    def __init__(
        self,
        payload: Any = None,
        status_code: int = 200,
        *,
        text: str | None = None,
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
    ):
        self._payload = payload
        self.status_code = status_code
        self.text = text if text is not None else (json.dumps(payload) if payload is not None else "")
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


class FakeKv:
    def __init__(self) -> None:
        self.store: dict[str, Any] = {}

    async def get(self, key, default=None):
        return self.store.get(key, default)

    async def set(self, key, value, ttl_seconds=None):
        self.store[key] = value


class CaptureCtx:
    def __init__(self, config: dict | None = None, handler=None) -> None:
        self.config = config or {}
        self.http = FakeHttp(handler or (lambda method, url, kw: FakeResponse({})))
        self.kv = FakeKv()
        self.registered: list[dict[str, Any]] = []
        self.subscribed: dict[str, Any] = {}
        self.warnings: list[str] = []
        self.logger = SimpleNamespace(
            warning=self._warn, info=lambda *a, **k: None, exception=lambda *a, **k: None
        )

    def _warn(self, message: str, **kwargs: Any) -> None:
        self.warnings.append(message)

    def register(self, point: str, name: str, impl: Any = None, **kwargs: Any) -> None:
        self.registered.append({"point": point, "name": name, "impl": impl, **kwargs})

    def subscribe(self, event_type: str, handler: Any) -> None:
        self.subscribed[event_type] = handler


# --------------------------------------------------------------------------- #
# SDK remote cache + storage plugins
# --------------------------------------------------------------------------- #


def test_remote_cache_excludes_nested_dirs_and_saves_manifest_on_early_close(tmp_path):
    class FakeRemote(RemoteCacheBackend):
        plugin_id = "test.remote"

        def remote_exists(self, root_path: str) -> bool:
            return root_path == "/root"

        def list_remote(self, root_path: str) -> list[RemoteFile]:
            return [
                RemoteFile(rel_path="cache/secret.mp4", remote_id="s", size=4, mtime=1.0),
                RemoteFile(rel_path="cache/deep/x.mp4", remote_id="x", size=4, mtime=1.0),
                RemoteFile(rel_path="keep.mp4", remote_id="k", size=5, mtime=1.0),
                RemoteFile(rel_path="keep.mp4", remote_id="k", size=5, mtime=1.0),
            ]

        def download_remote(self, remote_id, root_path, rel_path, local_path):
            Path(local_path).write_bytes(b"CACHE")

    backend = FakeRemote({}, cache_root=tmp_path / "cache", storage_id="r1")
    found = list(backend.walk("/root", {"mp4"}, ["cache"]))
    assert [entry.rel_path for entry in found] == ["keep.mp4"]
    manifest = tmp_path / "cache" / "manifest.json"
    assert manifest.is_file()

    backend._manifest.clear()
    manifest.unlink()
    generator = backend.walk("/root", {"mp4"}, ["cache"])
    first = next(generator)
    assert first.rel_path == "keep.mp4"
    generator.close()
    # Even when a caller stops early, downloaded entries are persisted for reuse.
    assert manifest.is_file() and "keep.mp4" in manifest.read_text(encoding="utf-8")


def test_storage_cloud_115_download_and_quark_error_handling(tmp_path):
    from solune_storage_cloud import Cloud115Adapter, QuarkAdapter

    calls: list[dict[str, Any]] = []

    class StreamResp:
        def __init__(self, *, status=200, headers=None, chunks=(b"",)):
            self.status_code = status
            self.headers = headers or {}
            self._chunks = chunks

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def iter_bytes(self, size=65536):
            yield from self._chunks

    class Client:
        def __init__(self, download_body: bytes):
            self.download_body = download_body

        def stream(self, method, url, **kwargs):
            calls.append({"method": method, "url": url, **kwargs})
            if url.endswith("/files/download"):
                return StreamResp(
                    headers={"Content-Type": "application/json"},
                    chunks=[
                        json.dumps({"state": True, "data": {"file_url": "https://cdn.115.test/v"}}).encode()
                    ],
                )
            return StreamResp(headers={"Content-Type": "video/mp4"}, chunks=[self.download_body])

        def post(self, url, **kwargs):
            calls.append({"method": "POST", "url": url, **kwargs})
            if "file/download" in url:
                return FakeResponse({"code": 0, "data": [{"download_url": "https://cdn.quark.test/v"}]})
            return FakeResponse({"code": 0, "data": {"list": []}})

        def get(self, url, **kwargs):
            calls.append({"method": "GET", "url": url, **kwargs})
            return FakeResponse({"state": True, "data": {"list": []}})

        def close(self):
            pass

    client = Client(b"VIDEO")
    adapter = Cloud115Adapter({"cookie": "UID=1", "base_url": "https://115.test"}, client=client)
    output = tmp_path / "115.mp4"
    adapter.download("pick-1", output)
    assert output.read_bytes() == b"VIDEO"
    assert calls[0]["url"].endswith("/files/download")
    assert calls[0]["params"] == {"pickcode": "pick-1"}
    assert calls[0]["headers"]["Referer"] == "https://115.com/"
    assert calls[1]["url"] == "https://cdn.115.test/v"
    assert "Cookie" not in calls[1].get("headers", {})

    # 115 list pagination also accepts dict-shaped data.list responses.
    listing = Cloud115Adapter({"cookie": "c=1", "base_url": "https://115.test"}, client=client)
    assert listing._list_folder("0") == []
    assert listing.remote_exists("/") is True

    # Root existence performs an authenticated list request instead of assuming success.
    class FailingListClient(Client):
        def get(self, url, **kwargs):
            return FakeResponse({"state": False, "message": "bad cookie"})

    assert (
        Cloud115Adapter(
            {"cookie": "bad", "base_url": "https://115.test"}, client=FailingListClient(b"")
        ).remote_exists("/")
        is False
    )

    quark = QuarkAdapter({"cookie": "q=1", "base_url": "https://quark.test"}, client=client)
    quark_target = tmp_path / "quark.mp4"
    quark.download("fid-1", quark_target)
    assert quark_target.read_bytes() == b"VIDEO"

    class BadQuarkClient:
        def post(self, url, **kwargs):
            return FakeResponse({"code": 41001, "message": "expired cookie"})

        def stream(self, method, url, **kwargs):  # pragma: no cover - must not be reached
            raise AssertionError("download address should not be requested on API error")

        def close(self):
            pass

    bad_quark = QuarkAdapter({"cookie": "q=1", "base_url": "https://quark.test"}, client=BadQuarkClient())
    with pytest.raises(RuntimeError, match="expired cookie"):
        bad_quark.download("fid", tmp_path / "bad.mp4")


def test_webdav_origin_and_path_traversal_guards(tmp_path):
    from solune_storage_webdav import WebdavBackend, parse_multistatus

    xml = """<?xml version="1.0"?>
    <d:multistatus xmlns:d="DAV:">
      <d:response><d:href>/dav/root/</d:href><d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop></d:propstat></d:response>
      <d:response><d:href>/dav/root/../secret.mp4</d:href><d:propstat><d:prop><d:resourcetype/><d:getcontentlength>1</d:getcontentlength></d:prop></d:propstat></d:response>
      <d:response><d:href>https://evil.test/dav/root/x.mp4</d:href><d:propstat><d:prop><d:resourcetype/><d:getcontentlength>1</d:getcontentlength></d:prop></d:propstat></d:response>
      <d:response><d:href>/dav/root/sub/a%20b.mp4</d:href><d:propstat><d:prop><d:resourcetype/><d:getcontentlength>9</d:getcontentlength></d:prop></d:propstat></d:response>
      <d:response><d:href>/dav/root/sub/a%20b.mp4</d:href><d:propstat><d:prop><d:resourcetype/><d:getcontentlength>9</d:getcontentlength></d:prop></d:propstat></d:response>
    </d:multistatus>"""
    parsed = parse_multistatus(xml, "https://dav.test/dav/root/", "/dav/root")
    assert [(row[1], row[2]) for row in parsed] == [("sub/a b.mp4", False)]
    with pytest.raises(ValueError):
        parse_multistatus("<broken", "https://dav.test/dav/root/", "/dav/root")

    backend = WebdavBackend(
        {"url": "https://dav.test/dav/root"}, cache_root=tmp_path / "webdav", client=SimpleNamespace()
    )
    with pytest.raises(ValueError):
        backend._root_url("https://evil.test/dav/root")
    with pytest.raises(RuntimeError):
        backend.download_remote("https://evil.test/x.mp4", "/", "x.mp4", tmp_path / "x.mp4")
    with pytest.raises(ValueError):
        WebdavBackend({"url": "ftp://dav.test"}, cache_root=tmp_path / "webdav2")


# --------------------------------------------------------------------------- #
# Metadata plugins
# --------------------------------------------------------------------------- #


def test_nfo_fallback_episode_nfos_mpaa_and_size_limits(tmp_path):
    from solune_metadata_nfo import NfoProvider, _read_text, parse_nfo

    from solune_plugin_sdk import MetadataQuery

    assert parse_nfo("<movie></movie>") == {}
    assert parse_nfo('<!DOCTYPE movie [<!ENTITY x "y">]><movie><title>x</title></movie>') == {}
    parsed = parse_nfo(
        """<episodedetails><title>试播集</title><season>2</season><episode>3</episode>
        <mpaa>PG-13</mpaa><credits>编剧甲</credits><aired>2024-01-02</aired>
        <plot>简介</plot></episodedetails>"""
    )
    assert parsed["season"] == 2 and parsed["episode"] == 3 and parsed["age_rating"] == 12
    assert {"name": "编剧甲", "role": "writer", "character": ""} in parsed["cast"]
    assert parsed["premiere_date"] == "2024-01-02"

    folder = tmp_path / "电影 (2024)"
    folder.mkdir()
    (folder / "film.nfo").write_text("<movie></movie>", encoding="utf-8")
    (folder / "movie.nfo").write_text(
        "<movie><title>有效 NFO</title><year>2024</year></movie>", encoding="utf-8"
    )
    video = folder / "film.mp4"
    video.write_bytes(b"x")
    provider = NfoProvider(CaptureCtx())
    query = MetadataQuery(title="电影", kind="movie", extra={"_files": [str(video)], "_dirs": [str(folder)]})
    candidates = asyncio.run(provider.search(query))
    assert len(candidates) == 1 and candidates[0].title == "有效 NFO"
    assert candidates[0].payload["nfo"].endswith("movie.nfo")

    show = tmp_path / "某剧"
    season_dir = show / "Season 1"
    season_dir.mkdir(parents=True)
    (show / "tvshow.nfo").write_text("<tvshow><title>某剧</title></tvshow>", encoding="utf-8")
    episode_files = []
    for index in (1, 2):
        video_path = season_dir / f"某剧.S01E0{index}.mkv"
        video_path.write_bytes(b"x")
        episode_files.append(video_path)
        if index == 1:
            nfo_path = video_path.with_suffix(".nfo")
            nfo_path.write_text(
                "<episodedetails><season>1</season><episode>1</episode><title>第一集</title>"
                "<plot>开篇</plot></episodedetails>",
                encoding="utf-8",
            )
        elif index == 2:
            video_path.with_suffix(".nfo").write_text(
                "<episodedetails><title>空</title></episodedetails>", encoding="utf-8"
            )
    tv_query = MetadataQuery(
        title="某剧",
        kind="series",
        extra={"_files": [str(path) for path in episode_files], "_dirs": [str(season_dir)]},
    )
    tv_candidates = asyncio.run(provider.search(tv_query))
    assert len(tv_candidates) == 1
    assert len(tv_candidates[0].payload["episode_nfos"]) == 2
    result = asyncio.run(provider.fetch(tv_candidates[0]))
    assert result is not None and len(result.episodes) == 1
    assert (result.episodes[0].season_number, result.episodes[0].episode_number) == (1, 1)
    assert result.episodes[0].title == "第一集" and result.episodes[0].overview == "开篇"

    oversized = tmp_path / "huge.nfo"
    oversized.write_bytes(b"x" * (2 * 1024 * 1024 + 1))
    assert _read_text(oversized) is None


def _tmdb_ctx(config: dict, handler):
    return CaptureCtx(config, handler)


def test_tmdb_many_seasons_cache_key_and_media_type_guard():
    from solune_metadata_tmdb import TmdbProvider

    from solune_plugin_sdk import MetadataCandidate, MetadataQuery

    calls: list[str] = []

    def handler(method, url, kwargs):
        calls.append(url)
        if "/search/movie" in url:
            return FakeResponse({"results": [{"id": 1, "title": "电影", "release_date": "2024-01-01"}]})
        if url.endswith("/tv/99"):
            return FakeResponse(
                {
                    "id": 99,
                    "name": "长剧",
                    "seasons": [{"season_number": n, "name": f"第{n}季"} for n in range(1, 14)],
                }
            )
        if "/tv/99/season/" in url:
            number = int(url.rsplit("/", 1)[-1])
            return FakeResponse({"episodes": [{"episode_number": 1, "name": f"S{number}E1"}]})
        return FakeResponse(None, status_code=404)

    ctx = _tmdb_ctx({"api_key": "k", "base_url": "https://a.tmdb.test/3"}, handler)
    provider = TmdbProvider(ctx)
    asyncio.run(provider.search(MetadataQuery(title="电影", kind="movie")))
    assert len(calls) == 1
    ctx.config["base_url"] = "https://b.tmdb.test/3"
    asyncio.run(provider.search(MetadataQuery(title="电影", kind="movie")))
    assert len(calls) == 2
    asyncio.run(provider.search(MetadataQuery(title="电影", kind="movie")))
    assert len(calls) == 2

    calls.clear()
    result = asyncio.run(provider.fetch(MetadataCandidate(external_id="99", payload={"media_type": "tv"})))
    assert result is not None and len(result.seasons) == 13 and len(result.episodes) == 12
    season_calls = [url.rsplit("/", 1)[-1] for url in calls if "/season/" in url]
    assert season_calls == [str(n) for n in range(1, 13)]
    assert (
        asyncio.run(provider.fetch(MetadataCandidate(external_id="1", payload={"media_type": "person"})))
        is None
    )


def test_bangumi_episode_pagination_and_search_cache():
    from solune_metadata_bangumi import BangumiProvider

    from solune_plugin_sdk import MetadataQuery

    state = {"search_calls": 0, "episode_offsets": []}

    def handler(method, url, kwargs):
        if url.endswith("/v0/search/subjects"):
            state["search_calls"] += 1
            return FakeResponse(
                {
                    "data": [
                        {
                            "id": 12,
                            "name": "Frieren",
                            "name_cn": "葬送的芙莉莲",
                            "date": "2023-09-29",
                            "images": {"large": "https://img/l.jpg"},
                        }
                    ]
                }
            )
        if url.endswith("/v0/subjects/12"):
            return FakeResponse(
                {
                    "id": 12,
                    "name": "Frieren",
                    "name_cn": "葬送的芙莉莲",
                    "date": "2023-09-29",
                    "eps": 150,
                    "tags": "bad-shape",
                }
            )
        if url.endswith("/v0/episodes"):
            offset = int(kwargs["params"]["offset"])
            state["episode_offsets"].append(offset)
            if offset == 0:
                rows = [{"ep": number, "type": 0, "name_cn": f"第{number}集"} for number in range(1, 101)]
            elif offset == 100:
                rows = [{"ep": 101, "type": 0, "name_cn": "第101集"}]
            else:
                rows = []
            return FakeResponse({"data": rows})
        return FakeResponse(None, status_code=404)

    ctx = CaptureCtx({"enabled": True, "base_url": "https://bgm.test"}, handler)
    provider = BangumiProvider(ctx)
    first = asyncio.run(provider.search(MetadataQuery(title="芙莉莲", kind="series")))
    second = asyncio.run(provider.search(MetadataQuery(title="芙莉莲", kind="series")))
    assert len(first) == 1 and len(second) == 1 and state["search_calls"] == 1
    result = asyncio.run(provider.fetch(first[0]))
    assert result is not None
    assert len(result.episodes) == 101
    assert result.premiere_date == "2023-09-29" and result.extra["episodeCount"] == 150
    assert state["episode_offsets"] == [0, 100]


def test_douban_kind_filter_cache_base_url_and_bad_shapes():
    from solune_metadata_douban import DoubanProvider

    from solune_plugin_sdk import MetadataQuery

    calls: list[str] = []

    def handler(method, url, kwargs):
        calls.append(url)
        if "subject_suggest" in url:
            return FakeResponse(
                [
                    {"id": "1", "title": "同名", "type": "movie", "year": "2024"},
                    {"id": "2", "title": "同名剧", "type": "tv", "year": "2024"},
                ]
            )
        return FakeResponse({"bad": "shape"})

    ctx = CaptureCtx({"enabled": True, "base_url": "https://douban.a.test"}, handler)
    provider = DoubanProvider(ctx)
    movies = asyncio.run(provider.search(MetadataQuery(title="同名", kind="movie")))
    assert [hit.external_id for hit in movies] == ["1"]
    series = asyncio.run(provider.search(MetadataQuery(title="同名", kind="series")))
    assert [hit.external_id for hit in series] == ["2"]
    assert len(calls) == 1
    ctx.config["base_url"] = "https://douban.b.test"
    asyncio.run(provider.search(MetadataQuery(title="同名", kind="movie")))
    assert len(calls) == 2

    bad = CaptureCtx({"enabled": True, "base_url": "https://douban.c.test"}, handler)
    provider_bad = DoubanProvider(bad)
    bad.http.handler = lambda method, url, kw: FakeResponse({"not": "a list"})
    assert asyncio.run(provider_bad.search(MetadataQuery(title="坏数据", kind="movie"))) == []


# --------------------------------------------------------------------------- #
# AI / 弹幕 / 通知 / 字幕
# --------------------------------------------------------------------------- #


def test_ai_openai_chunked_translation_and_interpret_cache(monkeypatch):
    import solune_ai_openai as ai_module
    from solune_ai_openai import AiProvider, ensure_webvtt, normalize_interpretation

    assert normalize_interpretation(
        {"keywords": "科幻", "kinds": "movie", "genres": "动作", "yearFrom": "2020"}
    ) == {
        "keywords": ["科幻"],
        "kinds": ["movie"],
        "genres": ["动作"],
        "yearFrom": 2020,
        "yearTo": None,
        "explanation": "",
    }
    assert ensure_webvtt("some prose\nWEBVTT\n\n00:00:01.000 --> 00:00:02.000\n你好").startswith("WEBVTT")
    assert "some prose" not in ensure_webvtt("some prose\nWEBVTT\n\n00:00:01.000 --> 00:00:02.000\n你好")

    monkeypatch.setattr(ai_module, "MAX_CHUNK_CHARS", 120)
    vtt = "WEBVTT\n\n"
    for index in range(1, 6):
        vtt += f"00:00:0{index}.000 --> 00:00:0{index}.900\n你好第{index}句\n\n"
    calls: list[dict[str, Any]] = []

    def translate_handler(method, url, kwargs):
        calls.append(kwargs)
        user = kwargs["json"]["messages"][-1]["content"]
        translated = user.replace("你好", "Hello")
        return FakeResponse({"choices": [{"message": {"content": translated}}]})

    provider = AiProvider(CaptureCtx({"api_key": "k", "base_url": "https://ai.test/v1"}, translate_handler))
    result = asyncio.run(provider.translate_vtt(vtt, "en"))
    assert result is not None and result.count("WEBVTT") == 1
    assert all(f"Hello第{index}句" in result for index in range(1, 6))
    assert len(calls) > 1

    interpret_calls = {"count": 0}

    def interpret_handler(method, url, kwargs):
        interpret_calls["count"] += 1
        content = [{"type": "text", "text": '{"keywords": ["三体"], "kinds": ["series"]}'}]
        return FakeResponse({"choices": [{"message": {"content": content}}]})

    interpret_ctx = CaptureCtx({"api_key": "k"}, interpret_handler)
    interpret_provider = AiProvider(interpret_ctx)
    first = asyncio.run(interpret_provider.interpret("三体"))
    second = asyncio.run(interpret_provider.interpret("三体"))
    assert first == second and first and first["keywords"] == ["三体"]
    assert interpret_calls["count"] == 1


def test_dandanplay_episode_hints_and_comment_sanitizing():
    from solune_danmaku_dandanplay import DandanplayProvider, parse_comments, pick_episode

    payload = {
        "animes": [
            {
                "animeTitle": "Other Show",
                "episodes": [{"episodeId": 1, "episodeTitle": "第2集"}],
            },
            {
                "animeTitle": "漫长",
                "episodes": [{"episodeId": 2, "episodeTitle": "第2集"}],
            },
        ]
    }
    assert pick_episode(payload, {"title": "漫长", "episodeNumber": 2}) == "2"
    assert pick_episode(payload, {"title": "不存在", "episodeNumber": 2}) is None
    comments = parse_comments(
        {
            "comments": [
                {"t": float("nan"), "content": "nan"},
                {"t": "inf", "content": "inf"},
                {"t": -1, "content": "negative"},
                {"t": 1.5, "m": 99, "c": 999999999, "content": "too-bright"},
            ]
        }
    )
    assert comments == [{"time": 1.5, "mode": 1, "color": 0xFFFFFF, "text": "too-bright"}]

    state: dict[str, Any] = {"search_params": None}

    def handler(method, url, kwargs):
        if "search/episodes" in url:
            state["search_params"] = kwargs["params"]
            return FakeResponse({"animes": [{"episodes": [{"episodeId": 33, "episodeTitle": "第3集"}]}]})
        if "/comment/33" in url:
            return FakeResponse({"comments": [{"t": 2, "m": 1, "c": 0xFFFFFF, "content": "弹幕"}]})
        return FakeResponse(None, status_code=404)

    provider = DandanplayProvider(CaptureCtx({"enabled": True, "app_id": "a", "app_secret": "b"}, handler))
    found = asyncio.run(provider.fetch_comments({"title": "某剧", "episodeNumber": 3}))
    assert found and found[0]["text"] == "弹幕"
    assert state["search_params"]["episode"] == "3"


def test_notify_plugins_error_codes_wildcards_and_truncation():
    from solune_notify_bark import BarkChannel
    from solune_notify_bark import parse_events as bark_events
    from solune_notify_webhook import NotifyWebhookPlugin
    from solune_notify_webhook import parse_events as webhook_events
    from solune_notify_wecom import WecomChannel
    from solune_notify_wecom import parse_events as wecom_events

    assert bark_events("*") == [
        "watchlist.new_episode",
        "item.imported",
        "library.scanned",
        "item.metadata.updated",
    ]
    assert wecom_events("*") == [
        "watchlist.new_episode",
        "item.imported",
        "library.scanned",
        "item.metadata.updated",
    ]
    assert set(webhook_events("*")) == {
        "watchlist.new_episode",
        "item.imported",
        "library.scanned",
        "item.metadata.updated",
    }

    webhook_calls: list[dict[str, Any]] = []

    def webhook_handler(method, url, kwargs):
        webhook_calls.append(kwargs)
        return FakeResponse({})

    webhook_ctx = CaptureCtx({"url": "https://hooks.test/x", "events": "*"}, webhook_handler)
    asyncio.run(NotifyWebhookPlugin().setup(webhook_ctx))
    assert set(webhook_ctx.subscribed) == {
        "item.imported",
        "item.metadata.updated",
        "library.scanned",
        "watchlist.new_episode",
    }
    asyncio.run(webhook_ctx.subscribed["item.imported"]({"itemId": "i1"}))
    assert webhook_calls[0]["json"]["event"] == "item.imported"

    bark_ctx = CaptureCtx({"device_key": "k"}, lambda m, u, k: FakeResponse({"code": 400}))
    bark = BarkChannel(bark_ctx)
    assert asyncio.run(bark.send("item.imported", {"itemId": "i1"})) is False
    assert bark.deliveries == 1
    bark_ctx2 = CaptureCtx({"device_key": "k"}, lambda m, u, k: FakeResponse({"code": 200}))
    assert asyncio.run(BarkChannel(bark_ctx2).send("item.imported", {"itemId": "i1"})) is True

    wecom_ctx = CaptureCtx(
        {"webhook_url": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=k"},
        lambda m, u, k: FakeResponse({"errcode": 93000, "errmsg": "invalid key"}),
    )
    wecom = WecomChannel(wecom_ctx)
    assert asyncio.run(wecom.send("library.scanned", {"libraryId": "l1"})) is False
    assert wecom.deliveries == 1
    long_payload_calls: list[dict[str, Any]] = []
    wecom_ok = WecomChannel(
        CaptureCtx(
            {"webhook_url": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=k"},
            lambda m, u, k: long_payload_calls.append(k) or FakeResponse({"errcode": 0}),
        )
    )
    assert asyncio.run(wecom_ok.send("item.imported", {"itemId": "字" * 3000})) is True
    content = long_payload_calls[0]["json"]["markdown"]["content"]
    assert len(content.encode("utf-8")) <= 3800


def test_subtitle_providers_ids_multifile_and_size_limits():
    from solune_subtitles_assrt import AssrtProvider
    from solune_subtitles_assrt import normalize_search as assrt_normalize
    from solune_subtitles_opensubtitles import OpenSubtitlesProvider
    from solune_subtitles_opensubtitles import normalize_search as os_normalize

    os_calls: list[dict[str, Any]] = []

    def os_handler(method, url, kwargs):
        if url.endswith("/subtitles"):
            os_calls.append(kwargs)
            return FakeResponse(
                {
                    "data": [
                        {
                            "id": "1",
                            "attributes": {
                                "language": "zh-cn",
                                "release": "Show.S01E02",
                                "download_count": "42",
                                "feature_details": {"title": "某剧"},
                                "files": [
                                    {"file_id": 11, "file_name": "show.e02.zh.srt"},
                                    {"file_id": 12, "file_name": "show.e02.zh.ass"},
                                ],
                            },
                        }
                    ]
                }
            )
        if url.endswith("/download"):
            return FakeResponse({"link": "https://dl.opensubtitles.test/sub.srt", "file_name": "dl.srt"})
        if url == "https://dl.opensubtitles.test/sub.srt":
            return FakeResponse(None, content=b"1\n00:00:00,000 --> 00:00:01,000\n\xd6\xd0\xce\xc4\n")
        return FakeResponse(None, status_code=404)

    os_ctx = CaptureCtx({"enabled": True, "api_key": "key"}, os_handler)
    provider = OpenSubtitlesProvider(os_ctx)
    results = asyncio.run(
        provider.search(
            {
                "title": "某剧",
                "episodeNumber": 2,
                "seasonNumber": 1,
                "imdbId": "tt0012345",
                "tmdbId": "678",
                "language": "zh-Hans",
            }
        )
    )
    assert [entry["id"] for entry in results] == ["11", "12"]
    assert results[1]["format"] == "ass"
    params = os_calls[0]["params"]
    assert params["languages"] == "zh-cn"
    assert params["parent_imdb_id"] == "12345" and "query" not in params
    assert params["type"] == "episode" and params["episode_number"] == 2
    assert params["season_number"] == 1

    downloaded = asyncio.run(provider.download("11", {"file_id": 11, "language": "zh-cn"}))
    assert downloaded["content"] == b"1\n00:00:00,000 --> 00:00:01,000\n\xd6\xd0\xce\xc4\n"
    assert downloaded["filename"] == "dl.srt"

    movie_calls: list[dict[str, Any]] = []
    movie_provider = OpenSubtitlesProvider(
        CaptureCtx(
            {"enabled": True, "api_key": "key"},
            lambda m, u, k: movie_calls.append(k) or FakeResponse({"data": []}),
        )
    )
    asyncio.run(movie_provider.search({"title": "电影", "imdbId": "tt123", "year": 2020}))
    assert movie_calls[0]["params"]["imdb_id"] == "123"
    asyncio.run(movie_provider.search({"title": "电影", "query": "片名", "year": 2020}))
    assert movie_calls[1]["params"]["query"] == "片名" and movie_calls[1]["params"]["year"] == 2020

    huge_os = OpenSubtitlesProvider(
        CaptureCtx(
            {"enabled": True, "api_key": "key"},
            lambda m, u, k: (
                FakeResponse({"link": "/sub.srt", "file_name": "x.srt"})
                if u.endswith("/download")
                else FakeResponse(None, content=b"x" * (2 * 1024 * 1024 + 1))
            ),
        )
    )
    with pytest.raises(RuntimeError, match="2 MiB"):
        asyncio.run(huge_os.download("1", {}))

    assert os_normalize({"data": []}, {}) == []

    normalized_ass = assrt_normalize(
        {
            "sub": {
                "subs": [
                    {
                        "id": 9,
                        "native_name": "字幕",
                        "lang": {"lang": "zh-cn", "langlist": "zh-cn,en"},
                        "filelist": [{"f": "sub.ass"}],
                    }
                ]
            }
        },
        {},
    )
    assert normalized_ass[0]["format"] == "ass"

    assrt_state: list[dict[str, Any]] = []

    def assrt_handler(method, url, kwargs):
        if url.endswith("/sub/search"):
            assrt_state.append(kwargs)
            return FakeResponse({"sub": {"subs": [{"id": 9, "native_name": "字幕"}]}})
        if url.endswith("/sub/detail"):
            return FakeResponse(
                {
                    "sub": {
                        "subs": [{"id": 9, "filelist": [{"url": "https://assrt.test/a.ass", "f": "a.ass"}]}]
                    }
                }
            )
        if url == "https://assrt.test/a.ass":
            return FakeResponse(None, content=b"[Script Info]\n")
        return FakeResponse(None, status_code=404)

    assrt = AssrtProvider(CaptureCtx({"enabled": True, "token": "t"}, assrt_handler))
    asyncio.run(assrt.search({"title": "三体"}))
    assert assrt_state[0]["params"]["cnt"] == 15 and assrt_state[0]["params"]["filelist"] == 1
    downloaded_ass = asyncio.run(assrt.download("9", {"id": 9, "language": "zh"}))
    assert downloaded_ass["filename"] == "a.ass" and downloaded_ass["content"].startswith(b"[Script Info]")

    huge_ass = AssrtProvider(
        CaptureCtx(
            {"enabled": True, "token": "t"},
            lambda m, u, k: (
                FakeResponse(
                    {
                        "sub": {
                            "subs": [
                                {"id": 9, "filelist": [{"url": "https://assrt.test/big.srt", "f": "b.srt"}]}
                            ]
                        }
                    }
                )
                if u.endswith("/sub/detail")
                else FakeResponse(None, content=b"x" * (2 * 1024 * 1024 + 1))
            ),
        )
    )
    with pytest.raises(RuntimeError, match="2 MiB"):
        asyncio.run(huge_ass.download("9", {}))


# --------------------------------------------------------------------------- #
# Kernel / SDK support fixes surfaced by official plugins
# --------------------------------------------------------------------------- #


def test_guarded_http_scheme_and_redirect_header_stripping():
    from solune.plugins.runtime import GuardedHttp

    client = GuardedHttp("demo.plugin", ["api.example.com", "cdn.example.com"])
    assert client.is_allowed("https://api.example.com/v1") is True
    assert client.is_allowed("ftp://api.example.com/v1") is False

    async def run():
        with pytest.raises(PermissionError):
            await client.get("ftp://api.example.com/v1")
        await client.aclose()

    asyncio.run(run())


def test_metadata_query_library_kind_and_long_cache_keys(admin_client, movie_library):
    tc = admin_client
    ctx = tc.app.state.ctx
    item_id = movie_library["item"]["id"]

    async def run():
        from solune.models import MediaItem

        async with ctx.sessionmaker() as session:
            item = await session.get(MediaItem, item_id)
            assert item is not None
            query = await ctx.metadata._build_query(session, item)
            assert query.library_kind == "movie"
            prefix = "k" * 260
            await ctx.metadata.cache_set(session, prefix + "a", "test", {"v": 1})
            await ctx.metadata.cache_set(session, prefix + "b", "test", {"v": 2})
            await session.commit()
            assert await ctx.metadata.cache_get(session, prefix + "a") == {"v": 1}
            assert await ctx.metadata.cache_get(session, prefix + "b") == {"v": 2}

    tc.portal.call(run)


def test_extra_local_storage_can_be_deleted_and_disabled_remote_is_rejected(admin_client):
    tc = admin_client
    created = tc.post(
        "/api/v1/admin/storages",
        json={"pluginId": "local", "name": "第二本地", "config": {}, "enabled": True},
    )
    assert created.status_code == 200, created.text
    storage = created.json()["storage"]
    assert storage["builtin"] is False
    deleted = tc.delete(f"/api/v1/admin/storages/{storage['id']}")
    assert deleted.status_code == 200
    assert tc.delete("/api/v1/admin/storages/local").status_code == 422

    remote = tc.post(
        "/api/v1/admin/storages",
        json={"pluginId": "storage.webdav", "name": "临时 WebDAV", "config": {"url": "https://dav.test"}},
    )
    assert remote.status_code == 200
    remote_id = remote.json()["storage"]["id"]
    assert tc.patch(f"/api/v1/admin/storages/{remote_id}", json={"enabled": False}).status_code == 200
    from conftest import make_video

    root = tc.tmp_path / "disabled-target"  # type: ignore[attr-defined]
    make_video(root / "movie.mp4", duration=1.0)
    rejected = tc.post(
        "/api/v1/admin/libraries",
        json={"name": "停用存储库", "kind": "movie", "paths": [{"rootPath": "/ok", "storageId": remote_id}]},
    )
    assert rejected.status_code == 422 and "停用" in rejected.json()["error"]["message"]


def test_danmaku_cache_invalidates_when_provider_instance_changes():
    from solune.danmaku import DanmakuService
    from solune.models import MediaItem
    from solune.plugins.registry import Registration

    class Provider:
        async def fetch_comments(self, context):
            return [{"time": 1.0, "text": context["title"]}]

    registration = Registration(point="danmaku.provider", name="same", impl=Provider(), plugin_id="test.d")
    registry = SimpleNamespace(list=lambda point: [registration] if point == "danmaku.provider" else [])
    service = DanmakuService(SimpleNamespace(registry=registry))
    item = MediaItem(id="v013-danmaku", kind="movie", title="同名")

    async def run():
        first = await service.fetch(None, item)
        second = await service.fetch(None, item)
        assert first["cached"] is False and second["cached"] is True
        registration.impl = Provider()
        third = await service.fetch(None, item)
        assert third["cached"] is False

    asyncio.run(run())


def test_scanner_changed_file_refresh_preserves_external_subtitles(admin_client, movie_library):
    from conftest import make_video, wait_job

    from solune.models import MediaStream

    tc = admin_client
    ctx = tc.app.state.ctx
    item = movie_library["item"]
    file_id = item["files"][0]["id"]

    async def seed() -> None:
        async with ctx.sessionmaker() as session:
            session.add(
                MediaStream(
                    id="v013-external-sub",
                    file_id=file_id,
                    idx=9,
                    kind="subtitle",
                    codec="srt",
                    language="zh",
                    title="外挂字幕",
                    is_external=True,
                    path="测试电影.2024.1080p.zh.srt",
                    format="srt",
                )
            )
            await session.commit()

    tc.portal.call(seed)
    make_video(movie_library["folder"] / "测试电影.2024.1080p.mp4", duration=2.5)
    scan = tc.post(f"/api/v1/admin/libraries/{movie_library['library']['id']}/scan", json={}).json()
    job = wait_job(tc, scan["jobId"])
    assert job["status"] == "succeeded"

    async def still_present() -> bool:
        async with ctx.sessionmaker() as session:
            return await session.get(MediaStream, "v013-external-sub") is not None

    assert tc.portal.call(still_present) is True


def test_malformed_ass_timing_skips_cue_and_finite_comment_times():
    from solune.danmaku import normalize_comment
    from solune.subtitles import ass_to_vtt

    ass = """[Events]
Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,正常
Dialogue: 0,bad,0:00:03.00,Default,,0,0,0,,损坏
Dialogue: 0,0:00:05.00,0:00:04.00,Default,,0,0,0,,倒序
"""
    vtt = ass_to_vtt(ass)
    assert "正常" in vtt and "损坏" not in vtt and "倒序" not in vtt
    assert normalize_comment({"time": float("nan"), "text": "坏弹幕"}) is None
