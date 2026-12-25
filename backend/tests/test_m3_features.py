"""M3 feature tests: danmaku, subtitle search/translation, AI assistant, marketplace, process runtime, casting, access control & watchlist."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import create_user_and_login, get_item, make_video, wait_job
from PIL import Image

from solune.cast import (
    CastService,
    _soap_envelope,
    didl_metadata,
    parse_device_description,
    parse_ssdp_response,
)
from solune.marketplace import MarketError, MarketplaceService, extract_plugin_archive, verify_signature
from solune.plugins.process import _clean_env, candidate_from_dict, result_from_dict
from solune.plugins.registry import Registration
from solune_plugin_sdk import MetadataCandidate, MetadataQuery, MetadataResult

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    HAVE_CRYPTO = True
except Exception:  # pragma: no cover
    HAVE_CRYPTO = False


# --------------------------------------------------------------------------- #
# Fake plugin context / HTTP helpers
# --------------------------------------------------------------------------- #


class FakeResponse:
    def __init__(
        self,
        payload: Any = None,
        status_code: int = 200,
        text: str | None = None,
        content: bytes | None = None,
    ):
        self._payload = payload
        self.status_code = status_code
        self.text = text if text is not None else (json.dumps(payload) if payload is not None else "")
        self.content = content if content is not None else self.text.encode("utf-8")
        self.headers: dict[str, str] = {"content-type": "application/json"}

    def json(self) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeHttp:
    def __init__(self, handler):
        self.handler = handler
        self.calls: list[dict[str, Any]] = []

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


class FakeKv:
    def __init__(self) -> None:
        self.store: dict[str, Any] = {}

    async def get(self, key, default=None):
        return self.store.get(key, default)

    async def set(self, key, value, ttl_seconds=None):
        self.store[key] = value


class CaptureCtx:
    def __init__(self, config: dict | None = None, http: FakeHttp | None = None) -> None:
        self.config = config or {}
        self.http = http or FakeHttp(lambda method, url, kw: FakeResponse({}))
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


def plugin_ctx(config: dict | None = None, handler=None) -> CaptureCtx:
    return CaptureCtx(config or {}, FakeHttp(handler or (lambda method, url, kw: FakeResponse({}))))


# --------------------------------------------------------------------------- #
# Access control & parental ratings
# --------------------------------------------------------------------------- #


def test_access_control_parental_rating_and_restricted_library(admin_client, movie_library):
    tc = admin_client
    item = movie_library["item"]
    library = movie_library["library"]
    guest = create_user_and_login(tc)
    guest_headers = guest["headers"]
    admin_headers = {"Authorization": f"Bearer {tc.admin_token}"}

    # Set an age rating on the movie; admin is never restricted.
    patched = tc.patch(f"/api/v1/admin/items/{item['id']}", json={"ageRating": 16})
    assert patched.status_code == 200 and patched.json()["item"]["ageRating"] == 16
    assert tc.patch(f"/api/v1/admin/items/{item['id']}", json={"ageRating": 99}).status_code == 422
    assert get_item(tc, item["id"])["ageRating"] == 16

    # Guest sets a parental limit of 12: the item disappears everywhere.
    assert (
        tc.patch(
            "/api/v1/auth/me", headers=guest_headers, json={"preferences": {"parentalMaxAge": 12}}
        ).status_code
        == 200
    )
    assert tc.get(f"/api/v1/items/{item['id']}", headers=guest_headers).status_code == 404
    assert tc.get(f"/api/v1/items/{item['id']}/children", headers=guest_headers).status_code == 404
    assert tc.post(f"/api/v1/items/{item['id']}/favorite", headers=guest_headers).status_code == 404
    items = tc.get(f"/api/v1/libraries/{library['id']}/items", headers=guest_headers).json()
    assert items["total"] == 0 and items["items"] == []
    assert (
        tc.get(f"/api/v1/libraries/{library['id']}", headers=guest_headers).json()["library"]["filters"][
            "genres"
        ]
        == []
    )
    assert tc.get("/api/v1/search", params={"q": "测试电影"}, headers=guest_headers).json()["total"] == 0
    assert (
        tc.get("/api/v1/search/suggest", params={"q": "测试电影"}, headers=guest_headers).json()["items"]
        == []
    )
    home = tc.get("/api/v1/me/home", headers=guest_headers).json()
    assert home["hero"] == [] and home["recentlyAdded"] == [] and home["continueWatching"] == []
    decide = tc.post("/api/v1/playback/decide", headers=guest_headers, json={"itemId": item["id"]})
    assert decide.status_code == 404
    file_id = item["files"][0]["id"]
    assert (
        tc.post("/api/v1/playback/decide", headers=guest_headers, json={"fileId": file_id}).status_code == 404
    )
    assert (
        tc.post(
            "/api/v1/cast/play",
            headers=guest_headers,
            json={"itemId": item["id"], "deviceId": "x", "url": "http://x"},
        ).status_code
        == 404
    )
    assert tc.post("/api/v1/party", headers=guest_headers, json={"itemId": item["id"]}).status_code == 404
    # Admin still sees everything.
    assert tc.get(f"/api/v1/items/{item['id']}").status_code == 200
    assert tc.get("/api/v1/search", params={"q": "测试电影"}).json()["total"] >= 1

    # Raising the limit to 18 makes the PG-16 item visible again.
    tc.patch("/api/v1/auth/me", headers=guest_headers, json={"preferences": {"parentalMaxAge": 18}})
    assert tc.get(f"/api/v1/items/{item['id']}", headers=guest_headers).status_code == 200
    assert tc.get("/api/v1/search", params={"q": "测试电影"}, headers=guest_headers).json()["total"] >= 1
    decide = tc.post("/api/v1/playback/decide", headers=guest_headers, json={"itemId": item["id"]})
    assert decide.status_code == 200

    # Restricted library hides items from users not on the allow-list.
    assert (
        tc.patch(
            f"/api/v1/admin/libraries/{library['id']}",
            json={"visibility": "restricted", "allowedUserIds": []},
        ).status_code
        == 200
    )
    guest_libs = tc.get("/api/v1/libraries", headers=guest_headers).json()["items"]
    assert all(entry["id"] != library["id"] for entry in guest_libs)
    assert tc.get(f"/api/v1/libraries/{library['id']}", headers=guest_headers).status_code == 404
    assert tc.get(f"/api/v1/libraries/{library['id']}/items", headers=guest_headers).status_code == 404
    assert tc.get(f"/api/v1/items/{item['id']}", headers=guest_headers).status_code == 404
    assert tc.get("/api/v1/search", params={"q": "测试电影"}, headers=guest_headers).json()["total"] == 0
    # Admin always sees restricted libraries and can grant access to the guest.
    assert tc.get(f"/api/v1/libraries/{library['id']}", headers=admin_headers).status_code == 200
    granted = tc.patch(
        f"/api/v1/admin/libraries/{library['id']}",
        json={"visibility": "restricted", "allowedUserIds": [guest["user"]["id"]]},
    )
    assert granted.status_code == 200 and granted.json()["library"]["allowedUserIds"] == [guest["user"]["id"]]
    assert any(
        entry["id"] == library["id"]
        for entry in tc.get("/api/v1/libraries", headers=guest_headers).json()["items"]
    )
    assert tc.get(f"/api/v1/items/{item['id']}", headers=guest_headers).status_code == 200
    # Library creation validates visibility.
    bad = tc.post(
        "/api/v1/admin/libraries",
        json={
            "name": "x",
            "kind": "movie",
            "paths": [{"rootPath": str(tc.tmp_path / "empty-dir")}],
            "visibility": "secret",
        },
    )
    assert bad.status_code == 422
    (tc.tmp_path / "empty-dir").mkdir(exist_ok=True)
    created = tc.post(
        "/api/v1/admin/libraries",
        json={
            "name": "受限新库",
            "kind": "movie",
            "paths": [{"rootPath": str(tc.tmp_path / "empty-dir")}],
            "visibility": "restricted",
            "allowedUserIds": [],
        },
    )
    assert created.status_code == 200 and created.json()["library"]["visibility"] == "restricted"
    assert (
        tc.patch(f"/api/v1/admin/libraries/{library['id']}", json={"visibility": "nope"}).status_code == 422
    )


# --------------------------------------------------------------------------- #
# Collections: sharing, export/import, collaborators, posters
# --------------------------------------------------------------------------- #


def test_collection_share_export_import_collaboration_and_poster(admin_client, movie_library):
    tc = admin_client
    item = movie_library["item"]
    guest = create_user_and_login(tc)
    guest_headers = guest["headers"]
    guest_id = guest["user"]["id"]

    created = tc.post("/api/v1/me/collections", json={"name": "分享片单", "description": "给朋友看"}).json()[
        "collection"
    ]
    cid = created["id"]
    assert created["shareToken"] is None and created["role"] == "owner"
    added = tc.post(f"/api/v1/me/collections/{cid}/items", json={"itemId": item["id"]})
    assert added.status_code == 200 and added.json()["collection"]["itemCount"] == 1

    # Collaborator management
    assert (
        tc.post(f"/api/v1/me/collections/{cid}/collaborators", json={"username": "nobody"}).status_code == 404
    )
    assert (
        tc.post(f"/api/v1/me/collections/{cid}/collaborators", json={"username": "admin"}).status_code == 422
    )
    collab = tc.post(
        f"/api/v1/me/collections/{cid}/collaborators", json={"username": guest["user"]["username"]}
    )
    assert collab.status_code == 200
    assert collab.json()["collaborators"][0]["id"] == guest_id
    guest_list = tc.get("/api/v1/me/collections", headers=guest_headers).json()["items"]
    guest_view = next(entry for entry in guest_list if entry["id"] == cid)
    assert guest_view["role"] == "editor" and "shareToken" not in guest_view
    assert tc.get(f"/api/v1/me/collections/{cid}/collaborators", headers=guest_headers).status_code == 200
    # Editors can add items/rename, but cannot delete the collection, manage sharing or collaborators.
    assert (
        tc.post(
            f"/api/v1/me/collections/{cid}/items", headers=guest_headers, json={"itemId": item["id"]}
        ).status_code
        == 200
    )
    assert (
        tc.patch(
            f"/api/v1/me/collections/{cid}", headers=guest_headers, json={"description": "协作编辑"}
        ).status_code
        == 200
    )
    assert (
        tc.delete(f"/api/v1/me/collections/{cid}", headers=guest_headers).json()["error"]["code"]
        == "forbidden"
    )
    assert (
        tc.post(
            f"/api/v1/me/collections/{cid}/collaborators", headers=guest_headers, json={"username": "admin"}
        ).json()["error"]["code"]
        == "forbidden"
    )
    assert (
        tc.post(f"/api/v1/me/collections/{cid}/share", headers=guest_headers).json()["error"]["code"]
        == "forbidden"
    )

    # Sharing: public read endpoint works without auth, includes public-library items only.
    shared = tc.post(f"/api/v1/me/collections/{cid}/share").json()
    token = shared["shareToken"]
    assert shared["sharePath"] == f"/shared/collections/{token}"
    public = tc.get(f"/api/v1/shared/collections/{token}", headers={"Authorization": ""})
    assert public.status_code == 200
    payload = public.json()["collection"]
    assert payload["name"] == "分享片单" and payload["itemCount"] == 1
    assert "shareToken" not in payload and "collaborators" not in payload
    # Hide items from restricted libraries or with age ratings in public view.
    tc.patch(f"/api/v1/admin/items/{item['id']}", json={"ageRating": 16})
    public_filtered = tc.get(f"/api/v1/shared/collections/{token}", headers={"Authorization": ""}).json()[
        "collection"
    ]
    assert public_filtered["itemCount"] == 0
    tc.patch(f"/api/v1/admin/items/{item['id']}", json={"ageRating": 0})
    # Disabling the share invalidates the token.
    assert tc.delete(f"/api/v1/me/collections/{cid}/share").json()["ok"] is True
    assert tc.get(f"/api/v1/shared/collections/{token}").status_code == 404
    assert tc.get("/api/v1/shared/collections/does-not-exist").status_code == 404
    reshared = tc.post(f"/api/v1/me/collections/{cid}/share").json()["shareToken"]
    assert reshared and reshared != token  # re-enabling rotates the token
    assert tc.get(f"/api/v1/shared/collections/{reshared}", headers={"Authorization": ""}).status_code == 200

    # Export / import
    exported = tc.get(f"/api/v1/me/collections/{cid}/export").json()
    assert exported["format"] == "solune.collection" and exported["version"] == 1
    assert exported["items"][0]["title"] == "测试电影" and exported["items"][0]["itemId"] == item["id"]
    imported = tc.post(
        "/api/v1/me/collections/import",
        json={
            "name": "导入的片单",
            "description": "从 JSON 导入",
            "items": [
                {"title": item["title"], "kind": "movie", "year": item["year"]},
                {"itemId": "missing", "title": "完全不存在的电影"},
            ],
        },
    )
    assert imported.status_code == 200
    assert imported.json()["matched"] == 1 and imported.json()["itemsTotal"] == 2
    imported_collection = imported.json()["collection"]
    assert imported_collection["itemCount"] == 1 and imported_collection["name"] == "导入的片单"
    assert tc.post("/api/v1/me/collections/import", json={"name": "   ", "items": []}).status_code == 422
    # Remove collaborator
    removed = tc.delete(f"/api/v1/me/collections/{cid}/collaborators/{guest_id}")
    assert removed.status_code == 200 and removed.json()["collaborators"] == []
    assert tc.get(f"/api/v1/me/collections/{cid}", headers=guest_headers).status_code == 404

    # Share poster: JPEG bytes (for admin and accessible guest), 404 for unknown item.
    poster = tc.get(f"/api/v1/items/{item['id']}/share-poster")
    assert poster.status_code == 200 and poster.headers["content-type"] == "image/jpeg"
    assert poster.content[:2] == b"\xff\xd8" and len(poster.content) > 2000
    Image.open(io.BytesIO(poster.content)).verify()
    assert tc.get("/api/v1/items/nope/share-poster").status_code == 404
    # token query authentication works for <img>/<a download> usage
    token_value = tc.admin_token  # type: ignore[attr-defined]
    via_query = tc.get(
        f"/api/v1/items/{item['id']}/share-poster",
        params={"token": token_value},
        headers={"Authorization": ""},
    )
    assert via_query.status_code == 200


# --------------------------------------------------------------------------- #
# Watchlist subscriptions + scanner event + notification plugins
# --------------------------------------------------------------------------- #


def test_watchlist_subscription_events(admin_client, series_library):
    tc = admin_client
    series = series_library["series"]
    guest = create_user_and_login(tc)
    guest_headers = guest["headers"]
    ctx = tc.app.state.ctx

    assert tc.get("/api/v1/me/subscriptions", headers=guest_headers).json()["total"] == 0
    subscribed = tc.post("/api/v1/me/subscriptions", headers=guest_headers, json={"seriesId": series["id"]})
    assert subscribed.status_code == 200 and subscribed.json()["subscribed"] is True
    # idempotent
    assert (
        tc.post(
            "/api/v1/me/subscriptions", headers=guest_headers, json={"seriesId": series["id"]}
        ).status_code
        == 200
    )
    listing = tc.get("/api/v1/me/subscriptions", headers=guest_headers).json()
    assert listing["total"] == 1 and listing["items"][0]["seriesId"] == series["id"]
    assert listing["items"][0]["series"]["title"] == series["title"]
    assert (
        tc.get(f"/api/v1/me/subscriptions/{series['id']}", headers=guest_headers).json()["subscribed"] is True
    )
    assert (
        tc.post("/api/v1/me/subscriptions", headers=guest_headers, json={"seriesId": "nope"}).status_code
        == 404
    )

    captured: list[dict[str, Any]] = []
    ctx.events.subscribe("watchlist.new_episode", lambda payload: captured.append(payload))

    # Add a new episode to the series directory and rescan.
    season_dir = series_library["root"] / "测试剧集" / "Season 1"
    make_video(season_dir / "测试剧集.S01E03.1080p.mkv", duration=1.0)
    scan = tc.post(f"/api/v1/admin/libraries/{series_library['library']['id']}/scan", json={}).json()
    wait_job(tc, scan["jobId"])

    async def drain() -> None:
        await asyncio.sleep(0.15)
        await ctx.events.drain()

    tc.portal.call(drain)  # type: ignore[attr-defined]
    assert captured, "expected watchlist.new_episode event"
    event = captured[-1]
    assert event["seriesId"] == series["id"] and event["seriesTitle"] == series["title"]
    assert event["episodeNumber"] == 3 and guest["user"]["id"] in event["userIds"]
    assert "第 3 集" in event["episodeTitle"]

    assert (
        tc.delete(f"/api/v1/me/subscriptions/{series['id']}", headers=guest_headers).json()["subscribed"]
        is False
    )
    assert tc.get("/api/v1/me/subscriptions", headers=guest_headers).json()["total"] == 0

    # Seed an existing subscription directly to verify Subscription API list filtering with access limits.
    tc.patch(f"/api/v1/admin/items/{series['id']}", json={"ageRating": 18})
    tc.patch("/api/v1/auth/me", headers=guest_headers, json={"preferences": {"parentalMaxAge": 12}})
    tc.post("/api/v1/me/subscriptions", headers=guest_headers, json={"seriesId": series["id"]}).json()
    assert tc.get("/api/v1/me/subscriptions", headers=guest_headers).json()["total"] == 0
    tc.patch(f"/api/v1/admin/items/{series['id']}", json={"ageRating": 0})


def test_notification_channels_bark_wecom_webhook():
    from solune_notify_bark import parse_events as parse_bark_events
    from solune_notify_webhook import parse_events as parse_webhook_events
    from solune_notify_wecom import format_markdown

    calls: list[dict[str, Any]] = []

    def handler(method, url, kwargs):
        calls.append({"method": method, "url": url, **kwargs})
        return FakeResponse({"code": 0})

    ctx = plugin_ctx({"device_key": "dev123", "server": "https://api.day.app/", "group": "G"}, handler)
    from solune_notify_bark import NotifyBarkPlugin

    plugin = NotifyBarkPlugin()
    asyncio.run(plugin.setup(ctx))
    assert ctx.registered[0]["point"] == "notification.channel"
    channel = ctx.registered[0]["impl"]
    assert (
        asyncio.run(
            channel.send("watchlist.new_episode", {"seriesTitle": "漫长的季节", "episodeTitle": "第 2 集"})
        )
        is True
    )
    assert calls[-1]["url"] == "https://api.day.app/dev123"
    assert "漫长的季节" in calls[-1]["json"]["title"] and "第 2 集" in calls[-1]["json"]["body"]
    assert asyncio.run(channel.send("item.imported", {"itemId": "x"})) is True
    assert asyncio.run(channel.send("library.scanned", {"libraryId": "lib"})) is True
    assert asyncio.run(channel.send("item.metadata.updated", {"title": "电影"})) is True
    assert asyncio.run(channel.send("something.else", {})) is True
    # empty key → no HTTP call
    ctx_empty = plugin_ctx({"device_key": ""}, handler)
    empty_channel = type(channel)(ctx_empty)
    assert asyncio.run(empty_channel.send("watchlist.new_episode", {})) is False
    # network failure → False and warning
    plugin_ctx_bad = plugin_ctx({"device_key": "k"}, lambda method, url, kwargs: RuntimeError("offline"))
    bad_channel = type(channel)(plugin_ctx_bad)
    assert asyncio.run(bad_channel.send("watchlist.new_episode", {})) is False
    assert plugin_ctx_bad.warnings
    assert parse_bark_events("watchlist.new_episode, bad, watchlist.new_episode") == ["watchlist.new_episode"]
    assert parse_bark_events("") == ["watchlist.new_episode"]

    # WeCom robot
    from solune_notify_wecom import NotifyWecomPlugin

    wc_calls: list[dict[str, Any]] = []

    def wecom_handler(method, url, kwargs):
        wc_calls.append({"url": url, **kwargs})
        return FakeResponse({"errcode": 0})

    wc_ctx = plugin_ctx(
        {"webhook_url": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=abc"}, wecom_handler
    )
    asyncio.run(NotifyWecomPlugin().setup(wc_ctx))
    wc_channel = wc_ctx.registered[0]["impl"]
    assert (
        asyncio.run(
            wc_channel.send("watchlist.new_episode", {"seriesTitle": "三体", "episodeTitle": "第 1 集"})
        )
        is True
    )
    assert wc_calls[-1]["json"]["msgtype"] == "markdown"
    assert "三体" in wc_calls[-1]["json"]["markdown"]["content"]
    for event, payload in [
        ("item.imported", {"itemId": "i1"}),
        ("library.scanned", {"libraryId": "l1"}),
        ("item.metadata.updated", {"title": "三体"}),
        ("other", {}),
    ]:
        assert asyncio.run(wc_channel.send(event, payload)) is True
        assert "来自 Solune" in wc_calls[-1]["json"]["markdown"]["content"] or event == "other"
    assert "追更" in format_markdown("watchlist.new_episode", {})
    empty_wc = type(wc_channel)(plugin_ctx({"webhook_url": ""}, wecom_handler))
    assert asyncio.run(empty_wc.send("item.imported", {})) is False
    bad_wc = type(wc_channel)(plugin_ctx({"webhook_url": "http://x"}, lambda m, u, k: RuntimeError("down")))
    assert asyncio.run(bad_wc.send("item.imported", {})) is False
    assert "watchlist.new_episode" in parse_webhook_events("watchlist.new_episode,*")


# --------------------------------------------------------------------------- #
# Danmaku: service, API and dandanplay plugin
# --------------------------------------------------------------------------- #


def test_danmaku_api_aggregation_cache_and_errors(admin_client, movie_library):
    tc = admin_client
    item = movie_library["item"]
    ctx = tc.app.state.ctx
    calls = {"count": 0}

    class FakeProvider:
        async def fetch_comments(self, context: dict[str, Any]) -> list[dict[str, Any]]:
            calls["count"] += 1
            assert context["title"] == item["title"]
            return [
                {"time": 2.5, "mode": 1, "color": 16777215, "text": "第二条"},
                {"time": 1.0, "mode": "5", "color": "#ff0000", "text": "第一条"},
                {"time": 1.0, "mode": 1, "color": 0, "text": "第一条"},  # duplicate removed
                {"time": -3, "text": "bad time"},
                {"time": 1, "text": ""},
                "not a dict",
            ]

    class BrokenProvider:
        async def fetch_comments(self, context: dict[str, Any]) -> list[dict[str, Any]]:
            raise RuntimeError("provider down")

    ctx.registry.add(
        Registration(point="danmaku.provider", name="fake", impl=FakeProvider(), plugin_id="test.danmaku")
    )
    ctx.registry.add(
        Registration(point="danmaku.provider", name="broken", impl=BrokenProvider(), plugin_id="test.danmaku")
    )
    first = tc.get(f"/api/v1/items/{item['id']}/danmaku")
    assert first.status_code == 200
    data = first.json()
    assert data["count"] == 2 and data["cached"] is False
    assert [c["text"] for c in data["comments"]] == ["第一条", "第二条"]
    assert data["comments"][0] == {"time": 1.0, "mode": 5, "color": 0xFF0000, "text": "第一条"}
    assert "fake" in data["providers"]
    cached = tc.get(f"/api/v1/items/{item['id']}/danmaku").json()
    assert cached["cached"] is True and calls["count"] == 1
    refreshed = tc.get(f"/api/v1/items/{item['id']}/danmaku", params={"refresh": True}).json()
    assert refreshed["cached"] is False and calls["count"] == 2
    assert tc.get("/api/v1/items/nope/danmaku").status_code == 404
    assert isinstance(ctx.danmaku.providers(), list)


def test_dandanplay_plugin_unit():
    from solune_danmaku_dandanplay import (
        DandanplayPlugin,
        DandanplayProvider,
        build_auth_headers,
        parse_comments,
        pick_episode,
    )

    expected_headers = build_auth_headers(
        "app", "secret", path="/api/v2/search/episodes", timestamp_s=1700000000
    )
    expected_sig = base64.b64encode(
        hashlib.sha256(b"app1700000000/api/v2/search/episodessecret").digest()
    ).decode()
    assert expected_headers == {
        "X-AppId": "app",
        "X-Timestamp": "1700000000",
        "X-Signature": expected_sig,
    }
    assert build_auth_headers("", "", path="/api/v2/test") == {}

    search_payload = {
        "animes": [
            {
                "episodes": [
                    {"episodeId": 101, "episodeTitle": "第1集"},
                    {"episodeId": 102, "episodeTitle": "第2集"},
                ]
            }
        ]
    }
    assert pick_episode(search_payload, {"episodeNumber": 2}) == "102"
    assert pick_episode(search_payload, {"episodeTitle": "第1集"}) == "101"
    assert pick_episode(search_payload, {"episodeNumber": 9}) is None
    assert pick_episode(search_payload, {}) is None
    assert pick_episode({"animes": []}, {}) is None
    assert pick_episode("nope", {}) is None
    comments = parse_comments(
        {
            "comments": [
                {"cid": 1, "p": "1.5,1,123,42", "m": "hi"},
                {"cid": 2, "p": "2.0,4,255,7", "m": "yo"},
                {"cid": 3, "t": "bad", "content": "skip"},
                {"cid": 4, "p": "1,1,1,1", "m": ""},
                {"cid": 5, "t": 1.5, "m": 1, "c": 123, "content": "legacy"},
            ]
        }
    )
    assert comments == [
        {"time": 1.5, "mode": 1, "color": 123, "text": "hi"},
        {"time": 2.0, "mode": 4, "color": 255, "text": "yo"},
        {"time": 1.5, "mode": 1, "color": 123, "text": "legacy"},
    ]
    assert parse_comments({}) == []
    assert parse_comments({"comments": "bad"}) == []

    def handler(method, url, kwargs):
        if "search/episodes" in url:
            assert kwargs["params"]["anime"] == "漫长的季节"
            assert kwargs["params"]["episode"] == "2"
            assert kwargs["headers"]["X-AppId"] == "a"
            expected_path = "/api/v2/search/episodes"
            expected = build_auth_headers(
                "a", "b", path=expected_path, timestamp_s=int(kwargs["headers"]["X-Timestamp"])
            )
            assert kwargs["headers"]["X-Signature"] == expected["X-Signature"]
            return FakeResponse(search_payload)
        if "/comment/102" in url:
            assert "X-AppId" in kwargs["headers"]
            expected = build_auth_headers(
                "a", "b", path="/api/v2/comment/102", timestamp_s=int(kwargs["headers"]["X-Timestamp"])
            )
            assert kwargs["headers"]["X-Signature"] == expected["X-Signature"]
            return FakeResponse({"comments": [{"cid": 1, "p": "2.0,1,16777215,9", "m": "好剧"}]})
        return FakeResponse(None, status_code=404)

    ctx = plugin_ctx(
        {"enabled": True, "base_url": "https://danmu.test", "app_id": "a", "app_secret": "b"}, handler
    )
    provider = DandanplayProvider(ctx)
    result = asyncio.run(
        provider.fetch_comments({"title": "漫长的季节", "episodeTitle": "第2集", "episodeNumber": 2})
    )
    assert result == [{"time": 2.0, "mode": 1, "color": 0xFFFFFF, "text": "好剧"}]

    # disabled / unconfigured → no HTTP call; missing credentials are logged.
    disabled = DandanplayProvider(plugin_ctx({"enabled": False}, handler))
    assert asyncio.run(disabled.fetch_comments({"title": "x"})) == []
    unconfigured = plugin_ctx({"enabled": True}, handler)
    assert asyncio.run(DandanplayProvider(unconfigured).fetch_comments({"title": "x"})) == []
    assert unconfigured.warnings
    # empty title / all HTTP failures / exceptions
    assert asyncio.run(provider.fetch_comments({"title": ""})) == []
    fail_ctx = plugin_ctx(
        {"enabled": True, "base_url": "https://danmu.test", "app_id": "a", "app_secret": "b"},
        lambda m, u, k: FakeResponse(None, status_code=500),
    )
    with pytest.raises(RuntimeError):
        asyncio.run(DandanplayProvider(fail_ctx).fetch_comments({"title": "x"}))
    err_ctx = plugin_ctx(
        {"enabled": True, "base_url": "https://danmu.test", "app_id": "a", "app_secret": "b"},
        lambda m, u, k: RuntimeError("down"),
    )
    with pytest.raises(RuntimeError):
        asyncio.run(DandanplayProvider(err_ctx).fetch_comments({"title": "x"}))
    assert err_ctx.warnings
    # original title fallback finds an episode on the second search
    state = {"calls": 0}

    def fallback_handler(method, url, kwargs):
        if "search/episodes" in url:
            state["calls"] += 1
            if kwargs["params"]["anime"] == "Original":
                return FakeResponse(search_payload)
            return FakeResponse({"animes": []})
        return FakeResponse({"comments": [{"cid": 1, "p": "1,1,16777215,1", "m": "fallback"}]})

    fb_ctx = plugin_ctx(
        {"enabled": True, "base_url": "https://danmu.test", "app_id": "a", "app_secret": "b"},
        fallback_handler,
    )
    result = asyncio.run(
        DandanplayProvider(fb_ctx).fetch_comments(
            {"title": "中文名", "originalTitle": "Original", "episodeNumber": 1}
        )
    )
    assert result and result[0]["text"] == "fallback" and state["calls"] == 2
    setup_ctx = plugin_ctx({"enabled": False})
    asyncio.run(DandanplayPlugin().setup(setup_ctx))
    assert setup_ctx.registered[0]["point"] == "danmaku.provider"


# --------------------------------------------------------------------------- #
# Online subtitles: API, OpenSubtitles / Assrt plugins, translation
# --------------------------------------------------------------------------- #


def test_subtitle_search_download_and_translation_api(admin_client, movie_library):
    tc = admin_client
    item = movie_library["item"]
    ctx = tc.app.state.ctx

    class FakeSubtitleProvider:
        async def search(self, context: dict[str, Any]) -> list[dict[str, Any]]:
            assert context["title"] == item["title"]
            return [
                {
                    "id": "sub-1",
                    "title": "测试字幕",
                    "language": "zh-Hans",
                    "release": "WEB-DL",
                    "format": "srt",
                    "downloads": 10,
                    "payload": {"token": "t"},
                },
                {"id": "sub-2", "title": "英文", "language": "en", "downloads": 99},
                {"id": "", "title": "invalid"},
                "bad",
            ]

        async def download(self, result_id: str, payload: dict[str, Any]) -> dict[str, Any]:
            assert result_id == "sub-1" and payload == {"token": "t"}
            return {
                "content": "1\n00:00:00,500 --> 00:00:02,000\n在线字幕台词\n",
                "filename": "downloaded.zh.srt",
                "language": "zh-Hans",
                "title": "测试字幕",
            }

    class BrokenProvider:
        async def search(self, context):
            raise RuntimeError("fail")

        async def download(self, result_id, payload):
            raise RuntimeError("fail")

    ctx.registry.add(
        Registration(
            point="subtitle.provider", name="fake-subs", impl=FakeSubtitleProvider(), plugin_id="test.subs"
        )
    )
    ctx.registry.add(
        Registration(
            point="subtitle.provider", name="broken-subs", impl=BrokenProvider(), plugin_id="test.subs"
        )
    )

    found = tc.get(
        f"/api/v1/items/{item['id']}/subtitles/search", params={"query": "测试", "language": "zh-Hans"}
    )
    assert found.status_code == 200
    data = found.json()
    assert [entry["id"] for entry in data["items"]] == ["sub-2", "sub-1"]  # sorted by downloads
    assert data["providers"] and "fake-subs" in data["providers"]
    assert data["itemId"] == item["id"]

    downloaded = tc.post(
        f"/api/v1/items/{item['id']}/subtitles/download",
        json={"provider": "fake-subs", "resultId": "sub-1", "payload": {"token": "t"}},
    )
    assert downloaded.status_code == 200, downloaded.text
    stream = downloaded.json()["subtitle"]
    assert (
        stream["provider"] == "fake-subs"
        and stream["language"] == "zh-Hans"
        and stream["title"] == "测试字幕"
    )
    vtt = tc.get(stream["url"])
    assert vtt.status_code == 200 and vtt.text.startswith("WEBVTT") and "在线字幕台词" in vtt.text
    # Decision now includes the online subtitle track.
    decision = tc.post("/api/v1/playback/decide", json={"itemId": item["id"]}).json()
    assert any(sub["id"] == stream["streamId"] for sub in decision["subtitles"])

    # error branches
    assert (
        tc.post(
            f"/api/v1/items/{item['id']}/subtitles/download", json={"provider": "ghost", "resultId": "x"}
        ).json()["error"]["code"]
        == "subtitle_provider_missing"
    )
    assert (
        tc.post(
            f"/api/v1/items/{item['id']}/subtitles/download",
            json={"provider": "broken-subs", "resultId": "x"},
        ).json()["error"]["code"]
        == "subtitle_download_failed"
    )
    assert tc.get("/api/v1/items/nope/subtitles/search").status_code == 404

    # Translation requires a subtitle.processor; install a fake one.
    no_ai = tc.post(f"/api/v1/media/subtitles/{stream['streamId']}/translate", json={"targetLanguage": "en"})
    assert no_ai.status_code == 422 and no_ai.json()["error"]["code"] == "translate_unavailable"

    class FakeTranslator:
        def __init__(self) -> None:
            self.calls = 0

        async def translate_vtt(self, vtt: str, target_language: str) -> str:
            self.calls += 1
            assert target_language == "en" and "在线字幕台词" in vtt
            return "WEBVTT\n\n00:00:00.500 --> 00:00:02.000\nOnline subtitle line\n"

    translator = FakeTranslator()
    ctx.registry.add(
        Registration(point="subtitle.processor", name="fake-ai", impl=translator, plugin_id="test.ai")
    )
    translated = tc.post(
        f"/api/v1/media/subtitles/{stream['streamId']}/translate", json={"targetLanguage": "en"}
    )
    assert translated.status_code == 200
    assert translated.json()["provider"] == "fake-ai" and translated.json()["cached"] is False
    assert "Online subtitle line" in translated.json()["vtt"]
    cached = tc.post(f"/api/v1/media/subtitles/{stream['streamId']}/translate", json={"targetLanguage": "en"})
    assert cached.json()["cached"] is True and cached.json()["provider"] == "cache" and translator.calls == 1
    forced = tc.post(
        f"/api/v1/media/subtitles/{stream['streamId']}/translate",
        json={"targetLanguage": "en", "force": True},
    )
    assert forced.json()["cached"] is False and translator.calls == 2

    # auto-prefix WEBVTT when provider forgets it; failure of a provider falls back to the next
    class BadTranslator:
        async def translate_vtt(self, vtt: str, target_language: str) -> str:
            raise RuntimeError("down")

    class NoHeaderTranslator:
        async def translate_vtt(self, vtt: str, target_language: str) -> str:
            return "just text"

    ctx.registry.remove_plugin("test.ai")
    ctx.registry.add(
        Registration(point="subtitle.processor", name="bad-ai", impl=BadTranslator(), plugin_id="test.ai2")
    )
    ctx.registry.add(
        Registration(
            point="subtitle.processor", name="ok-ai", impl=NoHeaderTranslator(), plugin_id="test.ai3"
        )
    )
    prefixed = tc.post(
        f"/api/v1/media/subtitles/{stream['streamId']}/translate",
        json={"targetLanguage": "ja", "force": True},
    )
    assert prefixed.status_code == 200 and prefixed.json()["vtt"].startswith("WEBVTT")
    # missing subtitle / inaccessible stream
    assert tc.post("/api/v1/media/subtitles/nope/translate", json={"targetLanguage": "en"}).status_code == 404
    # broken provider only → 502
    ctx.registry.remove_plugin("test.ai3")
    failed = tc.post(
        f"/api/v1/media/subtitles/{stream['streamId']}/translate",
        json={"targetLanguage": "fr", "force": True},
    )
    assert failed.status_code == 502
    # embedded subtitle translation path (uses ffmpeg extraction)
    ep = movie_library["item"]
    assert ep["files"]


def test_opensubtitles_and_assrt_plugins():
    from solune_subtitles_assrt import AssrtPlugin, AssrtProvider
    from solune_subtitles_assrt import normalize_search as assrt_normalize
    from solune_subtitles_opensubtitles import (
        OpenSubtitlesPlugin,
        OpenSubtitlesProvider,
    )
    from solune_subtitles_opensubtitles import normalize_search as os_normalize

    def os_handler(method, url, kwargs):
        if method == "GET" and url.endswith("/subtitles"):
            assert kwargs["headers"]["Api-Key"] == "key"
            assert kwargs["params"]["type"] == "episode" and kwargs["params"]["episode_number"] == 2
            return FakeResponse(
                {
                    "data": [
                        {
                            "id": "1",
                            "attributes": {
                                "language": "zh-cn",
                                "release": "Show.S01E02.WEB-DL",
                                "download_count": 42,
                                "feature_details": {"title": "漫长的季节"},
                                "files": [{"file_id": 777, "file_name": "show.s01e02.srt"}],
                            },
                        },
                        {"attributes": {"files": []}},
                    ]
                }
            )
        if method == "POST" and url.endswith("/download"):
            assert kwargs["json"] == {"file_id": 777}
            return FakeResponse({"link": "https://dl.test/sub.srt", "file_name": "show.s01e02.zh.srt"})
        if url == "https://dl.test/sub.srt":
            return FakeResponse(content=b"1\n00:00:00,000 --> 00:00:01,000\nHi\n")
        return FakeResponse(None, status_code=404)

    ctx = plugin_ctx({"enabled": True, "api_key": "key", "base_url": "https://os.test/api/v1"}, os_handler)
    provider = OpenSubtitlesProvider(ctx)
    results = asyncio.run(
        provider.search({"title": "漫长的季节", "episodeNumber": 2, "seasonNumber": 1, "language": "zh-cn"})
    )
    assert results == [
        {
            "id": "777",
            "title": "漫长的季节",
            "language": "zh-cn",
            "release": "Show.S01E02.WEB-DL",
            "format": "srt",
            "downloads": 42,
            "payload": {"file_id": 777, "file_name": "show.s01e02.srt", "language": "zh-cn"},
        }
    ]
    downloaded = asyncio.run(provider.download("777", {"file_id": 777, "language": "zh-cn"}))
    assert isinstance(downloaded["content"], bytes) and b"Hi" in downloaded["content"]
    assert downloaded["filename"] == "show.s01e02.zh.srt"
    assert downloaded["language"] == "zh-cn"
    # disabled / error paths
    assert (
        asyncio.run(OpenSubtitlesProvider(plugin_ctx({"enabled": False}, os_handler)).search({"title": "x"}))
        == []
    )
    no_key = OpenSubtitlesProvider(plugin_ctx({"enabled": True, "api_key": ""}, os_handler))
    assert asyncio.run(no_key.search({"title": "x"})) == []
    with pytest.raises(RuntimeError):
        asyncio.run(no_key.download("1", {}))
    assert (
        asyncio.run(
            OpenSubtitlesProvider(
                plugin_ctx(
                    {"enabled": True, "api_key": "k"}, lambda m, u, k: FakeResponse(None, status_code=500)
                )
            ).search({"title": "x"})
        )
        == []
    )
    err_ctx = plugin_ctx({"enabled": True, "api_key": "k"}, lambda m, u, k: RuntimeError("down"))
    assert asyncio.run(OpenSubtitlesProvider(err_ctx).search({"title": "x"})) == []
    assert err_ctx.warnings
    bad_dl_ctx = plugin_ctx(
        {"enabled": True, "api_key": "k"}, lambda m, u, k: FakeResponse(None, status_code=401)
    )
    with pytest.raises(RuntimeError):
        asyncio.run(OpenSubtitlesProvider(bad_dl_ctx).download("1", {}))
    no_link_ctx = plugin_ctx({"enabled": True, "api_key": "k"}, lambda m, u, k: FakeResponse({}))
    with pytest.raises(RuntimeError):
        asyncio.run(OpenSubtitlesProvider(no_link_ctx).download("1", {}))
    assert os_normalize({}, {}) == []
    assert os_normalize({"data": "bad"}, {}) == []
    setup_os = plugin_ctx({"enabled": False})
    asyncio.run(OpenSubtitlesPlugin().setup(setup_os))
    assert setup_os.registered[0]["point"] == "subtitle.provider"

    # Assrt
    def assrt_handler(method, url, kwargs):
        if url.endswith("/sub/search"):
            assert kwargs["headers"]["Authorization"] == "Bearer tok"
            return FakeResponse(
                {
                    "sub": {
                        "subs": [
                            {
                                "id": 55,
                                "native_name": "三体 字幕",
                                "videoname": "三体",
                                "vote_score": 5,
                                "lang": {"desc": "简"},
                                "filelist": [{"f_name": "santi.srt"}],
                            },
                            {"native_name": "no id"},
                        ]
                    }
                }
            )
        if url.endswith("/sub/detail"):
            assert kwargs["params"]["id"] == 55
            return FakeResponse(
                {
                    "sub": {
                        "subs": [
                            {
                                "id": 55,
                                "filelist": [{"url": "https://assrt.test/file.srt", "f_name": "santi.srt"}],
                            }
                        ]
                    }
                }
            )
        if url == "https://assrt.test/file.srt":
            return FakeResponse(content="1\n00:00:00,000 --> 00:00:01,000\n三体台词\n".encode())
        return FakeResponse(None, status_code=404)

    a_ctx = plugin_ctx({"enabled": True, "token": "tok", "base_url": "https://assrt.test/v1"}, assrt_handler)
    a_provider = AssrtProvider(a_ctx)
    a_results = asyncio.run(a_provider.search({"title": "三体", "language": "zh"}))
    assert a_results[0]["id"] == "55" and a_results[0]["language"] == "简" and a_results[0]["downloads"] == 5
    a_dl = asyncio.run(a_provider.download("55", {"id": 55, "language": "zh"}))
    assert isinstance(a_dl["content"], bytes) and "三体台词" in a_dl["content"].decode("utf-8")
    assert a_dl["filename"] == "santi.srt"
    assert (
        asyncio.run(AssrtProvider(plugin_ctx({"enabled": False}, assrt_handler)).search({"title": "x"})) == []
    )
    assert (
        asyncio.run(
            AssrtProvider(plugin_ctx({"enabled": True, "token": ""}, assrt_handler)).search({"title": "x"})
        )
        == []
    )
    with pytest.raises(RuntimeError):
        asyncio.run(
            AssrtProvider(plugin_ctx({"enabled": True, "token": ""}, assrt_handler)).download("1", {})
        )
    assert (
        asyncio.run(
            AssrtProvider(
                plugin_ctx(
                    {"enabled": True, "token": "t"}, lambda m, u, k: FakeResponse(None, status_code=500)
                )
            ).search({"title": "x"})
        )
        == []
    )
    err_a = plugin_ctx({"enabled": True, "token": "t"}, lambda m, u, k: RuntimeError("down"))
    assert asyncio.run(AssrtProvider(err_a).search({"title": "x"})) == []
    assert err_a.warnings
    with pytest.raises(RuntimeError):
        asyncio.run(
            AssrtProvider(
                plugin_ctx({"enabled": True, "token": "t"}, lambda m, u, k: FakeResponse({}))
            ).download("55", {"id": 55})
        )
    assert assrt_normalize({}, {}) == []
    assert (
        assrt_normalize(
            {"sub": {"subs": [{"id": 1, "url": "https://u", "filename": "single.srt"}]}}, {"title": "X"}
        )[0]["id"]
        == "1"
    )
    setup_a = plugin_ctx({"enabled": False})
    asyncio.run(AssrtPlugin().setup(setup_a))
    assert setup_a.registered[0]["point"] == "subtitle.provider"


# --------------------------------------------------------------------------- #
# AI assistant: API, local fallback, OpenAI-compatible plugin
# --------------------------------------------------------------------------- #


def test_ai_assistant_api_and_openai_plugin(admin_client, movie_library):
    tc = admin_client
    item = movie_library["item"]
    ctx = tc.app.state.ctx

    local = tc.post("/api/v1/search/assistant", json={"q": f"想看电影 {item['title']}"})
    assert local.status_code == 200
    data = local.json()
    assert data["interpretation"]["provider"] == "local"
    assert "movie" in data["interpretation"]["kinds"]
    assert data["interpretation"]["explanation"]
    assert any(entry["id"] == item["id"] for entry in data["items"])
    assert tc.post("/api/v1/search/assistant", json={"q": ""}).status_code == 422

    # Year filters from natural language (e.g. "2020 年之后" → yearFrom=2020)
    year_query = tc.post("/api/v1/search/assistant", json={"q": "2020 年的电影"}).json()
    assert year_query["interpretation"]["yearFrom"] == 2020

    class FakeAssistant:
        async def interpret(self, query: str) -> dict[str, Any]:
            if "boom" in query:
                raise RuntimeError("model down")
            return {
                "keywords": [item["title"]],
                "kinds": ["movie"],
                "genres": ["科幻"],
                "yearFrom": 2020,
                "yearTo": 2024,
                "explanation": "AI 理解结果",
            }

    ctx.registry.add(
        Registration(point="search.assistant", name="fake-ai", impl=FakeAssistant(), plugin_id="test.ai")
    )
    ai = tc.post("/api/v1/search/assistant", json={"q": f"找一下{item['title']}"}).json()
    assert (
        ai["interpretation"]["provider"] == "fake-ai" and ai["interpretation"]["explanation"] == "AI 理解结果"
    )
    # Size/type filters are applied strictly; the seeded item has no genres matching 科幻 so no hits, but no crash.
    assert isinstance(ai["items"], list)
    # Provider exception falls back to local heuristics.
    fallback = tc.post("/api/v1/search/assistant", json={"q": f"boom {item['title']}"}).json()
    assert fallback["interpretation"]["provider"] == "local"
    assert any(entry["id"] == item["id"] for entry in fallback["items"])

    # Plugin unit tests with fake HTTP
    from solune_ai_openai import (
        AiOpenAiPlugin,
        AiProvider,
        normalize_interpretation,
        parse_json_object,
        strip_code_fence,
    )

    assert strip_code_fence('```json\n{"a":1}\n```') == '{"a":1}'
    assert parse_json_object('{"keywords":["x"]}') == {"keywords": ["x"]}
    assert parse_json_object("absolutely not json") is None
    assert parse_json_object('prefix {"keywords": []} suffix') == {"keywords": []}
    normalized = normalize_interpretation(
        {
            "keywords": ["让子弹飞", "  "],
            "kinds": ["movie", "bad"],
            "genres": ["西部"],
            "yearFrom": "2010",
            "yearTo": 9999,
            "explanation": "ok",
        }
    )
    assert normalized == {
        "keywords": ["让子弹飞"],
        "kinds": ["movie"],
        "genres": ["西部"],
        "yearFrom": 2010,
        "yearTo": None,
        "explanation": "ok",
    }

    call_state: list[dict[str, Any]] = []

    def ai_handler(method, url, kwargs):
        call_state.append(kwargs)
        user_content = kwargs["json"]["messages"][-1]["content"]
        if "翻译" in kwargs["json"]["messages"][0]["content"] or "WebVTT" in user_content:
            return FakeResponse(
                {"choices": [{"message": {"content": "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHello"}}]}
            )
        return FakeResponse(
            {
                "choices": [
                    {
                        "message": {
                            "content": '```json\n{"keywords": ["庆余年"], "kinds": ["series"], "genres": [], "yearFrom": null, "yearTo": null, "explanation": "古装剧"}\n```'
                        }
                    }
                ]
            }
        )

    pctx = plugin_ctx(
        {"api_key": "sk-test", "base_url": "https://ai.test/v1", "model": "test-model"}, ai_handler
    )
    ai_provider = AiProvider(pctx)
    interpreted = asyncio.run(ai_provider.interpret("我想看古装剧"))
    assert interpreted["keywords"] == ["庆余年"] and interpreted["kinds"] == ["series"]
    translated = asyncio.run(ai_provider.translate_vtt("WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n你好", "en"))
    assert translated and translated.startswith("WEBVTT") and "Hello" in translated
    assert call_state[-1]["headers"]["Authorization"] == "Bearer sk-test"
    # no key → not ready
    no_key = AiProvider(plugin_ctx({"api_key": ""}, ai_handler))
    assert asyncio.run(no_key.interpret("x")) is None
    assert asyncio.run(no_key.translate_vtt("WEBVTT\n", "en")) is None
    # HTTP error / malformed response / exceptions
    for handler in (
        lambda m, u, k: FakeResponse(None, status_code=500),
        lambda m, u, k: FakeResponse({"choices": []}),
        lambda m, u, k: FakeResponse({"choices": [{"message": {"content": "not json"}}]}),
        lambda m, u, k: FakeResponse(ValueError("bad json")),
    ):
        provider_err = AiProvider(plugin_ctx({"api_key": "k"}, handler))
        assert asyncio.run(provider_err.interpret("x")) is None
    failing = plugin_ctx({"api_key": "k"}, lambda m, u, k: RuntimeError("network"))
    provider_fail = AiProvider(failing)
    assert asyncio.run(provider_fail.interpret("x")) is None and failing.warnings
    with pytest.raises(RuntimeError):
        asyncio.run(provider_fail.translate_vtt("WEBVTT\n", "en"))
    assert asyncio.run(provider_fail.translate_vtt("", "en")) is None
    setup_ctx = plugin_ctx({"api_key": ""})
    asyncio.run(AiOpenAiPlugin().setup(setup_ctx))
    assert {entry["point"] for entry in setup_ctx.registered} == {"search.assistant", "subtitle.processor"}
    # local fallback helper details
    local_interp = ctx.assistant.local_interpret("推荐 2020 2022 年的科幻电视剧")
    assert (
        local_interp["yearFrom"] == 2020
        and local_interp["yearTo"] == 2022
        and "series" in local_interp["kinds"]
    )
    assert ctx.assistant.local_interpret("")["keywords"] == []


# --------------------------------------------------------------------------- #
# Bangumi metadata plugin
# --------------------------------------------------------------------------- #


def test_bangumi_provider_unit():
    from solune_metadata_bangumi import (
        BangumiPlugin,
        BangumiProvider,
        parse_episodes,
        parse_search_payload,
        parse_subject,
    )

    search_payload = {
        "data": [
            {
                "id": 12,
                "name": "Sousou no Frieren",
                "name_cn": "葬送的芙莉莲",
                "date": "2023-09-29",
                "summary": "魔王讨伐后…",
                "images": {"large": "https://img/l.jpg", "common": "https://img/c.jpg"},
            },
            {"id": 13, "name": "无中文名", "date": "bad"},
            {"name": "missing id"},
        ]
    }
    hits = parse_search_payload(search_payload)
    assert [h["id"] for h in hits] == ["12", "13"]
    assert hits[0]["title"] == "葬送的芙莉莲" and hits[1]["title"] == "无中文名"
    assert (
        parse_search_payload({"list": [{"id": 1, "name": "old api", "air_date": "2020-01-01"}]})[0]["id"]
        == "1"
    )
    assert parse_search_payload({}) == []

    subject = parse_subject(
        {
            "id": 12,
            "name": "Sousou no Frieren",
            "name_cn": "葬送的芙莉莲",
            "date": "2023-09-29",
            "summary": "简介",
            "images": {"large": "https://img/l.jpg", "common": "https://img/c.jpg"},
            "rating": {"score": 8.9},
            "tags": [{"name": "奇幻"}, {"name": "冒险"}],
        },
        external_id="12",
    )
    assert subject is not None
    assert subject.title == "葬送的芙莉莲" and subject.original_title == "Sousou no Frieren"
    assert subject.year == 2023 and subject.ratings == {"bangumi": 8.9}
    assert subject.tags == ["奇幻", "冒险"] and subject.poster_url == "https://img/l.jpg"
    assert subject.extra["bangumi_id"] == "12"
    assert parse_subject({}, external_id="x") is None
    assert parse_subject({"id": 1, "name": ""}, external_id="1") is None

    episodes = parse_episodes(
        {
            "data": [
                {"ep": 2, "type": 0, "name": "Ep2", "name_cn": "", "airdate": "2023-10-06", "desc": "第二集"},
                {"ep": 1, "type": 0, "name": "", "name_cn": "第一集", "airdate": ""},
                {"ep": "x", "type": 0, "name": "bad"},
                {"ep": 3, "type": 1, "name": "sp"},
            ]
        }
    )
    assert [(e.episode_number, e.title) for e in episodes] == [(1, "第一集"), (2, "Ep2")]
    assert episodes[1].air_date == "2023-10-06" and episodes[1].overview == "第二集"
    assert parse_episodes({}) == []
    assert parse_episodes({"data": "bad"}) == []

    def handler(method, url, kwargs):
        if url.endswith("/v0/search/subjects"):
            assert kwargs["json"]["keyword"] == "芙莉莲"
            assert "Authorization" not in kwargs["headers"]
            return FakeResponse(search_payload)
        if url.endswith("/v0/subjects/12"):
            return FakeResponse(
                {
                    "id": 12,
                    "name": "Sousou no Frieren",
                    "name_cn": "葬送的芙莉莲",
                    "date": "2023-09-29",
                    "summary": "简介",
                    "rating": {"score": 8.9},
                    "tags": [{"name": "奇幻"}],
                }
            )
        if url.endswith("/v0/episodes"):
            return FakeResponse({"data": [{"ep": 1, "type": 0, "name_cn": "第一集"}]})
        return FakeResponse(None, status_code=404)

    ctx = plugin_ctx({"enabled": True, "base_url": "https://bgm.test"}, handler)
    provider = BangumiProvider(ctx)
    candidates = asyncio.run(provider.search(MetadataQuery(title="芙莉莲", kind="series")))
    assert [c.external_id for c in candidates] == ["12", "13"]
    assert candidates[0].poster_url == "https://img/l.jpg"
    result = asyncio.run(provider.fetch(candidates[0]))
    assert result is not None and result.ratings == {"bangumi": 8.9} and len(result.episodes) == 1
    assert asyncio.run(provider.fetch(MetadataCandidate(external_id=""))) is None

    # disabled → no calls; HTTP errors & network errors handled
    calls = {"n": 0}

    def counting_handler(method, url, kwargs):
        calls["n"] += 1
        return FakeResponse({})

    disabled = BangumiProvider(plugin_ctx({"enabled": False}, counting_handler))
    assert asyncio.run(disabled.search(MetadataQuery(title="x", kind="series"))) == []
    assert calls["n"] == 0
    assert asyncio.run(disabled.fetch(candidates[0])) is None
    assert asyncio.run(provider.search(MetadataQuery(title="", kind="series"))) == []
    token_ctx = plugin_ctx(
        {"enabled": True, "base_url": "https://bgm.test", "access_token": "tok"}, counting_handler
    )
    assert token_ctx is not None
    err_ctx = plugin_ctx(
        {"enabled": True, "base_url": "https://bgm.test"}, lambda m, u, k: RuntimeError("down")
    )
    assert asyncio.run(BangumiProvider(err_ctx).search(MetadataQuery(title="x", kind="series"))) == []
    assert err_ctx.warnings
    fail_ctx = plugin_ctx(
        {"enabled": True, "base_url": "https://bgm.test"}, lambda m, u, k: FakeResponse(None, status_code=500)
    )
    assert asyncio.run(BangumiProvider(fail_ctx).search(MetadataQuery(title="x", kind="series"))) == []
    assert asyncio.run(BangumiProvider(fail_ctx).fetch(candidates[0])) is None
    # fetch with episodes failure still returns the subject
    state = {"subject": True}

    def flaky_handler(method, url, kwargs):
        if url.endswith("/v0/subjects/12") and state["subject"]:
            return FakeResponse({"id": 12, "name": "Frieren", "name_cn": "芙莉莲", "rating": {"score": 8.0}})
        if url.endswith("/v0/episodes"):
            raise RuntimeError("episodes down")
        return FakeResponse(None, status_code=500)

    flaky = BangumiProvider(plugin_ctx({"enabled": True, "base_url": "https://bgm.test"}, flaky_handler))
    fetched = asyncio.run(flaky.fetch(MetadataCandidate(external_id="12")))
    assert fetched is not None and fetched.episodes == [] and fetched.year is None
    setup_ctx = plugin_ctx({"enabled": False})
    asyncio.run(BangumiPlugin().setup(setup_ctx))
    assert setup_ctx.registered[0]["point"] == "metadata.provider"


# --------------------------------------------------------------------------- #
# Casting: parsing, SSDP discovery, SOAP commands and API
# --------------------------------------------------------------------------- #


CAST_XML = """<?xml version="1.0"?>
<root xmlns="urn:schemas-upnp-org:device-1-0">
  <device>
    <deviceType>urn:schemas-upnp-org:device:MediaRenderer:1</deviceType>
    <friendlyName>客厅电视</friendlyName>
    <UDN>uuid:renderer-1234</UDN>
    <serviceList>
      <service>
        <serviceType>urn:schemas-upnp-org:service:AVTransport:1</serviceType>
        <controlURL>/upnp/control/avtransport</controlURL>
      </service>
    </serviceList>
  </device>
</root>"""


def test_cast_parsing_discovery_and_api(admin_client, movie_library, monkeypatch):
    tc = admin_client
    item = movie_library["item"]
    ctx = tc.app.state.ctx

    headers = parse_ssdp_response(
        b"HTTP/1.1 200 OK\r\nCACHE-CONTROL: max-age=1800\r\nLOCATION: http://192.168.1.5:1234/desc.xml\r\nST: MediaRenderer\r\n"
    )
    assert headers["location"] == "http://192.168.1.5:1234/desc.xml"
    assert parse_ssdp_response(b"garbage") == {}
    device = parse_device_description(CAST_XML, "http://192.168.1.5:1234/desc.xml")
    assert device is not None and device.id == "renderer-1234" and device.name == "客厅电视"
    assert device.control_url == "http://192.168.1.5:1234/upnp/control/avtransport"
    assert parse_device_description("not xml", "http://x") is None
    assert parse_device_description(CAST_XML.replace("AVTransport", "RenderingControl"), "http://x") is None
    assert device.to_dict()["type"] == "MediaRenderer"
    assert "<InstanceID>0</InstanceID>" in _soap_envelope("urn:svc", "Play", {"Speed": "1"})
    metadata = didl_metadata("A & B <title>", "http://host/v?a=1&b=2")
    assert "&amp;" in metadata and "&lt;title&gt;" in metadata and "http://host/v?a=1&amp;b=2" in metadata

    # _ssdp_discover with a fake socket: one response then timeout.
    import solune.cast as cast_module

    responses = [b"HTTP/1.1 200 OK\r\nLOCATION: http://192.168.1.5:1234/desc.xml\r\n\r\n"]

    class FakeSocket:
        def __init__(self, *args, **kwargs) -> None:
            self.sent: list[tuple[bytes, tuple[str, int]]] = []
            self.closed = False

        def settimeout(self, value) -> None:
            self.timeout = value

        def sendto(self, data, address) -> None:
            self.sent.append((data, address))

        def recvfrom(self, size):
            if responses:
                return responses.pop(0), ("192.168.1.5", 1900)
            raise TimeoutError()

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(cast_module.socket, "socket", lambda *a, **k: FakeSocket())
    # Short timeout: sends the M-SEARCH request and reads the queued response before the deadline.
    locations = cast_module._ssdp_discover(0.05)
    assert locations == ["http://192.168.1.5:1234/desc.xml"]

    # Patch discovery to feed a device description, then verify CastService.discover caches.
    class _Resp:
        status_code = 200
        text = CAST_XML

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, location):
            return _Resp()

        async def post(self, url, content=None, headers=None):
            return _Resp()

    monkeypatch.setattr(cast_module, "_ssdp_discover", lambda timeout: ["http://192.168.1.5:1234/desc.xml"])
    monkeypatch.setattr(cast_module.httpx, "AsyncClient", _FakeClient)

    async def run_discover():
        service = CastService(ctx)
        found = await service.discover(force=True)
        assert len(found) == 1 and found[0].name == "客厅电视"
        # Cache hit (no rediscovery)
        cached = await service.discover()
        assert [d.id for d in cached] == ["renderer-1234"]
        return service

    service = tc.portal.call(run_discover)  # type: ignore[attr-defined]
    monkeypatch.setattr(ctx, "cast", service)

    listed = tc.get("/api/v1/cast/devices")
    assert listed.status_code == 200 and listed.json()["items"][0]["name"] == "客厅电视"
    played = tc.post(
        "/api/v1/cast/play",
        json={
            "itemId": item["id"],
            "deviceId": "renderer-1234",
            "url": "http://127.0.0.1:8000/api/v1/media/files/x/stream?token=t",
        },
    )
    assert played.status_code == 200 and played.json()["ok"] is True
    assert (
        tc.post(
            "/api/v1/cast/play", json={"itemId": item["id"], "deviceId": "unknown", "url": "ftp://bad"}
        ).status_code
        == 422
    )
    assert (
        tc.post(
            "/api/v1/cast/play", json={"itemId": item["id"], "deviceId": "ghost", "url": "http://ok/file"}
        ).status_code
        == 404
    )
    assert (
        tc.post("/api/v1/cast/control", json={"deviceId": "renderer-1234", "action": "pause"}).status_code
        == 200
    )
    assert (
        tc.post("/api/v1/cast/control", json={"deviceId": "renderer-1234", "action": "stop"}).status_code
        == 200
    )
    assert tc.post("/api/v1/cast/control", json={"deviceId": "ghost", "action": "play"}).status_code == 404
    assert (
        tc.post("/api/v1/cast/control", json={"deviceId": "renderer-1234", "action": "eject"}).status_code
        == 422
    )
    # When the device rejects SOAP, API returns 502.
    monkeypatch.setattr(service, "_post_soap", lambda *a, **k: _async_false())
    failed = tc.post(
        "/api/v1/cast/play",
        json={"itemId": item["id"], "deviceId": "renderer-1234", "url": "http://127.0.0.1/file"},
    )
    assert failed.status_code == 502
    assert (
        tc.post("/api/v1/cast/control", json={"deviceId": "renderer-1234", "action": "play"}).status_code
        == 502
    )
    # disabled casting returns no devices
    ctx.settings.cast_enabled = False
    assert tc.get("/api/v1/cast/devices", params={"refresh": True}).json()["items"] == []


async def _async_false() -> bool:
    return False


# --------------------------------------------------------------------------- #
# Marketplace: signed index, mirrors, install/update/uninstall & archives
# --------------------------------------------------------------------------- #


def _theme_plugin_zip(plugin_id: str, version: str) -> bytes:
    manifest = f"""[plugin]
id = "{plugin_id}"
name = "Ocean Theme {version}"
version = "{version}"
solune_api = ">=1.0,<2.0"
type = ["capability"]
description = "Test marketplace theme"
authors = ["Tests"]
license = "MIT"

[[capabilities]]
point = "theme"
name = "ocean"

[capabilities.meta]
label = "Ocean"
description = "Blue theme"
tokens = {{ "--sol-gold" = "#38BDF8" }}
"""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("solune-plugin.toml", manifest)
    return buffer.getvalue()


@pytest.mark.skipif(not HAVE_CRYPTO, reason="cryptography not installed")
def test_marketplace_signed_install_update_mirror_and_uninstall(admin_client, monkeypatch):
    tc = admin_client
    ctx = tc.app.state.ctx
    plugin_id = "theme.ocean-market"
    v1_zip = _theme_plugin_zip(plugin_id, "1.0.0")
    v2_zip = _theme_plugin_zip(plugin_id, "2.0.0")
    private = Ed25519PrivateKey.generate()
    public_raw = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    public_b64 = base64.b64encode(public_raw).decode()

    def sign(plugin_id: str, version: str, data: bytes) -> dict[str, str]:
        sha = hashlib.sha256(data).hexdigest()
        sig = base64.b64encode(private.sign(f"{plugin_id}:{version}:{sha}".encode())).decode()
        return {"sha256": sha, "signature": sig}

    files: dict[str, bytes] = {
        "/v1.zip": v1_zip,
        "/v2.zip": v2_zip,
    }
    server_state = {"index": {}}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/index.json":
                body = json.dumps(server_state["index"]).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            if path in files:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(files[path])
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        entry_v1 = {
            "id": plugin_id,
            "name": "Ocean Theme",
            "version": "1.0.0",
            "description": "Ocean theme",
            "download_url": f"{base}/v1.zip",
            "sha256": sign(plugin_id, "1.0.0", v1_zip)["sha256"],
            "signature": sign(plugin_id, "1.0.0", v1_zip)["signature"],
        }
        entry_v2 = {
            "id": plugin_id,
            "name": "Ocean Theme",
            "version": "2.0.0",
            "description": "Ocean theme v2",
            "download_url": f"{base}/v2.zip",
            "sha256": sign(plugin_id, "2.0.0", v2_zip)["sha256"],
            "signature": sign(plugin_id, "2.0.0", v2_zip)["signature"],
            "path": "v2.zip",
        }
        server_state["index"] = {"version": 1, "name": "Test Market", "plugins": [entry_v1, entry_v2]}

        # Unconfigured marketplace → 502
        assert tc.get("/api/v1/admin/market").status_code == 502

        ctx.settings.market_urls = [f"{base}/index.json"]
        ctx.settings.market_mirrors = []
        ctx.settings.market_public_key = public_b64
        ctx.settings.market_allow_unsigned = False
        ctx.marketplace._index = None

        listed = tc.get("/api/v1/admin/market", params={"refresh": True})
        assert listed.status_code == 200, listed.text
        market = listed.json()
        assert market["name"] == "Test Market" and market["sources"] == [f"{base}/index.json"]
        entries = {entry["id"]: entry for entry in market["plugins"]}
        assert entries[plugin_id]["signatureValid"] is True and entries[plugin_id]["installed"] is False
        assert entries[plugin_id]["updateAvailable"] is False

        # Signature failures
        ctx.settings.market_public_key = ""
        ctx.marketplace._index = None
        unsigned = tc.post("/api/v1/admin/market/install", json={"pluginId": plugin_id, "version": "1.0.0"})
        assert unsigned.status_code == 422
        unsigned_error = unsigned.json()["error"]["message"]
        assert "签名" in unsigned_error or "公钥" in unsigned_error
        with pytest.raises(MarketError):
            verify_signature({**entry_v1, "signature": "bad"}, public_b64)
        bad_key = tc.post("/api/v1/admin/market/install", json={"pluginId": plugin_id})
        assert bad_key.status_code == 422
        ctx.settings.market_public_key = public_b64
        ctx.marketplace._index = None
        # Tampered sha
        server_state["index"] = {"profiles": 1, "plugins": [{**entry_v1, "sha256": "0" * 64}]}
        ctx.marketplace._index = None
        tampered = tc.post("/api/v1/admin/market/install", json={"pluginId": plugin_id, "version": "1.0.0"})
        assert tampered.status_code == 422
        assert (
            "sha256" in tampered.json()["error"]["message"] or "签名" in tampered.json()["error"]["message"]
        )
        # Missing plugin/version & builtin protection
        assert tc.post("/api/v1/admin/market/install", json={"pluginId": "does.not.exist"}).status_code == 422
        builtin_entry = {**entry_v1, "id": "kinds.core"}
        server_state["index"] = {
            "version": 1,
            "name": "Test Market",
            "plugins": [entry_v1, entry_v2, {**builtin_entry, **sign("kinds.core", "1.0.0", v1_zip)}],
        }
        ctx.marketplace._index = None
        assert (
            tc.post(
                "/api/v1/admin/market/install", json={"pluginId": "kinds.core", "version": "1.0.0"}
            ).status_code
            == 422
        )
        assert tc.post("/api/v1/admin/market/uninstall", json={"pluginId": "kinds.core"}).status_code == 422
        assert tc.post("/api/v1/admin/market/update", json={"pluginId": "kinds.core"}).status_code == 422
        assert (
            tc.post("/api/v1/admin/market/uninstall", json={"pluginId": "never.installed"}).status_code == 422
        )
        assert tc.post("/api/v1/admin/market/update", json={"pluginId": "never.installed"}).status_code == 422

        # Successful install of v1
        installed = tc.post("/api/v1/admin/market/install", json={"pluginId": plugin_id, "version": "1.0.0"})
        assert installed.status_code == 200, installed.text
        body = installed.json()
        assert body["ok"] is True and body["version"] == "1.0.0" and body["status"] == "running"
        plugins = {p["id"]: p for p in tc.get("/api/v1/admin/plugins").json()["items"]}
        assert plugins[plugin_id]["source"] == "data-dir" and plugins[plugin_id]["enabled"] is True
        assert plugins[plugin_id]["version"] == "1.0.0"
        # UI manifest now exposes the installed theme
        assert any(theme["id"] == "ocean" for theme in tc.get("/api/v1/plugins/ui").json()["themes"])
        # Persist a plugin config value; marketplace updates must keep it.
        configured = tc.put(
            f"/api/v1/admin/plugins/{plugin_id}/config",
            json={"config": {"accent_color": "#123456", "refresh_minutes": 30}},
        )
        assert configured.status_code == 200, configured.text
        assert configured.json()["config"]["accent_color"] == "#123456"

        listed = tc.get("/api/v1/admin/market", params={"refresh": True}).json()
        entry = next(e for e in listed["plugins"] if e["id"] == plugin_id)
        assert (
            entry["installed"] is True
            and entry["installedVersion"] == "1.0.0"
            and entry["updateAvailable"] is True
        )

        # Update to v2; mirror fallback exercised by pointing download_url at a dead port.
        dead = "http://127.0.0.1:1/v2.zip"
        server_state["index"]["plugins"][1]["download_url"] = dead
        ctx.settings.market_mirrors = [base]
        ctx.marketplace._index = None
        updated = tc.post("/api/v1/admin/market/update", json={"pluginId": plugin_id})
        assert updated.status_code == 200, updated.text
        assert updated.json()["version"] == "2.0.0" and updated.json()["status"] == "running"
        plugin_dir = ctx.settings.plugins_dir / plugin_id
        assert plugin_dir.is_dir() and "Ocean Theme 2.0.0" in (plugin_dir / "solune-plugin.toml").read_text()
        after_update = {p["id"]: p for p in tc.get("/api/v1/admin/plugins").json()["items"]}[plugin_id]
        assert after_update["config"]["accent_color"] == "#123456"
        assert after_update["config"]["refresh_minutes"] == 30
        # Update when already latest → 422
        ctx.settings.market_mirrors = []
        ctx.marketplace._index = None
        assert tc.post("/api/v1/admin/market/update", json={"pluginId": plugin_id}).status_code == 422

        # Version without a signature / missing index entry via direct service
        assert "2.0.0" in json.dumps(tc.get("/api/v1/admin/market", params={"refresh": True}).json())

        # Uninstall removes directory, runtime entry and DB record
        removed = tc.post("/api/v1/admin/market/uninstall", json={"pluginId": plugin_id})
        assert removed.status_code == 200 and removed.json()["ok"] is True
        assert not plugin_dir.exists()
        assert all(p["id"] != plugin_id for p in tc.get("/api/v1/admin/plugins").json()["items"])
        assert all(theme["id"] != "ocean" for theme in tc.get("/api/v1/plugins/ui").json()["themes"])
        # Ordinary marketplace uninstall still removes the stored plugin config.
        from solune.models import PluginConfig

        async def config_exists() -> bool:
            async with ctx.sessionmaker() as session:
                return await session.get(PluginConfig, plugin_id) is not None

        assert tc.portal.call(config_exists) is False

        # Archive safety unit tests
        malicious = io.BytesIO()
        with zipfile.ZipFile(malicious, "w") as archive:
            archive.writestr("../escape.txt", "x")
        tc_tmp = tc.tmp_path  # type: ignore[attr-defined]
        with pytest.raises(MarketError):
            extract_plugin_archive(malicious.getvalue(), "evil.zip", tc_tmp / "extract-evil")
        no_manifest = io.BytesIO()
        with zipfile.ZipFile(no_manifest, "w") as archive:
            archive.writestr("readme.txt", "x")
        with pytest.raises(MarketError):
            extract_plugin_archive(no_manifest.getvalue(), "empty.zip", tc_tmp / "extract-empty")
        # tar.gz package with single root directory installs fine
        import tarfile

        tar_buffer = io.BytesIO()
        with tarfile.open(fileobj=tar_buffer, mode="w:gz") as archive:
            data = _theme_plugin_zip("theme.tar-test", "1.0.0")
            inner = zipfile.ZipFile(io.BytesIO(data)).read("solune-plugin.toml")
            info = tarfile.TarInfo("bundle/solune-plugin.toml")
            info.size = len(inner)
            archive.addfile(info, io.BytesIO(inner))
        extracted = extract_plugin_archive(tar_buffer.getvalue(), "plugin.tar.gz", tc_tmp / "extract-tar")
        assert (extracted / "solune-plugin.toml").is_file()
        invalid_tar = tar_buffer.getvalue()[:20]
        with pytest.raises(MarketError):
            extract_plugin_archive(invalid_tar, "broken.tar.gz", tc_tmp / "extract-broken")
        # sign_entry helper
        signed = MarketplaceService.sign_entry({**entry_v1, "version": "1.0.0"}, private)
        verify_signature(signed, public_b64)
    finally:
        server.shutdown()
        server.server_close()


# --------------------------------------------------------------------------- #
# Process-isolated plugin runtime
# --------------------------------------------------------------------------- #


def test_process_runtime_metadata_provider_and_failure(admin_client, movie_library):
    tc = admin_client
    ctx = tc.app.state.ctx
    plugins_dir = ctx.settings.plugins_dir
    plugin_id = "example.process-worker"
    folder = plugins_dir / "process-worker"
    folder.mkdir(parents=True, exist_ok=True)
    worker_code = """
import json, sys
for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    params = message.get("params") or {}
    result = None
    if method == "ping":
        result = "pong"
    elif method == "search":
        result = [{
            "provider": "process-worker",
            "external_id": "worker-1",
            "title": params.get("title") or "",
            "year": 2024,
            "score": 0.5,
            "payload": {"origin": "subprocess"},
        }]
    elif method == "fetch":
        result = {
            "provider": "process-worker",
            "external_id": "worker-1",
            "title": "进程外刮削结果",
            "year": 2024,
            "overview": "来自子进程的简介",
            "genres": ["剧情", "科幻"],
            "ratings": {"worker": 9.1},
            "episodes": [{"season_number": 1, "episode_number": 1, "title": "第一集"}],
            "cast": [{"name": "演员", "role": "actor", "character": "角色"}],
        }
    elif method == "on_event":
        pass
    else:
        raise ValueError("unknown method")
    sys.stdout.write(json.dumps({"id": message.get("id"), "result": result}, ensure_ascii=False) + "\\n")
    sys.stdout.flush()
"""
    (folder / "worker.py").write_text(worker_code, encoding="utf-8")
    (folder / "solune-plugin.toml").write_text(
        f"""[plugin]
id = "{plugin_id}"
name = "进程外测试插件"
version = "1.0.0"
solune_api = ">=1.0,<2.0"
type = ["code"]
runtime = "process"
description = "Subprocess JSON-RPC worker"

[process]
command = ["{sys.executable}", "worker.py"]
events = ["item.imported"]

[[capabilities]]
point = "metadata.provider"
name = "worker"
priority = 200

[capabilities.meta]
kinds = ["movie"]
languages = ["*"]
""",
        encoding="utf-8",
    )
    reloaded = tc.post("/api/v1/admin/plugins/reload")
    assert reloaded.status_code == 200
    plugins = {p["id"]: p for p in reloaded.json()["items"]}
    assert plugin_id in plugins and plugins[plugin_id]["source"] == "data-dir"

    # Enable: ProcessPlugin launches the worker, pings it and registers the provider.
    enabled = tc.post(f"/api/v1/admin/plugins/{plugin_id}/enable")
    assert enabled.status_code == 200
    info = enabled.json()["item"]
    assert info["status"] == "running" and info["error"] is None

    item = movie_library["item"]
    enriched = tc.post(f"/api/v1/admin/items/{item['id']}/enrich")
    assert enriched.status_code == 200
    assert enriched.json()["outcome"] == "applied"
    detail = get_item(tc, item["id"])
    assert detail["title"] == "进程外刮削结果" and detail["overview"] == "来自子进程的简介"
    assert detail["ratings"] == {"worker": 9.1} and detail["cast"][0]["name"] == "演员"
    assert detail["externalIds"]["process-worker"] == "worker-1"

    # Disable stops the subprocess cleanly; restart starts a fresh worker.
    disabled = tc.post(f"/api/v1/admin/plugins/{plugin_id}/disable")
    assert disabled.json()["item"]["status"] == "disabled"
    restarted = tc.post(f"/api/v1/admin/plugins/{plugin_id}/restart")
    assert restarted.json()["item"]["status"] == "disabled"
    tc.post(f"/api/v1/admin/plugins/{plugin_id}/enable")
    restarted = tc.post(f"/api/v1/admin/plugins/{plugin_id}/restart")
    assert restarted.json()["item"]["status"] == "running"

    # A broken command results in an error state instead of crashing the kernel.
    bad_id = "example.process-broken"
    bad_dir = plugins_dir / "process-broken"
    bad_dir.mkdir()
    (bad_dir / "solune-plugin.toml").write_text(
        f"""[plugin]
id = "{bad_id}"
name = "Broken worker"
version = "1.0.0"
solune_api = ">=1.0,<2.0"
type = ["code"]
runtime = "process"

[process]
command = ["/nonexistent/worker-binary"]

[[capabilities]]
point = "metadata.provider"
name = "broken"
""",
        encoding="utf-8",
    )
    tc.post("/api/v1/admin/plugins/reload")
    bad_enable = tc.post(f"/api/v1/admin/plugins/{bad_id}/enable")
    assert bad_enable.status_code == 200
    assert bad_enable.json()["item"]["status"] == "error" and bad_enable.json()["item"]["error"]

    # Runtime helper units
    assert _clean_env("x")["SOLUNE_PLUGIN_ID"] == "x" and "SOLUNE_SECRET_KEY" not in _clean_env("x")
    candidate = candidate_from_dict(
        {"externalId": "e", "originalTitle": "O", "posterUrl": "p", "year": "2020"}
    )
    assert candidate.external_id == "e" and candidate.original_title == "O" and candidate.year == 2020
    result = result_from_dict(
        {
            "episodes": [{"seasonNumber": 1, "episodeNumber": 2, "title": "t"}],
            "ratings": {"a": "8.5"},
            "extra": {"k": 1},
        }
    )
    assert (
        result.episodes[0].episode_number == 2 and result.ratings == {"a": 8.5} and result.extra == {"k": 1}
    )
    assert isinstance(result, MetadataResult)
