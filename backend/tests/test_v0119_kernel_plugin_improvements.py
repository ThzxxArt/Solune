"""v0.1.19 kernel, plugin runtime and client-link regression tests."""

from __future__ import annotations

import asyncio
import xml.etree.ElementTree as ET
from typing import Any

import pytest
from sqlalchemy import select

from solune_plugin_sdk import ManifestError, parse_semver, validate_manifest, version_satisfies


def test_plugin_db_forbidden_functions_cannot_be_bypassed_with_quoted_identifiers():
    from solune.plugins.runtime import PluginDB

    db = PluginDB("v0119.guard", None)  # type: ignore[arg-type]
    blocked = [
        "SELECT \"pg_read_file\"('/etc/passwd')",
        "SELECT [readfile]('/etc/passwd')",
        "SELECT `load_extension`('evil')",
        "SELECT pg_catalog.\"pg_read_file\"('x')",
        "SELECT \"pg_file_write\"('x', 'y', false)",
    ]
    for sql in blocked:
        with pytest.raises(PermissionError):
            db._prepare(sql)
    # Ordinary quoted column names and namespaced tables continue to work.
    prepared = db._prepare('SELECT "title" FROM {p}notes')
    assert f"FROM {db.prefix}notes" in prepared and '"title"' in prepared


def test_parse_semver_rejects_empty_and_malformed_components():
    assert parse_semver("0.1.19") == (0, 1, 19)
    assert parse_semver("v1.2") == (1, 2, 0)
    assert parse_semver("2") == (2, 0, 0)
    assert version_satisfies("1.0.0", ">=v1.0,<2.0")
    for invalid in ("", "   ", "v", "1..2", "1.", ".1", "1.2.3.4", "1.2.x", "vv1.0", "１.2"):
        with pytest.raises(ValueError):
            parse_semver(invalid)
    for invalid in ("v", "1..2", "1.", ".1", "1.2.3.4", "1.2.x", "vv1.0", "１.2"):
        assert version_satisfies("1.2.3", invalid) is False
    manifest = {
        "plugin": {
            "id": "v0119.bad-version",
            "name": "Bad",
            "version": "v",
            "solune_api": "*",
        }
    }
    with pytest.raises(ManifestError):
        validate_manifest(manifest)


@pytest.mark.asyncio
async def test_job_completion_is_linearized_with_cancellation(bare_ctx):
    from solune.jobs import JobCancelled, JobContext
    from solune.models import Job

    queue = bare_ctx.jobs

    async with bare_ctx.sessionmaker() as session:
        cancelled_job = Job(
            type="v0119.cancel", status="running", queue="default", attempts=1, max_attempts=2
        )
        cancelled_error_job = Job(
            type="v0119.cancel_error", status="running", queue="default", attempts=1, max_attempts=2
        )
        success_job = Job(type="v0119.ok", status="running", queue="default", attempts=1, max_attempts=2)
        retry_job = Job(type="v0119.retry", status="running", queue="default", attempts=1, max_attempts=2)
        session.add_all([cancelled_job, cancelled_error_job, success_job, retry_job])
        await session.commit()
        cancelled_id = cancelled_job.id
        cancelled_error_id = cancelled_error_job.id
        success_id = success_job.id
        retry_id = retry_job.id

    # A cancel that wins the completion lock can never be overwritten by a handler result.
    queue._cancelled.add(cancelled_id)
    await queue._finish_job(cancelled_id, result={"ignored": True})
    row = await queue.get(cancelled_id)
    assert row is not None and row.status == "cancelled" and row.result == {}
    assert cancelled_id not in queue._cancelled

    # Cancellation after an exception keeps both the cancelled state and the error reason.
    queue._cancelled.add(cancelled_error_id)
    await queue._finish_job(cancelled_error_id, error="ValueError: cancelled")
    row = await queue.get(cancelled_error_id)
    assert row is not None and row.status == "cancelled" and "cancelled" in (row.error or "")
    assert cancelled_error_id not in queue._cancelled

    # Normal success sanitizes the result and makes a later cancel a no-op.
    await queue._finish_job(success_id, result={"value": float("nan")})
    row = await queue.get(success_id)
    assert row is not None and row.status == "succeeded" and row.result == {"value": None}
    assert await queue.cancel(success_id) is False

    # Failure below max_attempts still schedules a retry (unless cancellation won).
    await queue._finish_job(retry_id, error="RuntimeError: boom")
    row = await queue.get(retry_id)
    assert row is not None and row.status == "pending" and row.error == "RuntimeError: boom"

    ctx = JobContext(row, queue)
    queue._cancelled.add(row.id)
    with pytest.raises(JobCancelled):
        await ctx.progress(0.5, "after cancel")
    queue._cancelled.discard(row.id)


def test_process_rpc_result_parser_tolerates_wrong_types_and_non_finite_numbers():
    from solune.plugins.process import candidate_from_dict, result_from_dict

    candidate = candidate_from_dict(
        {
            "externalId": "e1",
            "year": True,
            "score": float("inf"),
            "payload": [],
        }
    )
    assert candidate.year is None and candidate.score == 0.0 and candidate.payload == {}

    result = result_from_dict(
        {
            "genres": "Drama",
            "tags": {"bad": True},
            "countries": {"CN": True},
            "cast": "bad",
            "seasons": {"season": 1},
            "episodes": "bad",
            "ratings": {
                "good": "8.5",
                "inf": float("inf"),
                "nan": "nan",
                "bool": True,
            },
            "runtime_ms": True,
            "age_rating": True,
            "year": "2024",
            "extra": {"ok": 1},
        }
    )
    assert result.genres == ["Drama"]
    assert result.tags == [] and result.countries == []
    assert result.cast == [] and result.seasons == [] and result.episodes == []
    assert result.ratings == {"good": 8.5}
    assert result.runtime_ms is None and result.age_rating is None and result.year == 2024
    assert result.extra == {"ok": 1}

    mixed = result_from_dict(
        {
            "episodes": [
                {"seasonNumber": 2, "episodeNumber": 3, "title": "x" * 900},
                {"seasonNumber": float("inf"), "episodeNumber": 4},
                "bad",
            ],
            "ratings": {"ok": 9, "bad": object()},
        }
    )
    assert len(mixed.episodes) == 2
    assert len(mixed.episodes[0].title) == 512
    assert mixed.episodes[1].season_number == 1
    assert mixed.ratings == {"ok": 9.0}


@pytest.mark.asyncio
async def test_online_subtitle_search_and_download_boundaries(bare_ctx, monkeypatch):
    from solune.models import MediaFile, MediaItem, MediaStream

    ctx = bare_ctx
    service = ctx.subtitle_search
    async with ctx.sessionmaker() as session:
        item = MediaItem(id="v0119-sub-item", kind="movie", title="字幕测试")
        session.add(item)
        await session.flush()
        session.add(
            MediaFile(
                id="v0119-sub-file",
                item_id=item.id,
                storage_id="local",
                root_path="/tmp",
                rel_path="movie.mp4",
                size=1,
                mtime=1.0,
            )
        )
        await session.commit()

    class SearchProvider:
        async def search(self, _context: dict[str, Any]) -> list[dict[str, Any]]:
            return [
                {"id": "a", "title": "A", "downloads": float("inf")},
                {"id": "b", "title": "B", "downloads": "not-a-number"},
                {"id": "c", "title": "C", "downloads": 7},
            ]

        async def download(self, result_id: str, payload: dict[str, Any]) -> dict[str, Any]:
            raise AssertionError("unused")

    monkeypatch.setattr(service, "providers", lambda: [("malformed", SearchProvider())])
    async with ctx.sessionmaker() as session:
        result = await service.search(session, item)
    assert [row["id"] for row in result["items"]] == ["c", "a", "b"]
    assert [row["downloads"] for row in result["items"]] == [7, 0, 0]

    gate = asyncio.Event()
    calls = 0

    class DownloadProvider:
        async def download(self, _result_id: str, _payload: dict[str, Any]) -> dict[str, Any]:
            nonlocal calls
            calls += 1
            if calls >= 2:
                gate.set()
            await asyncio.wait_for(gate.wait(), timeout=2.0)
            return {
                "content": "1\n00:00:00,000 --> 00:00:01,000\n你好\n",
                "filename": "movie.zh.srt",
                "language": "zh-Hans",
                "title": "中文",
            }

    monkeypatch.setattr(service, "providers", lambda: [("fake", DownloadProvider())])

    async def download_once() -> dict[str, Any]:
        async with ctx.sessionmaker() as session:
            return await service.download(session, item, provider="fake", result_id="r1", payload={})

    first, second = await asyncio.gather(download_once(), download_once())
    assert first["streamId"] == second["streamId"]
    async with ctx.sessionmaker() as session:
        rows = (
            (
                await session.execute(
                    select(MediaStream).where(
                        MediaStream.file_id == "v0119-sub-file", MediaStream.kind == "subtitle"
                    )
                )
            )
            .scalars()
            .all()
        )
    assert len(rows) == 1 and rows[0].is_external and rows[0].language == "zh-Hans"


def test_cast_didl_escapes_url_and_rejects_malformed_cast_urls(admin_client):
    from solune.cast import _xml_escape, didl_metadata

    raw_url = 'https://example.test/v.mp4?a=1&b="2"<x>'
    metadata = didl_metadata('A & "B" <title>', raw_url, 'video/"mp4')
    root = ET.fromstring(metadata)

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    title = next(node.text for node in root.iter() if local(node.tag) == "title")
    resource = next(node.text for node in root.iter() if local(node.tag) == "res")
    assert title == 'A & "B" <title>'
    assert resource == raw_url
    assert _xml_escape("a &evil; &amp; <x>") == "a &amp;evil; &amp; &lt;x&gt;"

    tc = admin_client
    ctx = tc.app.state.ctx  # type: ignore[attr-defined]

    async def seed() -> str:
        from solune.models import MediaItem

        async with ctx.sessionmaker() as session:
            item = MediaItem(kind="movie", title="投屏条目")
            session.add(item)
            await session.commit()
            return item.id

    item_id = tc.portal.call(seed)  # type: ignore[attr-defined]
    for bad_url in (
        "http://",
        "http://user:pass@example.test/v.mp4",
        "http://example.test/a b.mp4",
        "http://example.test\\evil.mp4",
        "http://example.test:99999/v.mp4",
        "https://",
    ):
        response = tc.post(
            "/api/v1/cast/play",
            json={"itemId": item_id, "deviceId": "none", "url": bad_url},
        )
        assert response.status_code == 422, (bad_url, response.text)
        assert response.json()["error"]["code"] == "invalid_url"
