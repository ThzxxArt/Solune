"""v0.1.8 admin/user interface, search, auth and playback regression tests."""

from __future__ import annotations

import time
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import create_user_and_login
from fastapi import HTTPException

from solune.models import (
    Favorite,
    Library,
    MediaItem,
    PlaybackState,
    utcnow,
)

# --------------------------------------------------------------------------- #
# Search: hidden items must not consume the result quota
# --------------------------------------------------------------------------- #


def _seed_hidden_search_prefix(tc: Any) -> str:
    ctx = tc.app.state.ctx

    async def seed() -> str:
        async with ctx.sessionmaker() as session:
            public = Library(name="搜索公开库", kind="movie", visibility="public", sort_order=1)
            hidden = Library(
                name="搜索受限库",
                kind="movie",
                visibility="restricted",
                allowed_user_ids=[],
                sort_order=2,
            )
            session.add_all([public, hidden])
            await session.flush()
            for index in range(130):
                row = MediaItem(
                    library_id=hidden.id,
                    kind="movie",
                    title=f"共同关键词 隐藏{index:03d}",
                    status="ready",
                )
                session.add(row)
                await session.flush()
                await ctx.search.index_item(session, row)
            visible = MediaItem(
                library_id=public.id,
                kind="movie",
                title="共同关键词 可见条目 附加说明文字",
                status="ready",
            )
            session.add(visible)
            await session.flush()
            await ctx.search.index_item(session, visible)
            await session.commit()
            return visible.id

    return tc.portal.call(seed)


def test_search_and_suggest_expand_past_hidden_items(admin_client):
    tc = admin_client
    visible_id = _seed_hidden_search_prefix(tc)
    guest = create_user_and_login(tc, "search_guest", "search-guest-pass-1")
    headers = guest["headers"]

    # Premise: the visible hit sits beyond the old 120-candidate window.
    ctx = tc.app.state.ctx

    async def top_ids() -> list[str]:
        async with ctx.sessionmaker() as session:
            return await ctx.search.search_ids(session, "共同关键词", limit=120)

    assert visible_id not in tc.portal.call(top_ids)

    found = tc.get("/api/v1/search", params={"q": "共同关键词", "limit": 40}, headers=headers)
    assert found.status_code == 200, found.text
    data = found.json()
    assert [item["id"] for item in data["items"]] == [visible_id]
    assert data["total"] >= 1 and data["hasMore"] is False

    suggest = tc.get("/api/v1/search/suggest", params={"q": "共同关键词", "limit": 8}, headers=headers).json()
    assert [item["id"] for item in suggest["items"]] == [visible_id]

    # Admin still sees all hidden matches in normal search ordering.
    admin_hits = tc.get("/api/v1/search", params={"q": "共同关键词", "limit": 20}).json()
    assert admin_hits["items"] and admin_hits["hasMore"] is True


# --------------------------------------------------------------------------- #
# Home: access filtering happens before the continue/favorite quotas
# --------------------------------------------------------------------------- #


def test_home_continue_and_favorites_expand_past_hidden_entries(admin_client):
    tc = admin_client
    guest = create_user_and_login(tc, "home_guest", "home-guest-pass-1")
    user_id = guest["user"]["id"]
    headers = guest["headers"]
    assert (
        tc.patch("/api/v1/auth/me", headers=headers, json={"preferences": {"parentalMaxAge": 12}}).status_code
        == 200
    )
    ctx = tc.app.state.ctx
    now = utcnow()

    async def seed() -> tuple[str, list[str]]:
        async with ctx.sessionmaker() as session:
            library = Library(name="首页过滤库", kind="movie", visibility="public")
            session.add(library)
            await session.flush()
            hidden_ids: list[str] = []
            for index in range(65):
                hidden = MediaItem(
                    library_id=library.id,
                    kind="movie",
                    title=f"受限条目 {index}",
                    age_rating=18,
                    status="ready",
                )
                session.add(hidden)
                await session.flush()
                hidden_ids.append(hidden.id)
                session.add(
                    PlaybackState(
                        user_id=user_id,
                        item_id=hidden.id,
                        position_ms=8000,
                        duration_ms=60000,
                        finished=False,
                        updated_at=now,
                        last_played_at=now,
                    )
                )
                if index < 45:
                    session.add(Favorite(user_id=user_id, item_id=hidden.id, created_at=now))
            visible = MediaItem(
                library_id=library.id,
                kind="movie",
                title="可见条目",
                age_rating=0,
                status="ready",
            )
            session.add(visible)
            await session.flush()
            session.add(
                PlaybackState(
                    user_id=user_id,
                    item_id=visible.id,
                    position_ms=9000,
                    duration_ms=60000,
                    finished=False,
                    updated_at=now - timedelta(days=1),
                    last_played_at=now - timedelta(days=1),
                )
            )
            session.add(
                Favorite(
                    user_id=user_id,
                    item_id=visible.id,
                    created_at=now - timedelta(days=1),
                )
            )
            await session.commit()
            return visible.id, hidden_ids

    visible_id, hidden_ids = tc.portal.call(seed)
    home = tc.get("/api/v1/me/home", headers=headers).json()
    assert [entry["item"]["id"] for entry in home["continueWatching"]] == [visible_id]
    assert [entry["id"] for entry in home["favorites"]] == [visible_id]
    hidden = set(hidden_ids)
    assert not any(entry["item"]["id"] in hidden for entry in home["continueWatching"])
    assert not any(entry["id"] in hidden for entry in home["favorites"])


# --------------------------------------------------------------------------- #
# Auth hardening and admin user cleanup
# --------------------------------------------------------------------------- #


def test_login_and_password_payload_bounds(admin_client):
    tc = admin_client
    assert tc.post("/api/v1/auth/login", json={"username": "admin", "password": "x" * 129}).status_code == 422
    assert (
        tc.post("/api/v1/auth/login", json={"username": "u" * 65, "password": "password-123"}).status_code
        == 422
    )
    assert (
        tc.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "password-123", "deviceName": "d" * 121},
        ).status_code
        == 422
    )
    assert (
        tc.post(
            "/api/v1/auth/me/password",
            json={"currentPassword": "x" * 129, "newPassword": "new-password-123"},
        ).status_code
        == 422
    )


def test_login_failure_tracker_is_bounded_and_still_throttles(admin_client):
    from solune.api.auth import (
        LOGIN_MAX_TRACKED_KEYS,
        _check_login_throttle,
    )

    tc = admin_client
    ctx = tc.app.state.ctx
    now = time.monotonic()
    saved = ctx.login_failures
    ctx.login_failures = {}
    try:
        for index in range(LOGIN_MAX_TRACKED_KEYS + 80):
            ctx.login_failures[f"10.0.0.1:user{index}"] = [now]
        _check_login_throttle(ctx, "10.0.0.1:fresh", now)
        assert len(ctx.login_failures) <= LOGIN_MAX_TRACKED_KEYS

        ctx.login_failures["10.0.0.1:target"] = [now] * 5
        with pytest.raises(HTTPException) as exc:
            _check_login_throttle(ctx, "10.0.0.1:target", now)
        assert exc.value.status_code == 429
        assert len(ctx.login_failures) <= LOGIN_MAX_TRACKED_KEYS
    finally:
        ctx.login_failures = saved


def test_admin_delete_user_cleans_library_allowlist(admin_client):
    tc = admin_client
    guest = create_user_and_login(tc, "allow_guest", "allow-guest-pass-1")
    guest_id = guest["user"]["id"]
    ctx = tc.app.state.ctx

    async def add_library() -> str:
        async with ctx.sessionmaker() as session:
            row = Library(
                name="白名单测试库",
                kind="movie",
                visibility="restricted",
                allowed_user_ids=[guest_id],
            )
            session.add(row)
            await session.commit()
            return row.id

    library_id = tc.portal.call(add_library)
    before = tc.get("/api/v1/admin/libraries").json()["items"]
    target = next(item for item in before if item["id"] == library_id)
    assert target["allowedUserIds"] == [guest_id]

    assert tc.delete(f"/api/v1/admin/users/{guest_id}").status_code == 200
    after = tc.get("/api/v1/admin/libraries").json()["items"]
    target_after = next(item for item in after if item["id"] == library_id)
    assert target_after["visibility"] == "restricted"
    assert target_after["allowedUserIds"] == []


# --------------------------------------------------------------------------- #
# Danmaku provider outage handling
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_danmaku_provider_outage_is_not_cached_and_stale_snapshot_is_kept():
    from solune.danmaku import DanmakuService
    from solune.plugins.registry import Registration

    calls = {"count": 0}
    state = {"fail": True}

    class Provider:
        async def fetch_comments(self, context: dict[str, Any]) -> list[dict[str, Any]]:
            calls["count"] += 1
            if state["fail"]:
                raise RuntimeError("provider down")
            return [{"time": 1.0, "text": "恢复后的弹幕"}]

    provider = Provider()
    registration = Registration(point="danmaku.provider", name="flaky", impl=provider, plugin_id="t")
    registry = SimpleNamespace(list=lambda point: [registration] if point == "danmaku.provider" else [])
    service = DanmakuService(SimpleNamespace(registry=registry))
    item = MediaItem(id="danmaku-outage", kind="movie", title="弹幕测试")

    first = await service.fetch(None, item)
    second = await service.fetch(None, item)
    assert first["cached"] is False and second["cached"] is False
    assert first["comments"] == [] and second["comments"] == []
    assert calls["count"] == 2

    state["fail"] = False
    recovered = await service.fetch(None, item)
    assert recovered["cached"] is False and recovered["count"] == 1
    assert calls["count"] == 3

    # A later outage must keep serving the last known-good snapshot instead of blanking it.
    state["fail"] = True
    stale = await service.fetch(None, item, refresh=True)
    assert stale["cached"] is True and stale["count"] == 1
    assert stale["comments"] == recovered["comments"]
    assert calls["count"] == 4
    again = await service.fetch(None, item)
    assert again["cached"] is True and again["count"] == 1
    assert calls["count"] == 4


# --------------------------------------------------------------------------- #
# Playback: maxWidth decision + HLS startup readiness
# --------------------------------------------------------------------------- #


def test_playback_decision_honors_max_width():
    from solune.models import MediaFile
    from solune.playback import BUILTIN_PROFILES, decide_playback

    profiles = {p["id"]: dict(p) for p in BUILTIN_PROFILES}
    file = MediaFile(
        id="wide-file",
        item_id="wide-item",
        storage_id="local",
        root_path="/media",
        rel_path="wide.mp4",
        width=1920,
        height=800,
        video_codec="h264",
        audio_codec="aac",
        container="mp4",
    )
    caps = {
        "containers": ["mp4"],
        "videoCodecs": ["h264"],
        "audioCodecs": ["aac"],
        "hls": True,
        "maxWidth": 1280,
        "maxHeight": 1080,
    }
    blocked = decide_playback(file, caps, {}, profiles)
    assert blocked["mode"] == "transcode"
    assert blocked["reasons"][0]["code"] == "resolution_limit"
    assert "1280" in blocked["reasons"][0]["detail"]

    wide_caps = {**caps, "maxWidth": 1920}
    direct = decide_playback(file, wide_caps, {}, profiles)
    assert direct["mode"] == "direct"


@pytest.mark.asyncio
async def test_wait_ready_requires_playable_segment(tmp_path):
    from solune.playback import TranscodeManager

    (tmp_path / "index.m3u8").write_text("#EXTM3U\n", encoding="utf-8")
    (tmp_path / "init.mp4").write_bytes(b"init")
    proc = SimpleNamespace(returncode=0)
    assert await TranscodeManager._wait_ready(tmp_path, proc, timeout_s=0.2) is False  # type: ignore[arg-type]

    (tmp_path / "seg_00001.m4s").write_bytes(b"")
    assert await TranscodeManager._wait_ready(tmp_path, proc, timeout_s=0.2) is False  # type: ignore[arg-type]

    (tmp_path / "seg_00001.m4s").write_bytes(b"segment")
    assert await TranscodeManager._wait_ready(tmp_path, proc, timeout_s=0.2) is True  # type: ignore[arg-type]
