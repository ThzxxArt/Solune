"""v0.1.24 batching, concurrency and media-availability regression tests."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from conftest import create_user_and_login
from sqlalchemy import event, select

from solune.api.media import _extract_embedded_subtitle, _image_key_accessible
from solune.jobs import JobQueue
from solune.models import (
    Library,
    MediaCredit,
    MediaFile,
    MediaItem,
    MediaStream,
    Person,
    PlaybackState,
    Subscription,
    User,
    new_id,
    utcnow,
)
from solune_plugin_sdk import Registration
from solune_plugin_sdk.storage import RemoteCacheBackend, RemoteFile


class QueryCounter:
    """Count SQL statements executed on an AsyncEngine while inside the context."""

    def __init__(self, engine) -> None:
        self.engine = engine
        self.count = 0

    def _before(self, *_args, **_kwargs) -> None:
        self.count += 1

    def __enter__(self) -> QueryCounter:
        event.listen(self.engine.sync_engine, "before_cursor_execute", self._before)
        return self

    def __exit__(self, *_exc) -> None:
        event.remove(self.engine.sync_engine, "before_cursor_execute", self._before)


def test_series_detail_batches_season_counts(admin_client, series_library) -> None:
    tc = admin_client
    series = series_library["series"]
    season = series_library["season"]
    episodes = series_library["episodes"]
    season_kind = series["children"][0]["kind"]
    episode_kind = episodes[0]["kind"]

    marked = tc.post(
        "/api/v1/playback/progress",
        json={
            "itemId": episodes[0]["id"],
            "positionMs": 1000,
            "durationMs": 2000,
            "finished": True,
        },
    )
    assert marked.status_code == 200, marked.text
    detail = tc.get(f"/api/v1/items/{series['id']}").json()["item"]
    season_brief = next(child for child in detail["children"] if child["id"] == season["id"])
    assert season_brief["extra"]["episodeCount"] == 2
    assert season_brief["extra"]["watchedCount"] == 1

    user_id = tc.get("/api/v1/auth/me").json()["user"]["id"]
    with QueryCounter(tc.app.state.ctx.engine) as baseline:
        first = tc.get(f"/api/v1/items/{series['id']}")
    assert first.status_code == 200

    async def add_seasons() -> None:
        async with tc.app.state.ctx.sessionmaker() as session:
            for index in range(2, 6):
                season_id = new_id()
                session.add(
                    MediaItem(
                        id=season_id,
                        library_id=series["libraryId"],
                        parent_id=series["id"],
                        series_id=series["id"],
                        kind=season_kind,
                        season_number=index,
                        title=f"第 {index} 季",
                        sort_index=float(10 + index),
                        status="ready",
                    )
                )
                for ep_index in (1, 2):
                    episode_id = new_id()
                    session.add(
                        MediaItem(
                            id=episode_id,
                            library_id=series["libraryId"],
                            parent_id=season_id,
                            series_id=series["id"],
                            kind=episode_kind,
                            season_number=index,
                            episode_number=ep_index,
                            title=f"S{index:02d}E{ep_index:02d}",
                            sort_index=float(ep_index),
                            status="ready",
                        )
                    )
                    if ep_index == 2:
                        session.add(
                            PlaybackState(
                                user_id=user_id,
                                item_id=episode_id,
                                position_ms=1000,
                                duration_ms=2000,
                                finished=True,
                                play_count=1,
                            )
                        )
            await session.commit()

    tc.portal.call(add_seasons)
    with QueryCounter(tc.app.state.ctx.engine) as expanded:
        second = tc.get(f"/api/v1/items/{series['id']}")
    assert second.status_code == 200
    # Stat queries stay constant regardless of the number of seasons.
    assert expanded.count == baseline.count
    children = second.json()["item"]["children"]
    assert len(children) == 5
    for child in children:
        assert child["extra"]["episodeCount"] == 2
        assert child["extra"]["watchedCount"] == 1


def test_subscriptions_batch_visibility_and_keep_order(admin_client) -> None:
    tc = admin_client
    guest = create_user_and_login(tc, "subscriber", "subscriber-pass-123")
    guest_id = guest["user"]["id"]
    admin_id = tc.get("/api/v1/auth/me").json()["user"]["id"]
    base = datetime.now(UTC)

    async def seed() -> list[str]:
        async with tc.app.state.ctx.sessionmaker() as session:
            guest_row = await session.get(User, guest_id)
            guest_row.preferences = {"parentalMaxAge": 12}
            public_lib = Library(
                id=new_id(), name="公开剧集库", kind="series", visibility="public", allowed_user_ids=[]
            )
            restricted_lib = Library(
                id=new_id(), name="受限剧集库", kind="series", visibility="restricted", allowed_user_ids=[]
            )
            session.add_all([public_lib, restricted_lib])
            titles: list[str] = []
            public_ids: list[str] = []
            for index in range(5):
                item = MediaItem(
                    id=new_id(),
                    library_id=public_lib.id,
                    kind="series",
                    title=f"公开剧 {index}",
                    status="ready",
                )
                session.add(item)
                titles.append(item.title)
                public_ids.append(item.id)
                session.add(
                    Subscription(
                        user_id=guest_id,
                        series_id=item.id,
                        created_at=base - timedelta(minutes=index),
                    )
                )
            restricted = MediaItem(
                id=new_id(), library_id=restricted_lib.id, kind="series", title="受限剧", status="ready"
            )
            adult = MediaItem(
                id=new_id(),
                library_id=public_lib.id,
                kind="series",
                title="成年剧",
                age_rating=18,
                status="ready",
            )
            deleted = MediaItem(
                id=new_id(),
                library_id=public_lib.id,
                kind="series",
                title="已删除剧",
                status="ready",
                deleted_at=utcnow(),
            )
            session.add_all([restricted, adult, deleted])
            for index, item in enumerate((restricted, adult, deleted), start=10):
                session.add(
                    Subscription(
                        user_id=guest_id,
                        series_id=item.id,
                        created_at=base - timedelta(minutes=index),
                    )
                )
            session.add(Subscription(user_id=admin_id, series_id=public_ids[0], created_at=base))
            await session.commit()
            return titles

    titles = tc.portal.call(seed)
    saved_auth = tc.headers.get("Authorization")
    tc.headers["Authorization"] = guest["headers"]["Authorization"]
    try:
        with QueryCounter(tc.app.state.ctx.engine) as baseline:
            first = tc.get("/api/v1/me/subscriptions")
        assert first.status_code == 200, first.text
        paylaod = first.json()
        assert paylaod["total"] == 5
        assert [entry["series"]["title"] for entry in paylaod["items"]] == titles

        async def add_more() -> None:
            async with tc.app.state.ctx.sessionmaker() as session:
                library = (
                    (await session.execute(select(Library).where(Library.name == "公开剧集库")))
                    .scalars()
                    .first()
                )
                for index in range(5, 10):
                    item = MediaItem(
                        id=new_id(),
                        library_id=library.id,
                        kind="series",
                        title=f"公开剧 {index}",
                        status="ready",
                    )
                    session.add(item)
                    await session.flush()
                    session.add(
                        Subscription(
                            user_id=guest_id,
                            series_id=item.id,
                            created_at=base - timedelta(minutes=index),
                        )
                    )
                await session.commit()

        tc.portal.call(add_more)
        with QueryCounter(tc.app.state.ctx.engine) as expanded:
            second = tc.get("/api/v1/me/subscriptions")
        assert second.status_code == 200
        assert expanded.count == baseline.count
        items = second.json()["items"]
        assert len(items) == 10
        assert [entry["series"]["title"] for entry in items[:5]] == titles
        assert [entry["series"]["title"] for entry in items[5:]] == [
            f"公开剧 {index}" for index in range(5, 10)
        ]
    finally:
        if saved_auth is not None:
            tc.headers["Authorization"] = saved_auth


def test_collections_list_batches_and_import_matches_in_batch(admin_client) -> None:
    tc = admin_client
    guest = create_user_and_login(tc, "collab", "collab-pass-123")
    admin_id = tc.get("/api/v1/auth/me").json()["user"]["id"]
    guest_id = guest["user"]["id"]

    async def seed_items() -> dict[str, str]:
        async with tc.app.state.ctx.sessionmaker() as session:
            library = Library(
                id=new_id(), name="片单库", kind="movie", visibility="public", allowed_user_ids=[]
            )
            session.add(library)
            ids: dict[str, str] = {}
            for index, title in enumerate(["Alpha", "Beta", "Gamma", "Delta"]):
                item = MediaItem(
                    id=new_id(),
                    library_id=library.id,
                    kind="movie",
                    title=title,
                    year=2020 + index,
                    poster=(f"{index + 1:x}" * 24) if title == "Beta" else None,
                    status="ready",
                )
                session.add(item)
                ids[title] = item.id
            await session.commit()
            return ids

    items = tc.portal.call(seed_items)
    created = [
        tc.post("/api/v1/me/collections", json={"name": "片单一", "description": "一"}).json()["collection"],
        tc.post("/api/v1/me/collections", json={"name": "片单二", "description": ""}).json()["collection"],
        tc.post("/api/v1/me/collections", json={"name": "片单三", "description": ""}).json()["collection"],
    ]
    c1, c2, _c3 = created
    for item_id in (items["Alpha"], items["Beta"]):
        assert (
            tc.post(f"/api/v1/me/collections/{c1['id']}/items", json={"itemId": item_id}).status_code == 200
        )
    for item_id in (items["Beta"], items["Gamma"]):
        assert (
            tc.post(f"/api/v1/me/collections/{c2['id']}/items", json={"itemId": item_id}).status_code == 200
        )
    assert tc.post(f"/api/v1/me/collections/{c1['id']}/share").status_code == 200
    assert (
        tc.post(f"/api/v1/me/collections/{c1['id']}/collaborators", json={"username": "collab"}).status_code
        == 200
    )

    with QueryCounter(tc.app.state.ctx.engine) as baseline:
        listed = tc.get("/api/v1/me/collections", params={"itemId": items["Beta"]})
    assert listed.status_code == 200, listed.text
    entries = {entry["id"]: entry for entry in listed.json()["items"]}
    first = entries[c1["id"]]
    assert first["role"] == "owner"
    assert first["shared"] is True
    assert first["shareToken"]
    assert first["sharePath"].startswith("/shared/collections/")
    assert first["itemCount"] == 2
    assert [item["title"] for item in first["items"]] == ["Alpha", "Beta"]
    assert first["cover"] == f"{2:x}" * 24
    assert first["contains"] is True
    assert first["owner"]["id"] == admin_id
    assert [entry["username"] for entry in first["collaborators"]] == ["collab"]
    assert entries[c2["id"]]["contains"] is True
    assert entries[c2["id"]]["shareToken"] is None
    assert "sharePath" not in entries[c2["id"]]
    assert entries[_c3["id"]]["contains"] is False

    # A collaborator sees only shared collections, with editable role and no share secrets.
    saved_auth = tc.headers.get("Authorization")
    tc.headers["Authorization"] = guest["headers"]["Authorization"]
    try:
        collaborator_list = tc.get("/api/v1/me/collections")
        assert collaborator_list.status_code == 200
        guest_entries = collaborator_list.json()["items"]
        assert [entry["id"] for entry in guest_entries] == [c1["id"]]
        assert guest_entries[0]["role"] == "editor"
        assert "shareToken" not in guest_entries[0]
        assert guest_entries[0]["items"] and guest_entries[0]["owner"]["id"] == admin_id
    finally:
        if saved_auth is not None:
            tc.headers["Authorization"] = saved_auth

    for index in range(4):
        extra = tc.post(
            "/api/v1/me/collections", json={"name": f"扩展片单 {index}", "description": ""}
        ).json()["collection"]
        assert (
            tc.post(
                f"/api/v1/me/collections/{extra['id']}/items", json={"itemId": items["Delta"]}
            ).status_code
            == 200
        )
    with QueryCounter(tc.app.state.ctx.engine) as expanded:
        more = tc.get("/api/v1/me/collections", params={"itemId": items["Beta"]})
    assert more.status_code == 200
    assert expanded.count == baseline.count
    assert len(more.json()["items"]) == 7

    async def seed_import_items() -> dict[str, str]:
        async with tc.app.state.ctx.sessionmaker() as session:
            library = Library(
                id=new_id(), name="导入库", kind="movie", visibility="public", allowed_user_ids=[]
            )
            restricted = Library(
                id=new_id(), name="导入受限库", kind="movie", visibility="restricted", allowed_user_ids=[]
            )
            session.add_all([library, restricted])
            seeded: dict[str, str] = {}
            for index in range(15):
                item = MediaItem(
                    id=new_id(),
                    library_id=library.id,
                    kind="movie",
                    title=f"Import {index}",
                    year=2020 + (index % 3),
                    status="ready",
                )
                session.add(item)
                seeded[f"Import {index}"] = item.id
            movie_same = MediaItem(
                id=new_id(),
                library_id=library.id,
                kind="movie",
                title="Same Title",
                year=2020,
                status="ready",
            )
            series_same = MediaItem(
                id=new_id(),
                library_id=library.id,
                kind="series",
                title="Same Title",
                year=2021,
                status="ready",
            )
            restricted_item = MediaItem(
                id=new_id(), library_id=restricted.id, kind="movie", title="Restricted", status="ready"
            )
            session.add_all([movie_same, series_same, restricted_item])
            await session.commit()
            seeded["SameMovie"] = movie_same.id
            seeded["SameSeries"] = series_same.id
            seeded["Restricted"] = restricted_item.id
            return seeded

    import_items = tc.portal.call(seed_import_items)
    payload: list[dict] = []
    expected_titles: list[str] = []
    for index in range(15):
        if index % 2 == 0:
            payload.append({"itemId": import_items[f"Import {index}"], "title": "ignored"})
        else:
            payload.append({"title": f"import {index}"})
        expected_titles.append(f"Import {index}")
    # Case-insensitive title matching with kind / year filters.
    payload.append({"title": "same title", "kind": "series"})
    expected_titles.append("Same Title")
    payload.append({"title": "SAME TITLE", "kind": "movie", "year": 2020})
    expected_titles.append("Same Title")
    payload.append({"title": "Same Title", "kind": "movie", "year": 2021})
    # Duplicates, a missing title and an explicit ID must not add entries or reorder the rest.
    payload.append({"itemId": import_items["Import 0"], "title": "Import 0"})
    payload.append({"title": "does not exist"})
    payload.append({"itemId": "missing-id", "title": "Import 3"})
    assert len(payload) == 21

    with QueryCounter(tc.app.state.ctx.engine) as import_queries:
        imported = tc.post(
            "/api/v1/me/collections/import",
            json={"name": "批量导入", "description": "d", "items": payload},
        )
    assert imported.status_code == 200, imported.text
    assert import_queries.count <= 25
    body = imported.json()
    assert body["matched"] == len(expected_titles)
    assert body["itemsTotal"] == len(payload)
    assert [item["title"] for item in body["collection"]["items"]] == expected_titles
    persisted = tc.get(f"/api/v1/me/collections/{body['collection']['id']}").json()["collection"]
    assert [item["title"] for item in persisted["items"]] == expected_titles

    # Visibility still applies to batch-matched imports for a restricted guest.
    tc.headers["Authorization"] = guest["headers"]["Authorization"]
    try:
        denied = tc.post(
            "/api/v1/me/collections/import",
            json={
                "name": "受限导入",
                "items": [
                    {"itemId": import_items["Restricted"], "title": "Restricted"},
                    {"title": "Import 0"},
                ],
            },
        )
        assert denied.status_code == 200
        assert denied.json()["matched"] == 1
        assert [item["title"] for item in denied.json()["collection"]["items"]] == ["Import 0"]
    finally:
        if saved_auth is not None:
            tc.headers["Authorization"] = saved_auth
    assert guest_id != admin_id


async def test_image_access_batches_visibility_and_person_credits(bare_ctx) -> None:
    key_shared = "a" * 24
    key_restricted = "b" * 24
    key_adult = "c" * 24
    key_many = "d" * 24
    key_avatar_public = "e" * 24
    key_avatar_restricted = "f" * 24

    async with bare_ctx.sessionmaker() as session:
        admin = User(
            id=new_id(),
            username="img_admin",
            display_name="管理员",
            password_hash="x",
            role="admin",
            preferences={},
        )
        guest = User(
            id=new_id(),
            username="img_guest",
            display_name="访客",
            password_hash="x",
            role="user",
            preferences={"parentalMaxAge": 12},
        )
        public_lib = Library(
            id=new_id(), name="公开图片库", kind="movie", visibility="public", allowed_user_ids=[]
        )
        restricted_lib = Library(
            id=new_id(), name="受限图片库", kind="movie", visibility="restricted", allowed_user_ids=[]
        )
        session.add_all([admin, guest, public_lib, restricted_lib])
        await session.flush()
        public_item = MediaItem(
            id=new_id(),
            library_id=public_lib.id,
            kind="movie",
            title="公开条目",
            poster=key_shared,
            status="ready",
        )
        restricted_item = MediaItem(
            id=new_id(),
            library_id=restricted_lib.id,
            kind="movie",
            title="受限条目",
            poster=key_shared,
            backdrop=key_restricted,
            status="ready",
        )
        adult_item = MediaItem(
            id=new_id(),
            library_id=public_lib.id,
            kind="movie",
            title="成年条目",
            poster=key_adult,
            age_rating=18,
            status="ready",
        )
        many_items = [
            MediaItem(
                id=new_id(),
                library_id=public_lib.id,
                kind="movie",
                title=f"多引用 {index}",
                poster=key_many,
                status="ready",
            )
            for index in range(12)
        ]
        person_public = Person(id=new_id(), name="公开演员", avatar=key_avatar_public)
        person_restricted = Person(id=new_id(), name="受限演员", avatar=key_avatar_restricted)
        session.add_all(
            [public_item, restricted_item, adult_item, *many_items, person_public, person_restricted]
        )
        await session.flush()
        session.add_all(
            [
                MediaCredit(item_id=public_item.id, person_id=person_public.id, role="actor"),
                MediaCredit(item_id=restricted_item.id, person_id=person_restricted.id, role="actor"),
            ]
        )
        await session.commit()

    async def check() -> dict[str, bool]:
        async with bare_ctx.sessionmaker() as session:
            admin_row = await session.get(User, admin.id)
            guest_row = await session.get(User, guest.id)
            return {
                "shared_anon": await _image_key_accessible(session, key_shared, None),
                "shared_guest": await _image_key_accessible(session, key_shared, guest_row),
                "shared_admin": await _image_key_accessible(session, key_shared, admin_row),
                "restricted_anon": await _image_key_accessible(session, key_restricted, None),
                "restricted_guest": await _image_key_accessible(session, key_restricted, guest_row),
                "restricted_admin": await _image_key_accessible(session, key_restricted, admin_row),
                "adult_anon": await _image_key_accessible(session, key_adult, None),
                "adult_guest": await _image_key_accessible(session, key_adult, guest_row),
                "adult_admin": await _image_key_accessible(session, key_adult, admin_row),
                "avatar_public_anon": await _image_key_accessible(session, key_avatar_public, None),
                "avatar_restricted_anon": await _image_key_accessible(session, key_avatar_restricted, None),
                "avatar_restricted_guest": await _image_key_accessible(
                    session, key_avatar_restricted, guest_row
                ),
                "avatar_restricted_admin": await _image_key_accessible(
                    session, key_avatar_restricted, admin_row
                ),
            }

    results = await check()
    assert results == {
        "shared_anon": True,
        "shared_guest": True,
        "shared_admin": True,
        "restricted_anon": False,
        "restricted_guest": False,
        "restricted_admin": True,
        "adult_anon": False,
        "adult_guest": False,
        "adult_admin": True,
        "avatar_public_anon": True,
        "avatar_restricted_anon": False,
        "avatar_restricted_guest": False,
        "avatar_restricted_admin": True,
    }

    async def count_for(key: str) -> int:
        async with bare_ctx.sessionmaker() as session:
            with QueryCounter(bare_ctx.engine) as counter:
                assert await _image_key_accessible(session, key, None) is True
            return counter.count

    async def count_for_many() -> int:
        async with bare_ctx.sessionmaker() as session:
            with QueryCounter(bare_ctx.engine) as counter:
                assert await _image_key_accessible(session, key_many, None) is True
            return counter.count

    assert await count_for(key_shared) == await count_for_many()


@pytest.mark.asyncio
async def test_embedded_subtitle_extraction_is_single_flight(bare_ctx, tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "movie.mkv"
    source.write_bytes(b"fake")
    cache_path = tmp_path / "sub.vtt"
    calls = 0

    class FakeStream:
        def __init__(self, payload: bytes) -> None:
            self.payload = payload
            self.sent = False

        async def read(self, _size: int) -> bytes:
            if self.sent:
                return b""
            self.sent = True
            return self.payload

    class FakeProcess:
        def __init__(self, payload: bytes) -> None:
            self.stdout = FakeStream(payload)
            self.returncode = 0
            self.pid = 4321
            self.killed = False

        async def wait(self) -> int:
            return 0

        def kill(self) -> None:
            self.killed = True

    async def fake_exec(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return FakeProcess(b"WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nhello\n")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    results = await asyncio.gather(
        *(_extract_embedded_subtitle(bare_ctx, source, 0, cache_path) for _ in range(5))
    )
    assert all(result and "hello" in result for result in results)
    assert calls == 1
    assert cache_path.is_file()
    cached = await _extract_embedded_subtitle(bare_ctx, source, 0, cache_path)
    assert cached == results[0]
    assert calls == 1


def test_missing_media_rejects_photo_and_subtitle(admin_client) -> None:
    tc = admin_client
    root = tc.tmp_path / "missing-media"  # type: ignore[attr-defined]
    root.mkdir()
    (root / "photo.jpg").write_bytes(b"fake-jpeg-data")
    (root / "movie.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")
    photo_item_id = new_id()
    photo_file_id = new_id()
    movie_item_id = new_id()
    movie_file_id = new_id()
    stream_id = new_id()

    async def seed() -> None:
        async with tc.app.state.ctx.sessionmaker() as session:
            session.add(MediaItem(id=photo_item_id, kind="photo.image", title="测试照片", status="ready"))
            session.add(MediaItem(id=movie_item_id, kind="movie", title="测试电影", status="ready"))
            await session.flush()
            session.add(
                MediaFile(
                    id=photo_file_id,
                    item_id=photo_item_id,
                    storage_id="local",
                    root_path=str(root),
                    rel_path="photo.jpg",
                    size=15,
                    mtime=1.0,
                )
            )
            session.add(
                MediaFile(
                    id=movie_file_id,
                    item_id=movie_item_id,
                    storage_id="local",
                    root_path=str(root),
                    rel_path="movie.mp4",
                    size=10,
                    mtime=1.0,
                )
            )
            await session.flush()
            session.add(
                MediaStream(
                    id=stream_id,
                    file_id=movie_file_id,
                    idx=2,
                    kind="subtitle",
                    codec="srt",
                    format="srt",
                    language="zh-Hans",
                    is_external=True,
                    path="movie.srt",
                )
            )
            await session.commit()

    tc.portal.call(seed)
    assert tc.get(f"/api/v1/media/photos/{photo_file_id}", params={"size": "orig"}).status_code == 200
    subtitle = tc.get(f"/api/v1/media/subtitles/{stream_id}")
    assert subtitle.status_code == 200
    assert "WEBVTT" in subtitle.text

    async def mark_missing() -> None:
        async with tc.app.state.ctx.sessionmaker() as session:
            for file_id in (photo_file_id, movie_file_id):
                row = await session.get(MediaFile, file_id)
                row.missing_at = utcnow()
            await session.commit()

    tc.portal.call(mark_missing)
    photo = tc.get(f"/api/v1/media/photos/{photo_file_id}", params={"size": "orig"})
    assert photo.status_code == 404
    assert photo.json()["error"]["code"] == "image_not_found"
    assert tc.get(f"/api/v1/media/subtitles/{stream_id}").status_code == 404
    translated = tc.post(f"/api/v1/media/subtitles/{stream_id}/translate", json={"targetLanguage": "zh-Hans"})
    assert translated.status_code == 404


@pytest.mark.asyncio
async def test_job_queue_does_not_lose_wakeup_submitted_during_claim(bare_ctx, monkeypatch) -> None:
    queue = JobQueue(bare_ctx.sessionmaker, bare_ctx.events)
    done = asyncio.Event()

    async def handler(_payload, _ctx):
        done.set()
        return {"ok": True}

    queue.tasks.register("wake.test", handler, plugin_id="test", queue="scan")
    original_claim = queue._claim
    first_started = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def fake_claim(queue_name: str):
        nonlocal calls
        if queue_name == "scan":
            calls += 1
            if calls == 1:
                first_started.set()
                await release.wait()
                # Simulate a read that started before the concurrent submit and saw no job.
                return None
        return await original_claim(queue_name)

    monkeypatch.setattr(queue, "_claim", fake_claim)
    await queue.start()
    try:
        await asyncio.wait_for(first_started.wait(), timeout=2.0)
        submitted = await queue.submit("wake.test", {}, queue="scan")
        release.set()
        await asyncio.wait_for(done.wait(), timeout=0.4)
        stored = await queue.get(submitted.id)
        for _ in range(50):
            if stored is not None and stored.status == "succeeded":
                break
            await asyncio.sleep(0.01)
            stored = await queue.get(submitted.id)
        assert stored is not None and stored.status == "succeeded"
    finally:
        await queue.stop()
        await bare_ctx.events.stop()


def test_remote_cache_concurrent_download_is_deduplicated(tmp_path: Path) -> None:
    class SlowRemote(RemoteCacheBackend):
        plugin_id = "test.remote"

        def __init__(self, config: dict | None, *, cache_root: Path, storage_id: str = "remote") -> None:
            super().__init__(config, cache_root=cache_root, storage_id=storage_id)
            self.calls = 0
            self.calls_lock = threading.Lock()

        def list_remote(self, root_path: str) -> list[RemoteFile]:
            return [RemoteFile(rel_path="movie.mp4", remote_id="remote-1", size=5, mtime=100.0)]

        def remote_exists(self, root_path: str) -> bool:
            return True

        def download_remote(
            self,
            remote_id: str,
            root_path: str,
            rel_path: str,
            local_path: Path,
            *,
            max_bytes: int | None = None,
        ) -> None:
            with self.calls_lock:
                self.calls += 1
            time.sleep(0.05)
            Path(local_path).write_bytes(b"video")

    root = "/remote/root"
    backend = SlowRemote({}, cache_root=tmp_path / "resolve-cache")
    entry_key = f"{backend._root_hash(root)}:movie.mp4"
    backend._manifest[entry_key] = {"size": 5, "mtime": 100.0, "remote_id": "remote-1"}
    backend._save_manifest()
    barrier = threading.Barrier(4)

    def resolve() -> Path:
        barrier.wait()
        return backend.resolve(root, "movie.mp4")

    with ThreadPoolExecutor(max_workers=4) as pool:
        paths = list(pool.map(lambda _index: resolve(), range(4)))
    assert backend.calls == 1
    assert all(path.read_bytes() == b"video" for path in paths)

    walk_backend = SlowRemote({}, cache_root=tmp_path / "walk-cache")
    barrier = threading.Barrier(4)

    def walk() -> list:
        barrier.wait()
        return list(walk_backend.walk(root, {"mp4"}))

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _index: walk(), range(4)))
    assert walk_backend.calls == 1
    assert all(len(entries) == 1 and entries[0].rel_path == "movie.mp4" for entries in results)
    manifest = json.loads((tmp_path / "walk-cache" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest[f"{walk_backend._root_hash(root)}:movie.mp4"]["size"] == 5


def test_similar_items_scores_candidates_concurrently(admin_client) -> None:
    tc = admin_client

    class SlowScorer:
        def __init__(self) -> None:
            self.active = 0
            self.max_active = 0

        async def score(self, base: dict, candidate: dict) -> float:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            await asyncio.sleep(0.02)
            self.active -= 1
            return 2.0

    scorer = SlowScorer()
    tc.app.state.ctx.registry.add(
        Registration(
            point="recommend.similar",
            name="recommend.similar",
            impl=scorer,
            plugin_id="test.similar",
            priority=100,
        )
    )

    async def seed() -> str:
        async with tc.app.state.ctx.sessionmaker() as session:
            library = Library(
                id=new_id(), name="相似推荐库", kind="movie", visibility="public", allowed_user_ids=[]
            )
            session.add(library)
            await session.flush()
            base_item = MediaItem(
                id=new_id(),
                library_id=library.id,
                kind="movie",
                title="Base",
                rating_value=0.0,
                status="ready",
            )
            session.add(base_item)
            for index in range(12):
                session.add(
                    MediaItem(
                        id=new_id(),
                        library_id=library.id,
                        kind="movie",
                        title=f"Cand {index}",
                        rating_value=float(20 - index),
                        status="ready",
                    )
                )
            await session.commit()
            return base_item.id

    base_id = tc.portal.call(seed)
    response = tc.get(f"/api/v1/items/{base_id}/similar", params={"limit": 12})
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [item["title"] for item in items] == [f"Cand {index}" for index in range(12)]
    assert 2 <= scorer.max_active <= 8
    assert scorer.active == 0
