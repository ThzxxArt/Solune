"""Regression tests for the v0.1.17 interface and query hardening."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from solune import access
from solune.models import Library, MediaItem, User, utcnow


def _user(
    user_id: str,
    *,
    role: str = "user",
    parental_max_age: int = 0,
) -> User:
    return User(
        id=user_id,
        username=f"user_{user_id}",
        display_name=f"User {user_id}",
        password_hash="x",
        role=role,
        preferences={"parentalMaxAge": parental_max_age},
    )


@pytest.mark.asyncio
async def test_batch_accessible_filters_match_item_accessible(bare_ctx) -> None:
    async with bare_ctx.sessionmaker() as session:
        session.add_all(
            [
                Library(id="pub", name="公开库", kind="movie", visibility="public", allowed_user_ids=[]),
                Library(
                    id="restricted",
                    name="受限库",
                    kind="movie",
                    visibility="restricted",
                    allowed_user_ids=["allowed"],
                ),
                _user("admin", role="admin"),
                _user("member", parental_max_age=0),
                _user("kid", parental_max_age=12),
                _user("allowed", parental_max_age=0),
                MediaItem(
                    id="pub-movie",
                    kind="movie",
                    library_id="pub",
                    title="公开电影",
                    age_rating=0,
                ),
                MediaItem(
                    id="pub-age12",
                    kind="movie",
                    library_id="pub",
                    title="十二岁电影",
                    age_rating=12,
                ),
                MediaItem(
                    id="pub-age18",
                    kind="movie",
                    library_id="pub",
                    title="十八岁电影",
                    age_rating=18,
                ),
                MediaItem(
                    id="deleted",
                    kind="movie",
                    library_id="pub",
                    title="已删除",
                    deleted_at=utcnow(),
                ),
                MediaItem(
                    id="restricted-movie",
                    kind="movie",
                    library_id="restricted",
                    title="受限电影",
                    age_rating=0,
                ),
                MediaItem(
                    id="series-18",
                    kind="series",
                    library_id="pub",
                    title="成人剧集",
                    age_rating=18,
                ),
                MediaItem(
                    id="season-0",
                    kind="series.season",
                    library_id="pub",
                    parent_id="series-18",
                    series_id="series-18",
                    title="第一季",
                    age_rating=0,
                ),
                MediaItem(
                    id="episode-0",
                    kind="series.episode",
                    library_id="pub",
                    parent_id="season-0",
                    series_id="series-18",
                    title="第一集",
                    age_rating=0,
                ),
                MediaItem(
                    id="orphan-root",
                    kind="movie",
                    library_id=None,
                    title="无媒体库条目",
                    age_rating=6,
                ),
            ]
        )
        await session.commit()

    async with bare_ctx.sessionmaker() as session:
        admin = await session.get(User, "admin")
        member = await session.get(User, "member")
        kid = await session.get(User, "kid")
        allowed = await session.get(User, "allowed")
        all_items = list((await session.execute(select(MediaItem).order_by(MediaItem.id))).scalars().all())

        cases: list[tuple[User | None, bool]] = [
            (admin, False),
            (member, False),
            (kid, False),
            (allowed, False),
            (None, False),
            (None, True),
            (admin, True),
        ]
        for viewer, public_only in cases:
            expected = [
                item.id
                for item in all_items
                if await access.item_accessible(session, item, viewer, public_only=public_only)
            ]
            conditions = await access.accessible_item_conditions(session, viewer, public_only=public_only)
            rows = (
                (await session.execute(select(MediaItem).where(*conditions).order_by(MediaItem.id)))
                .scalars()
                .all()
            )
            assert [row.id for row in rows] == expected
            filtered = await access.filter_accessible_items(
                session, all_items, viewer, public_only=public_only
            )
            assert [row.id for row in filtered] == expected

        # Empty input short-circuits without querying.
        assert await access.filter_accessible_items(session, [], member) == []

        # Every library restricted and inaccessible: only library-less items remain.
        for library in (await session.execute(select(Library))).scalars().all():
            library.visibility = "restricted"
            library.allowed_user_ids = []
        await session.commit()
        rows = (
            (
                await session.execute(
                    select(MediaItem.id).where(*(await access.accessible_item_conditions(session, member)))
                )
            )
            .scalars()
            .all()
        )
        assert rows == ["orphan-root"]

        for viewer, public_only in ((None, True), (admin, True)):
            conditions = await access.accessible_item_conditions(session, viewer, public_only=public_only)
            rows = (await session.execute(select(MediaItem.id).where(*conditions))).scalars().all()
            assert rows == ["orphan-root"]


def test_admin_library_path_validation_and_exclude_bounds(admin_client) -> None:
    tc = admin_client
    root = tc.tmp_path / "valid-library-root"  # type: ignore[attr-defined]
    root.mkdir()

    malformed = tc.post(
        "/api/v1/admin/libraries",
        json={"name": "坏路径", "kind": "movie", "paths": [{"rootPath": "bad\u0000path"}]},
    )
    assert malformed.status_code == 422
    assert malformed.json()["error"]["code"] == "invalid_path"

    too_many_paths = tc.post(
        "/api/v1/admin/libraries",
        json={
            "name": "路径过多",
            "kind": "movie",
            "paths": [{"rootPath": str(root)} for _ in range(65)],
        },
    )
    assert too_many_paths.status_code == 422
    assert too_many_paths.json()["error"]["code"] == "validation_error"

    too_many_excludes = tc.post(
        "/api/v1/admin/libraries",
        json={
            "name": "排除过多",
            "kind": "movie",
            "paths": [{"rootPath": str(root), "exclude": [f"p{i}" for i in range(201)]}],
        },
    )
    assert too_many_excludes.status_code == 422
    assert too_many_excludes.json()["error"]["code"] == "validation_error"

    long_pattern = "p" * 300
    created = tc.post(
        "/api/v1/admin/libraries",
        json={
            "name": "边界库",
            "kind": "movie",
            "paths": [
                {
                    "rootPath": str(root),
                    "exclude": ["  *.tmp  ", "*.tmp", "", "   ", long_pattern],
                }
            ],
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["library"]["paths"][0]["exclude"] == ["*.tmp", "p" * 256]


def test_personal_api_key_limit(admin_client, monkeypatch) -> None:
    from solune.api import auth as auth_api

    monkeypatch.setattr(auth_api, "MAX_API_KEYS_PER_USER", 2)
    tc = admin_client
    created_ids: list[str] = []
    for index in range(2):
        created = tc.post("/api/v1/auth/me/api-keys", json={"name": f"脚本 {index}"})
        assert created.status_code == 200, created.text
        created_ids.append(created.json()["id"])

    limited = tc.post("/api/v1/auth/me/api-keys", json={"name": "超限脚本"})
    assert limited.status_code == 422
    assert limited.json()["error"]["code"] == "api_key_limit"
    assert "2" in limited.json()["error"]["message"]

    assert tc.delete(f"/api/v1/auth/me/api-keys/{created_ids[0]}").status_code == 200
    recovered = tc.post("/api/v1/auth/me/api-keys", json={"name": "替换脚本"})
    assert recovered.status_code == 200, recovered.text
