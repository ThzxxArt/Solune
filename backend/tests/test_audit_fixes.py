"""Regression tests for findings from the full source/documentation audit."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path
from typing import Any

import pytest
from conftest import create_library_via_api, create_user_and_login, top_items
from PIL import Image
from sqlalchemy import select

from solune.metadata import MetadataService
from solune.models import MediaFile, MediaItem, Storage
from solune.plugins.registry import Registration
from solune.plugins.runtime import PluginDB
from solune_plugin_sdk import MetadataCandidate, MetadataQuery


def test_scraped_images_respect_parental_and_library_access(admin_client, movie_library):
    tc = admin_client
    ctx = tc.app.state.ctx
    item = movie_library["item"]
    library_id = movie_library["library"]["id"]
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (12, 34, 56)).save(buf, "JPEG")
    poster_key = ctx.images.import_bytes(buf.getvalue())

    async def attach() -> None:
        async with ctx.sessionmaker() as session:
            row = await session.get(MediaItem, item["id"])
            assert row is not None
            row.poster = poster_key
            await session.commit()

    tc.portal.call(attach)  # type: ignore[attr-defined]
    guest = create_user_and_login(tc, "auditguest", "auditguest-pass-1")
    headers = guest["headers"]
    try:
        # Anonymous visitors can still see public, non-age-restricted images.
        anon = tc.get(
            f"/api/v1/media/images/{poster_key}",
            params={"size": "md"},
            headers={"Authorization": ""},
        )
        assert anon.status_code == 200
        assert tc.get(f"/api/v1/media/images/{poster_key}", headers=headers).status_code == 200

        # A signed-in user with a parental limit must not bypass it via the content hash.
        tc.patch(f"/api/v1/admin/items/{item['id']}", json={"ageRating": 18})
        assert (
            tc.patch(
                "/api/v1/auth/me",
                headers=headers,
                json={"preferences": {"parentalMaxAge": 12}},
            ).status_code
            == 200
        )
        assert tc.get(f"/api/v1/media/images/{poster_key}", headers=headers).status_code == 404
        assert (
            tc.get(
                f"/api/v1/media/images/{poster_key}",
                params={"size": "md"},
                headers={"Authorization": ""},
            ).status_code
            == 404
        )
        # Admin bypasses the parental limit.
        assert tc.get(f"/api/v1/media/images/{poster_key}").status_code == 200

        # Cast portraits follow the accessibility of the items they are credited on.
        avatar_buf = io.BytesIO()
        Image.new("RGB", (48, 48), (99, 88, 77)).save(avatar_buf, "JPEG")
        avatar_key = ctx.images.import_bytes(avatar_buf.getvalue())

        async def attach_cast() -> None:
            from solune.models import MediaCredit, Person

            async with ctx.sessionmaker() as session:
                person = Person(name="测试演员", avatar=avatar_key)
                session.add(person)
                await session.flush()
                session.add(MediaCredit(item_id=item["id"], person_id=person.id, role="actor"))
                await session.commit()

        tc.portal.call(attach_cast)  # type: ignore[attr-defined]
        assert tc.get(f"/api/v1/media/images/{avatar_key}", headers=headers).status_code == 404
        assert tc.get(f"/api/v1/media/images/{avatar_key}").status_code == 200

        # Restricted libraries also hide scraped images even when the age limit is cleared.
        tc.patch(f"/api/v1/admin/items/{item['id']}", json={"ageRating": 0})
        tc.patch(
            "/api/v1/auth/me",
            headers=headers,
            json={"preferences": {"parentalMaxAge": 0}},
        )
        tc.patch(
            f"/api/v1/admin/libraries/{library_id}",
            json={"visibility": "restricted", "allowedUserIds": []},
        )
        assert tc.get(f"/api/v1/media/images/{poster_key}", headers=headers).status_code == 404
        tc.patch(
            f"/api/v1/admin/libraries/{library_id}",
            json={"visibility": "restricted", "allowedUserIds": [guest["user"]["id"]]},
        )
        assert tc.get(f"/api/v1/media/images/{poster_key}", headers=headers).status_code == 200
    finally:
        tc.patch(
            f"/api/v1/admin/libraries/{library_id}",
            json={"visibility": "public", "allowedUserIds": []},
        )
        tc.patch(f"/api/v1/admin/items/{item['id']}", json={"ageRating": 0})
        tc.delete(f"/api/v1/admin/users/{guest['user']['id']}")


def test_plugin_db_guard_blocks_comma_joins_and_temp_triggers():
    db = PluginDB("audit.demo", sessionmaker=None)
    assert db._prepare("SELECT a.id, b.id FROM {p}a a, {p}b b WHERE a.id = b.id")
    assert db._prepare("SELECT * FROM {p}notes WHERE id IN (SELECT id FROM {p}notes)")
    assert db._prepare("CREATE TEMP TABLE {p}scratch (id INTEGER PRIMARY KEY)")
    assert db._prepare("CREATE UNIQUE INDEX {p}idx_unique_title ON {p}notes (title)")
    for statement in (
        "SELECT * FROM {p}notes, users",
        "SELECT * FROM {p}notes n, main.libraries l",
        'SELECT * FROM {p}notes, "users"',
        "SELECT * FROM ({p}notes, users)",
        "SELECT * FROM ({p}notes, main.libraries)",
        "SELECT * FROM (({p}notes, users))",
        "CREATE UNIQUE INDEX idx_unique_title ON {p}notes (title)",
        "DROP INDEX ix_items_library_kind",
        "CREATE TEMP TRIGGER evil AFTER INSERT ON {p}notes BEGIN DELETE FROM users; END",
        "CREATE TEMP VIEW evil AS SELECT * FROM {p}notes",
        "CREATE TEMP TABLE stolen AS SELECT * FROM users",
        "DROP VIEW evil",
    ):
        with pytest.raises(PermissionError):
            db._prepare(statement)


def test_plugin_ui_assets_are_limited_to_declared_ui_files(admin_client):
    tc = admin_client
    ui = tc.get("/api/v1/plugins/ui").json()
    entry = next(p["entry"] for p in ui["plugins"] if p["id"] == "example.hello-ui")
    assert tc.get(entry).status_code == 200
    for blocked in (
        "/api/v1/plugins/example.hello-ui/ui/__init__.py",
        "/api/v1/plugins/example.hello-ui/ui/solune-plugin.toml",
        "/api/v1/plugins/example.hello-ui/ui/../pyproject.toml",
        "/api/v1/plugins/example.hello-ui/ui/.hidden.js",
    ):
        assert tc.get(blocked).status_code == 404, blocked


def test_metadata_malformed_candidates_are_ignored_not_fatal(bare_ctx):
    class BrokenProvider:
        name = "broken"

        async def search(self, query: MetadataQuery) -> list[Any]:
            return [
                {"external_id": "ok", "title": "正常候选", "year": "not-a-year", "score": "nope"},
                {"external_id": "bad", "title": "坏载荷", "payload": "not-a-dict"},
                "garbage",
            ]

        async def fetch(self, candidate: MetadataCandidate) -> None:
            return None

    bare_ctx.registry.add(
        Registration(
            point="metadata.provider",
            name="broken",
            impl=BrokenProvider(),
            meta={"kinds": ["movie"]},
            plugin_id="audit.broken",
            priority=50,
        )
    )

    service = MetadataService(bare_ctx)
    query = MetadataQuery(title="正常", kind="movie")
    results = asyncio.run(service.search(query))
    assert len(results) == 2
    assert all(candidate.provider == "broken" for candidate in results)
    assert results[0].year is None
    assert 0.0 <= results[0].score <= 1.0
    assert results[1].payload == {}
    assert service.candidate_from_payload("broken", {"year": "bad", "score": "bad"}).year is None


def test_poster_templates_accept_whitespace_tagline():
    from solune.posters import POSTER_TEMPLATES, render_share_poster

    for template in POSTER_TEMPLATES:
        data = render_share_poster(title="空白标语", tagline="   ", template=template["id"])
        assert data[:2] == b"\xff\xd8"


def test_intro_detection_keeps_durations_aligned_when_extraction_fails(admin_client, monkeypatch):
    from solune import intro_detect
    from solune.intro_detect import IntroDetectionService

    tc = admin_client
    service = IntroDetectionService(tc.app.state.ctx)
    calls = {"n": 0}
    frames = [[1.0, 0.0] for _ in range(10)]

    async def fake_sources(_session, _item):
        return [("e1", Path("/fake1"), 1000), ("e2", Path("/fake2"), 10000), ("e3", Path("/fake3"), 10000)]

    async def fake_chapters(*_args, **_kwargs):
        return {}

    async def fake_frames(*_args, **_kwargs):
        calls["n"] += 1
        # Call order per episode: head then tail. Episode 1's tail fails; episodes 2/3 succeed.
        if calls["n"] == 2:
            return []
        return frames

    class _Session:
        pass

    async def run():
        monkeypatch.setattr(service, "_episode_sources", fake_sources)
        monkeypatch.setattr(intro_detect, "probe_chapters", fake_chapters)
        monkeypatch.setattr(intro_detect, "extract_frames", fake_frames)
        return await service.detect(_Session(), MediaItem(kind="series", title="x"))  # type: ignore[arg-type]

    result = asyncio.run(run())
    assert result.outro is not None
    assert result.outro.end_ms == 10000
    assert result.outro.count == 2


def test_playback_container_skips_age_restricted_episodes(admin_client, series_library):
    tc = admin_client
    episodes = series_library["episodes"]
    series = series_library["series"]
    episode_one, episode_two = episodes[0]["id"], episodes[1]["id"]
    guest = create_user_and_login(tc, "playguest", "playguest-pass-1")
    headers = guest["headers"]
    try:
        tc.patch(f"/api/v1/admin/items/{episode_one}", json={"ageRating": 18})
        tc.patch("/api/v1/auth/me", headers=headers, json={"preferences": {"parentalMaxAge": 12}})
        caps = {"containers": ["mp4"], "videoCodecs": ["h264"], "audioCodecs": ["aac"]}
        decision = tc.post(
            "/api/v1/playback/decide",
            headers=headers,
            json={"itemId": series["id"], "capabilities": caps, "preferences": {}},
        )
        assert decision.status_code == 200, decision.text
        assert decision.json()["itemId"] == episode_two

        # The restricted sibling must not leak through the "next episode" preview either.
        tc.patch(f"/api/v1/admin/items/{episode_one}", json={"ageRating": 0})
        tc.patch(f"/api/v1/admin/items/{episode_two}", json={"ageRating": 18})
        decision_two = tc.post(
            "/api/v1/playback/decide",
            headers=headers,
            json={"itemId": episode_one, "capabilities": caps, "preferences": {}},
        )
        assert decision_two.status_code == 200
        assert decision_two.json()["next"] is None
    finally:
        tc.patch(f"/api/v1/admin/items/{episode_one}", json={"ageRating": 0})
        tc.patch(f"/api/v1/admin/items/{episode_two}", json={"ageRating": 0})
        tc.delete(f"/api/v1/admin/users/{guest['user']['id']}")


def test_library_path_removal_only_marks_matching_storage(admin_client, movie_library):
    tc = admin_client
    ctx = tc.app.state.ctx
    library = movie_library["library"]
    root = movie_library["root"]
    empty = tc.tmp_path / "audit-empty-root"  # type: ignore[attr-defined]
    empty.mkdir()

    async def seed_other_storage() -> None:
        async with ctx.sessionmaker() as session:
            session.add(Storage(id="local-alt", plugin_id="local", name="本地存储 2", config={}))
            from solune.models import Library

            session.add(Library(id="lib-alt", name="其他库", kind="movie"))
            session.add(MediaItem(id="item-alt", library_id="lib-alt", kind="movie", title="其他库电影"))
            await session.flush()
            session.add(
                MediaFile(
                    id="file-alt",
                    item_id="item-alt",
                    storage_id="local-alt",
                    root_path=str(root.resolve()),
                    rel_path="other.mp4",
                )
            )
            await session.commit()

    tc.portal.call(seed_other_storage)  # type: ignore[attr-defined]
    response = tc.patch(
        f"/api/v1/admin/libraries/{library['id']}",
        json={"paths": [{"rootPath": str(empty)}]},
    )
    assert response.status_code == 200, response.text

    async def states() -> dict[str, Any]:
        async with ctx.sessionmaker() as session:
            rows = (await session.execute(select(MediaFile))).scalars().all()
            return {row.id: row.missing_at for row in rows}

    state = tc.portal.call(states)  # type: ignore[attr-defined]
    assert state["file-alt"] is None
    assert any(value is not None for key, value in state.items() if key != "file-alt")


def test_overlapping_library_scan_skips_locations_owned_by_another_library(admin_client, movie_library):
    tc = admin_client
    overlapping, result = create_library_via_api(tc, "重叠电影库", "movie", movie_library["root"])
    assert result["failed"] == 0
    assert top_items(tc, overlapping["id"]) == []
    original_items = top_items(tc, movie_library["library"]["id"])
    assert [entry["id"] for entry in original_items] == [movie_library["item"]["id"]]


def test_repeated_share_request_rotates_token(admin_client, movie_library):
    tc = admin_client
    item = movie_library["item"]
    created = tc.post("/api/v1/me/collections", json={"name": "轮换分享片单"}).json()["collection"]
    tc.post(f"/api/v1/me/collections/{created['id']}/items", json={"itemId": item["id"]})
    first = tc.post(f"/api/v1/me/collections/{created['id']}/share").json()["shareToken"]
    second = tc.post(f"/api/v1/me/collections/{created['id']}/share").json()["shareToken"]
    assert first and second and first != second
    assert tc.get(f"/api/v1/shared/collections/{first}", headers={"Authorization": ""}).status_code == 404
    assert tc.get(f"/api/v1/shared/collections/{second}", headers={"Authorization": ""}).status_code == 200
    tc.delete(f"/api/v1/me/collections/{created['id']}/share")


def test_refresh_token_rotation_is_atomic_under_concurrency(admin_client):
    tc = admin_client
    tc.headers.pop("Authorization", None)
    login = tc.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "solune-admin-123", "deviceName": "race"},
    ).json()
    token = login["refreshToken"]

    async def run() -> list[int]:
        import httpx

        transport = httpx.ASGITransport(app=tc.app)  # type: ignore[attr-defined]
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            responses = await asyncio.gather(
                client.post("/api/v1/auth/refresh", json={"refreshToken": token}),
                client.post("/api/v1/auth/refresh", json={"refreshToken": token}),
            )
            return sorted(response.status_code for response in responses)

    assert asyncio.run(run()) == [200, 401]


def test_seed_demo_refuses_to_overwrite_without_force(tmp_path):
    script = Path(__file__).resolve().parents[2] / "scripts" / "seed_demo.py"
    namespace: dict[str, Any] = {"__name__": "seed_demo_audit", "__file__": str(script)}
    exec(compile(script.read_text(encoding="utf-8"), str(script), "exec"), namespace)
    existing = tmp_path / "media"
    existing.mkdir()
    (existing / "keep.txt").write_text("do not delete", encoding="utf-8")
    with pytest.raises(RuntimeError, match="--force"):
        namespace["build"](existing)
    assert (existing / "keep.txt").read_text(encoding="utf-8") == "do not delete"
