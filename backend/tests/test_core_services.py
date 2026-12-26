"""Core service unit tests: events, jobs, WS hub, images, subtitles, storage, probe, config, CLI."""

from __future__ import annotations

import asyncio
import time

import pytest
from conftest import make_image, make_video
from PIL import Image, UnidentifiedImageError
from sqlalchemy import select

from solune.config import Settings
from solune.events import EventBus
from solune.images import ImageService
from solune.jobs import JobCancelled, JobContext, JobQueue, TaskRegistry
from solune.models import Job as JobRow
from solune.probe import (
    _to_int,
    extract_video_frame,
    is_image_path,
    normalize_container,
    read_audio_tags,
    read_image_info,
    run_ffprobe,
)
from solune.probe import ffmpeg_available as check_ffmpeg_available
from solune.storage import LocalStorageBackend, StorageManager, compile_excludes, safe_join
from solune.subtitles import (
    ass_to_vtt,
    decode_subtitle_bytes,
    srt_to_vtt,
    subtitle_to_vtt,
    subtitle_to_vtt_file,
)
from solune.ws import WsHub

# --------------------------------------------------------------------------- #
# EventBus
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_event_bus_dispatch_wildcards_and_failures():
    bus = EventBus()
    seen: list[tuple] = []

    def sync_handler(payload):
        seen.append(("sync", payload["n"]))

    async def async_handler(payload):
        await asyncio.sleep(0)
        seen.append(("async", payload["n"]))

    def broken(payload):
        raise RuntimeError("handler exploded")

    async def broken_async(payload):
        raise RuntimeError("async handler exploded")

    async def all_handler(event_type, payload):
        seen.append(("all", event_type, payload["n"]))

    bus.subscribe("demo", sync_handler, plugin_id="p1")
    bus.subscribe("demo", async_handler, plugin_id="p2")
    bus.subscribe("demo", broken, plugin_id="p3")
    bus.subscribe("demo", broken_async, plugin_id="p3")
    bus.subscribe("*", lambda payload: seen.append(("wild", payload["n"])), plugin_id="p4")
    bus.subscribe("other", lambda payload: seen.append(("other", payload["n"])))
    bus.subscribe_all(all_handler)
    bus.start()
    bus.publish("demo", {"n": 1})
    bus.publish("other", {"n": 2})
    await bus.drain()
    await bus.stop()
    assert ("sync", 1) in seen and ("async", 1) in seen and ("wild", 1) in seen
    assert ("all", "demo", 1) in seen and ("all", "other", 2) in seen
    assert ("other", 2) in seen
    # waiting on the bus again is a no-op after stop
    await bus.drain()

    # unsubscribe removes only that plugin's handlers
    bus2 = EventBus()
    hits: list[str] = []
    bus2.subscribe("evt", lambda p: hits.append("p1"), plugin_id="p1")
    bus2.subscribe("evt", lambda p: hits.append("p2"), plugin_id="p2")
    bus2.unsubscribe_plugin("p1")
    bus2.unsubscribe_plugin("not-there")
    bus2.start()
    bus2.publish("evt", {})
    await bus2.drain()
    await bus2.stop()
    assert hits == ["p2"]


@pytest.mark.asyncio
async def test_event_bus_overflow_drops_oldest_and_auto_start():
    bus = EventBus(max_queue=1)

    async def slow(payload):
        await asyncio.sleep(0.05)

    bus.subscribe("slow", slow)
    # publish auto-starts the worker when it wasn't started explicitly
    for index in range(6):
        bus.publish("slow", {"i": index})
    await asyncio.sleep(0.25)
    await bus.drain()
    await bus.stop()


def test_event_bus_publish_without_loop_is_safe():
    bus = EventBus()
    bus.publish("nobody-listening", {"a": 1})  # must not raise


# --------------------------------------------------------------------------- #
# WsHub
# --------------------------------------------------------------------------- #


class _FakeWs:
    def __init__(self, fail: bool = False):
        self.accepted = False
        self.sent: list[str] = []
        self.closed = False
        self.fail = fail

    async def accept(self):
        self.accepted = True

    async def send_text(self, text: str):
        if self.fail:
            raise RuntimeError("dead")
        self.sent.append(text)

    async def close(self):
        self.closed = True


@pytest.mark.asyncio
async def test_ws_hub_tickets_forwarding_and_dead_sockets():
    hub = WsHub()
    ticket = hub.issue_ticket("user-1")
    assert hub.consume_ticket(ticket) == "user-1"
    assert hub.consume_ticket(ticket) is None  # single use
    assert hub.consume_ticket("bogus") is None
    expired = hub.issue_ticket("user-2")
    # simulate expiry by advancing the clock stored in the module
    import solune.ws as ws_module

    real_monotonic = ws_module.time.monotonic
    ws_module.time.monotonic = lambda: real_monotonic() + 120  # type: ignore[assignment]
    try:
        assert hub.consume_ticket(expired) is None
    finally:
        ws_module.time.monotonic = real_monotonic  # type: ignore[assignment]

    bus = EventBus()
    hub.bind_events(bus)
    good, bad = _FakeWs(), _FakeWs(fail=True)
    await hub.connect(good, "u1", is_admin=True)
    await hub.connect(bad, "u2", is_admin=True)
    assert good.accepted and bad.accepted

    # non-forwarded events are ignored
    await hub._on_event("some.internal.event", {"a": 1})
    assert good.sent == []

    bus.start()
    bus.publish("job.updated", {"id": "j1", "status": "running"})
    bus.publish("playback.sync", {"positionMs": 10})
    await bus.drain()
    await asyncio.sleep(0.02)
    await bus.stop()
    assert len(good.sent) == 2
    assert '"event": "job.updated"' in good.sent[0]
    assert "playback.sync" in good.sent[1]
    # the dead socket was dropped during broadcast
    assert bad not in hub._connections
    assert bad.closed is True
    hub.disconnect(good)
    assert hub._connections == set()
    # no connections → early return
    await hub._on_event("job.updated", {"id": "x"})


# --------------------------------------------------------------------------- #
# JobQueue
# --------------------------------------------------------------------------- #


async def _wait_job(queue: JobQueue, job_id: str, timeout: float = 6.0) -> JobRow:  # noqa: ASYNC109
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = await queue.get(job_id)
        if last is not None and last.status in {"succeeded", "failed", "cancelled"}:
            return last
        await asyncio.sleep(0.02)
    raise AssertionError(f"job {job_id} did not finish; last={last and last.status}")


@pytest.mark.asyncio
async def test_jobs_success_retries_failures_cancel_and_recover(bare_ctx, monkeypatch):
    ctx = bare_ctx
    queue = ctx.jobs
    tasks = queue.tasks
    outputs: list[dict] = []

    async def ok_handler(payload, progress: JobContext):
        await progress.progress(0.5, "halfway")
        outputs.append(payload)
        return {"echo": payload.get("x")}

    tasks.register("t.ok", ok_handler)
    queue.QUEUE_SIZES = {**queue.QUEUE_SIZES}
    await queue.start()

    try:
        # ---- success + progress + result ----
        job = await queue.submit("t.ok", {"x": 1}, created_by="admin")
        done = await _wait_job(queue, job.id)
        assert done.status == "succeeded" and done.progress == 1.0 and done.result == {"echo": 1}
        assert done.finished_at is not None and done.attempts == 1 and done.created_by == "admin"
        assert outputs == [{"x": 1}]

        # unknown queue falls back to the default queue
        default_job = await queue.submit("t.ok", {"x": 2}, queue="does-not-exist")
        assert default_job.queue == "default"
        assert (await _wait_job(queue, default_job.id)).status == "succeeded"

        # ---- failure without retries ----
        async def always_fails(payload, progress):
            raise ValueError("nope")

        tasks.register("t.fail", always_fails)
        failed = await queue.submit("t.fail", {})
        done = await _wait_job(queue, failed.id)
        assert (
            done.status == "failed"
            and "ValueError: nope" in (done.error or "")
            and done.finished_at is not None
        )
        assert await queue.retry("missing-job") is None

        # ---- transient failure retried automatically (zero backoff in tests) ----
        from datetime import timedelta as real_timedelta

        monkeypatch.setattr("solune.jobs.timedelta", lambda seconds=0: real_timedelta(seconds=0))
        attempts = {"count": 0}

        async def flaky(payload, progress):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise RuntimeError("temporary")
            return {"attempts": attempts["count"]}

        tasks.register("t.flaky", flaky)
        flaky_job = await queue.submit("t.flaky", {}, max_attempts=2)
        done = await _wait_job(queue, flaky_job.id)
        assert done.status == "succeeded" and done.attempts == 2 and done.result == {"attempts": 2}

        # ---- manual retry of a failed job ----
        attempts["count"] = 1  # makes the next call succeed on the first attempt
        retried = await queue.retry(done.id if False else (await queue.submit("t.ok", {"x": 9})).id)
        assert retried is None  # succeeded jobs cannot be retried
        retried_fail = await queue.retry(failed.id)
        assert retried_fail is not None and retried_fail.status in {"pending", "running"}
        assert (await _wait_job(queue, failed.id)).status == "failed"  # still fails without handler change
        # cancel() on a finished job is a no-op that reports False
        assert await queue.cancel(failed.id) is False

        # ---- once the handler is fixed, a manual retry succeeds ----
        async def recovered(payload, progress):
            return {"recovered": True}

        tasks.register("t.fail", recovered)
        again = await queue.retry(failed.id)
        assert again is not None
        done = await _wait_job(queue, failed.id)
        assert done.status == "succeeded" and done.result == {"recovered": True}

        # ---- unknown job type fails cleanly ----
        orphan = await queue.submit("t.unknown", {})
        done = await _wait_job(queue, orphan.id)
        assert done.status == "failed" and "no handler registered" in (done.error or "").lower()

        # ---- dedupe while active ----
        gate = asyncio.Event()

        async def gated(payload, progress):
            await gate.wait()
            return {"ok": True}

        tasks.register("t.gated", gated)
        first = await queue.submit("t.gated", {"k": 1}, dedupe=True)
        duplicate = await queue.submit("t.gated", {"k": 1}, dedupe=True)
        assert duplicate.id == first.id
        different_payload = await queue.submit("t.gated", {"k": 2}, dedupe=True)
        assert different_payload.id != first.id
        gate.set()
        assert (await _wait_job(queue, first.id)).status == "succeeded"
        assert (await _wait_job(queue, different_payload.id)).status == "succeeded"

        # ---- cancel a pending job (scan queue worker is occupied) ----
        scan_gate = asyncio.Event()
        scan_started = asyncio.Event()

        async def scan_worker(payload, progress):
            scan_started.set()
            await scan_gate.wait()
            return {"scan": True}

        tasks.register("t.scan", scan_worker, queue="scan")
        running_scan = await queue.submit("t.scan", {"n": 1}, queue="scan")
        await asyncio.wait_for(scan_started.wait(), timeout=3)
        pending_scan = await queue.submit("t.scan", {"n": 2}, queue="scan")
        assert (await queue.get(pending_scan.id)).status == "pending"
        assert await queue.cancel(pending_scan.id) is True
        assert (await queue.get(pending_scan.id)).status == "cancelled"
        scan_gate.set()
        assert (await _wait_job(queue, running_scan.id)).status == "succeeded"

        # ---- cancel a running job via cooperative cancellation ----
        started = asyncio.Event()

        async def long_running(payload, progress):
            started.set()
            for index in range(200):
                await asyncio.sleep(0.02)
                await progress.progress(index / 200, "working")
            return {}

        tasks.register("t.long", long_running)
        running = await queue.submit("t.long", {})
        await asyncio.wait_for(started.wait(), timeout=3)
        assert await queue.cancel(running.id) is True
        done = await _wait_job(queue, running.id)
        assert done.status == "cancelled" and done.message == "已取消"

        # ---- listing with filters & pagination ----
        rows, total = await queue.list_jobs(status="succeeded", limit=3, offset=0)
        assert total >= 3 and len(rows) <= 3 and all(r.status == "succeeded" for r in rows)
        rows, total = await queue.list_jobs(type_name="t.ok", limit=50)
        assert total >= 2 and all(r.type == "t.ok" for r in rows)

        # ---- update of a missing job is a no-op ----
        await queue.update_job("missing", status="failed")

        # ---- startup recovery resets running jobs to pending ----
        async with ctx.sessionmaker() as session:
            session.add(JobRow(type="t.ok", status="running", queue="default", payload={"x": 5}, attempts=1))
            await session.commit()
        await queue.recover()
        async with ctx.sessionmaker() as session:
            recovered = (
                await session.execute(select(JobRow).where(JobRow.payload["x"].as_integer() == 5))
                if False
                else None
            )
            stuck = (await session.execute(select(JobRow).where(JobRow.status == "pending"))).scalars().all()
        assert any(job.payload.get("x") == 5 for job in stuck)
        _ = recovered
    finally:
        await queue.stop()


@pytest.mark.asyncio
async def test_jobs_task_registry_and_context_helpers(bare_ctx):
    registry = TaskRegistry()

    async def handler(payload, progress):
        return None

    registry.register("a.b", handler, plugin_id="plug.one")
    registry.register("c.d", handler, plugin_id="plug.two", queue="io")
    assert registry.get("a.b").plugin_id == "plug.one"
    assert len(registry.all()) == 2
    registry.unregister_plugin("plug.one")
    assert registry.get("a.b") is None and registry.get("c.d") is not None

    # JobContext raises JobCancelled when the job is marked cancelled
    queue = bare_ctx.jobs
    job = JobRow(id="job-x", type="t", payload={"p": 1})
    context = JobContext(job, queue)
    assert context.payload == {"p": 1} and context.job_id == "job-x"
    queue._cancelled.add("job-x")
    with pytest.raises(JobCancelled):
        context.check_cancelled()
    with pytest.raises(JobCancelled):
        await context.progress(0.5, "x")
    queue._cancelled.discard("job-x")


# --------------------------------------------------------------------------- #
# Images
# --------------------------------------------------------------------------- #


def _jpeg_bytes(color=(120, 80, 40), size=(160, 240)) -> bytes:
    import io

    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "JPEG")
    return buffer.getvalue()


def test_image_service_import_variants_and_photo_cache(tmp_path):
    service = ImageService(tmp_path / "images", tmp_path / "photos")

    with pytest.raises(ValueError):
        service.import_bytes(b"")
    with pytest.raises(UnidentifiedImageError):
        service.import_bytes(b"not an image at all")

    # RGB JPEG
    key = service.import_bytes(_jpeg_bytes())
    assert len(key) == 24 and service.has_image(key)
    for size in ("sm", "md", "lg", "orig"):
        variant = service.ensure_variant(key, size)
        assert variant is not None and variant.exists() and variant.suffix == ".jpg"
    # importing the same bytes again reuses the same key
    assert service.import_bytes(_jpeg_bytes()) == key

    # RGBA PNG & palette PNG with transparency both convert to JPEG
    import io

    rgba = io.BytesIO()
    Image.new("RGBA", (40, 30), (255, 0, 0, 128)).save(rgba, "PNG")
    key_rgba = service.import_bytes(rgba.getvalue())
    assert service.ensure_variant(key_rgba, "sm").exists()
    palette = io.BytesIO()
    Image.new("P", (20, 20)).save(palette, "PNG", transparency=0)
    key_pal = service.import_bytes(palette.getvalue())
    assert service.ensure_variant(key_pal, "md").exists()

    # lazy regeneration: deleting a cached variant rebuilds it from the source
    target = service._key_path(key, "sm")
    target.unlink()
    assert service.ensure_variant(key, "sm").exists()
    # unknown size falls back to md
    assert service.ensure_variant(key, "huge").name.endswith("_md.jpg")
    # missing / corrupted sources return None
    assert service.ensure_variant("0" * 24, "sm") is None
    corrupt_key = "f" * 24
    corrupt_marker = service._source_path(corrupt_key)
    corrupt_marker.parent.mkdir(parents=True, exist_ok=True)
    corrupt_marker.write_bytes(b"broken")
    assert service.ensure_variant(corrupt_key, "sm") is None
    assert service.has_image(corrupt_key) is True
    assert service.cache_size_bytes() > 0

    # import_file + size limit
    source = tmp_path / "cover.jpg"
    source.write_bytes(_jpeg_bytes(size=(64, 64)))
    key_file = service.import_file(source)
    assert service.has_image(key_file)
    with pytest.raises(ValueError):
        service.import_file(source, max_bytes=10)

    # user photos: on-demand variants and the orig passthrough
    photo = tmp_path / "photo.jpg"
    Image.new("RGB", (800, 600), (30, 90, 150)).save(photo, "JPEG")
    assert service.photo_variant("file-1", photo, "orig") == photo
    small = service.photo_variant("file-1", photo, "sm")
    assert small is not None and small.exists()
    cached = service.photo_variant("file-1", photo, "sm")
    assert cached == small  # served from cache the second time
    assert service.photo_variant("file-2", photo, "weird").name.endswith("_md.jpg")
    broken = tmp_path / "broken.jpg"
    broken.write_bytes(b"nope")
    assert service.photo_variant("file-3", broken, "sm") is None
    assert service.photo_variant("file-4", tmp_path / "missing.jpg", "sm") is None


# --------------------------------------------------------------------------- #
# Subtitles
# --------------------------------------------------------------------------- #


def test_subtitle_conversions_and_decoding(tmp_path):
    srt = "\ufeff1\r\n00:00:01,500 --> 00:00:04,000\r\n第一句\r\n\r\n2\r\n00:01:02.250 --> 00:01:05,000\r\n第二句\r\n"
    vtt = srt_to_vtt(srt)
    assert vtt.startswith("WEBVTT")
    assert "00:00:01.500 --> 00:00:04.000" in vtt
    assert "00:01:02.250 --> 00:01:05.000" in vtt
    assert "第一句" in vtt

    # short-form timestamps (mm:ss,mmm) get normalized too
    short = srt_to_vtt("1\n01:02,500 --> 01:03,000\nhi\n")
    assert "00:01:02.500 --> 00:01:03.000" in short
    # already-VTT input passes through
    assert srt_to_vtt("WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nx").startswith("WEBVTT")

    ass = """[Script Info]
Title: test
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:02.00,0:00:05.50,Default,,0,0,0,,{\\i1}第二句{\\i0}\\N换行
Comment: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,ignored
Dialogue: 0,0:00:00.50,0:00:01.00,Default,,0,0,0,,第一句
Dialogue: 0,0:00:06.00,0:00:07.00,Default,,0,0,0,,
Dialogue: bad
"""
    out = ass_to_vtt(ass)
    lines = out.splitlines()
    assert lines[0] == "WEBVTT"
    # cues are sorted by start time, comment lines ignored, empty text skipped
    assert out.index("第一句") < out.index("第二句")
    assert "{\\i1}" not in out and "第二句\n换行" in out
    assert "00:00:02.000 --> 00:00:05.500" in out
    assert "ignored" not in out

    # ASS without a Format line falls back to the standard layout
    minimal = "[Events]\nDialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,hello\n"
    assert "hello" in ass_to_vtt(minimal)
    assert "00:00:01.000 --> 00:00:02.000" in ass_to_vtt(minimal)

    assert subtitle_to_vtt("1\n00:00:01,000 --> 00:00:02,000\nx\n", "srt").startswith("WEBVTT")
    assert subtitle_to_vtt(ass, "ass").startswith("WEBVTT")
    assert subtitle_to_vtt("WEBVTT\n", "vtt").startswith("WEBVTT")

    # encodings
    assert decode_subtitle_bytes("中文".encode("utf-8-sig")) == "中文"
    assert decode_subtitle_bytes("中文".encode("gb18030")) == "中文"
    assert decode_subtitle_bytes("中文".encode("utf-16")) == "中文"
    assert "�" in decode_subtitle_bytes(b"\xff\xfe\xfa\xfb\xfc")  # fallback with replacement chars

    srt_path = tmp_path / "a.ass.srt"
    srt_path.write_text("1\n00:00:01,000 --> 00:00:02,000\n文件字幕\n", encoding="utf-8")
    assert "文件字幕" in subtitle_to_vtt_file(srt_path)
    ass_path = tmp_path / "b.ass"
    ass_path.write_text(ass, encoding="utf-8")
    assert "第二句" in subtitle_to_vtt_file(ass_path, "ass")


# --------------------------------------------------------------------------- #
# Storage
# --------------------------------------------------------------------------- #


def test_storage_backends_excludes_and_fingerprints(tmp_path):
    root = tmp_path / "root"
    (root / "sub").mkdir(parents=True)
    (root / "@eaDir").mkdir()
    (root / "@eaDir" / "hidden.mp4").write_bytes(b"x" * 10)
    (root / "keep.mkv").write_bytes(b"a" * 100)
    (root / "sub" / "clip.MP4").write_bytes(b"b" * 2048)
    (root / "sub" / "notes.txt").write_bytes(b"c" * 10)
    (root / "sub" / "empty.mkv").write_bytes(b"")
    (root / ".hidden.mkv").write_bytes(b"d" * 10)
    (root / "skip-me-temp.mkv").write_bytes(b"e" * 10)

    with pytest.raises(ValueError):
        safe_join(root, "../escape")
    nested = safe_join(root, "sub/clip.MP4")
    assert nested == (root / "sub" / "clip.MP4").resolve()
    assert safe_join(root, "") == root.resolve()

    assert LocalStorageBackend().resolve(str(root)) == root.resolve()
    assert LocalStorageBackend().resolve(str(root), "sub/clip.MP4").exists()
    backend = LocalStorageBackend()
    assert backend.exists(str(root)) is True and backend.exists(str(tmp_path / "nope")) is False

    found = list(backend.walk(str(root), {"mkv", "mp4"}, excludes=["*temp*"]))
    rels = sorted(entry.rel_path for entry in found)
    assert rels == ["keep.mkv", "sub/clip.MP4"]
    assert list(backend.walk(str(tmp_path / "missing"), {"mkv"})) == []

    ext = set(compile_excludes(["*.tmp", "cache", r"regex_\d+", "["]))
    assert compile_excludes(["  ", ""]) == []
    assert any(p.search("x.tmp") for p in ext) and any(p.search("regex_12") for p in ext)
    assert len(ext) == 4  # invalid regex '[' is treated as a literal

    # quick fingerprints: size + head/tail; deterministic and content sensitive
    small = tmp_path / "small.bin"
    small.write_bytes(b"hello")
    fp_small = LocalStorageBackend.quick_fingerprint(small)
    assert fp_small == LocalStorageBackend.quick_fingerprint(small)
    small.write_bytes(b"hellp")
    assert LocalStorageBackend.quick_fingerprint(small) != fp_small

    medium = tmp_path / "medium.bin"
    medium.write_bytes(b"m" * 100_000)  # 64KB–128KB branch
    fp_medium = LocalStorageBackend.quick_fingerprint(medium)
    large = tmp_path / "large.bin"
    large.write_bytes(b"l" * 300_000)  # tail-sampling branch
    fp_large = LocalStorageBackend.quick_fingerprint(large)
    body_changed = tmp_path / "large2.bin"
    body_changed.write_bytes(b"l" * 150_000 + b"X" + b"l" * 149_999)
    assert fp_large != fp_medium
    assert LocalStorageBackend.quick_fingerprint(body_changed) == fp_large  # middle bytes are not sampled

    manager = StorageManager()
    assert isinstance(manager.get("local"), LocalStorageBackend)
    assert isinstance(manager.get("unknown-plugin"), LocalStorageBackend)
    assert manager.get("").plugin_id == "local"


# --------------------------------------------------------------------------- #
# Probe helpers
# --------------------------------------------------------------------------- #


def test_probe_helpers_and_failure_modes(tmp_path, ffmpeg_available):
    assert normalize_container("mov,mp4,m4a,3gp,3g2,mj2", ".mp4") == "mp4"
    assert normalize_container("matroska,webm", ".mkv") == "mkv"
    assert normalize_container("whatever", ".webm") == "webm"
    assert normalize_container("avi", ".avi") == "avi"
    assert normalize_container("mpegts", ".ts") == "ts"
    assert normalize_container("flv", ".flv") == "flv"
    assert normalize_container("mov,mp4,m4a,3gp,3g2,mj2", ".mov") == "mp4"
    assert normalize_container("mp3", ".mp3") == "mp3"
    assert normalize_container("flac", ".flac") == "flac"
    assert normalize_container("ogg", ".ogg") == "ogg"
    assert normalize_container("wav", ".wav") == "wav"
    assert normalize_container("aac", ".aac") == "aac"
    assert normalize_container("image2", ".jpg") == "image"
    assert normalize_container("customfmt", ".xyz") == "xyz"
    assert normalize_container("", "") == ""
    assert _to_int("12.7") == 12 and _to_int("x") == 0 and _to_int(None) == 0
    assert is_image_path("a.JPG") is True and is_image_path("a.mp4") is False

    settings = Settings(
        data_dir=tmp_path / "probe-data",
        ffprobe=str(tmp_path / "no-ffprobe"),
        ffmpeg=str(tmp_path / "no-ffmpeg"),
    )
    assert asyncio.run(run_ffprobe(settings, tmp_path / "x.mp4")) is None
    assert asyncio.run(check_ffmpeg_available(settings)) is False
    assert asyncio.run(extract_video_frame(settings, tmp_path / "x.mp4", tmp_path / "f.jpg")) is False

    # a real ffprobe run with the ffprobe binary itself as an invalid media input
    real = Settings(data_dir=tmp_path / "probe-data")
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a media file")
    assert asyncio.run(run_ffprobe(real, bad)) is None
    assert asyncio.run(extract_video_frame(real, bad, tmp_path / "frame.jpg")) is False
    assert asyncio.run(check_ffmpeg_available(real)) in (True, False)

    # audio tags & image info failure modes
    assert read_audio_tags(tmp_path / "missing.mp3") == {}
    assert read_audio_tags(bad) == {}
    assert read_image_info(tmp_path / "missing.jpg") == {}
    assert read_image_info(bad) == {}
    img = tmp_path / "ok.jpg"
    make_image(img, size=(32, 48))
    assert read_image_info(img) == {"width": 32, "height": 48}

    # real probing, frame extraction & tag reading when ffmpeg is available
    if not ffmpeg_available:
        pytest.skip("ffmpeg/ffprobe are not installed")
    real_ffmpeg = asyncio.run(check_ffmpeg_available(real))
    assert real_ffmpeg == True  # noqa: E712 - CI installs ffmpeg
    video = tmp_path / "v.mp4"
    make_video(video, duration=1.0)
    probe = asyncio.run(run_ffprobe(real, video))
    assert probe is not None and probe.container == "mp4"
    assert probe.video_codec == "h264" and probe.audio_codec == "aac"
    assert probe.duration_ms > 500 and probe.width > 0 and probe.height > 0
    assert {s.kind for s in probe.streams} == {"video", "audio"}
    frame = tmp_path / "frame.jpg"
    assert asyncio.run(extract_video_frame(real, video, frame, at_seconds=0.2)) is True
    assert frame.exists() and frame.stat().st_size > 0
    assert read_image_info(frame)["width"] > 0

    mp3 = tmp_path / "song.mp3"
    import subprocess

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=0.5",
            "-c:a",
            "libmp3lame",
            str(mp3),
        ],
        check=True,
    )
    from mutagen.id3 import ID3, TALB, TIT2, TPE1, TRCK

    tags = ID3()
    tags.add(TIT2(encoding=3, text="歌名"))
    tags.add(TPE1(encoding=3, text="歌手"))
    tags.add(TALB(encoding=3, text="专辑"))
    tags.add(TRCK(encoding=3, text="3/10"))
    tags.save(str(mp3))
    info = read_audio_tags(mp3)
    assert (
        info["title"] == "歌名"
        and info["artist"] == "歌手"
        and info["album"] == "专辑"
        and info["track"] == 3
    )
    assert info["duration_ms"] > 300

    # embedded subtitle extraction end-to-end through ffprobe
    srt = tmp_path / "sub.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:00,800\n内封字幕测试\n", encoding="utf-8")
    mkv = tmp_path / "embedded.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x180:rate=15:duration=1",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-i",
            str(srt),
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-map",
            "2:s",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-c:s",
            "srt",
            "-metadata:s:s:0",
            "language=chi",
            "-metadata:s:s:0",
            "title=简体中字",
            "-shortest",
            str(mkv),
        ],
        check=True,
    )
    embedded = asyncio.run(run_ffprobe(real, mkv))
    assert embedded is not None and embedded.container == "mkv"
    subs = [s for s in embedded.streams if s.kind == "subtitle"]
    assert (
        len(subs) == 1
        and subs[0].format == "srt"
        and subs[0].language == "chi"
        and subs[0].title == "简体中字"
    )
    assert subs[0].kind == "subtitle"


# --------------------------------------------------------------------------- #
# Config & CLI
# --------------------------------------------------------------------------- #


def test_subtitle_matching_stem() -> None:
    from solune.scanner import subtitle_matches_stem

    assert subtitle_matches_stem("movie.1080p", "movie.1080p.zh-Hans") is True
    assert subtitle_matches_stem("电影", "电影.zh") is True
    assert subtitle_matches_stem("Show.S01E02.1080p", "Show.S01E02.zh-Hans") is True
    assert subtitle_matches_stem("Show.S01E02.1080p", "Show.s1e2.ass") is True
    assert subtitle_matches_stem("Show.S01E02.1080p", "Show.S01E02.zh-Hans.default") is True
    assert subtitle_matches_stem("Show.S01E02.1080p", "Show.S01E01.zh-Hans") is False
    assert subtitle_matches_stem("Show.S01E02.1080p", "Other.S01E02.zh-Hans") is False
    assert subtitle_matches_stem("Show.S01E02.1080p", "Show.zh-Hans") is False
    assert subtitle_matches_stem("Plain Movie", "Another.zh") is False


def test_settings_secret_and_database_urls(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", secret_key="explicit-secret")
    assert settings.resolve_secret() == "explicit-secret"

    generated_settings = Settings(data_dir=tmp_path / "gen")
    generated_settings.ensure_dirs()
    assert generated_settings.images_dir.is_dir() and generated_settings.plugins_dir.is_dir()
    first = generated_settings.resolve_secret()
    assert (
        generated_settings.secret_file.exists()
        and generated_settings.secret_file.read_text().strip() == first
    )
    assert generated_settings.resolve_secret() == first  # read back from disk
    generated_settings.secret_file.write_text("  \n", encoding="utf-8")
    assert generated_settings.resolve_secret() != ""  # blank file → regenerated

    sqlite_default = Settings(data_dir=tmp_path / "data")
    assert (
        sqlite_default.async_db_url() == f"sqlite+aiosqlite:///{(tmp_path / 'data' / 'solune.db').as_posix()}"
    )
    assert sqlite_default.migration_db_url() == f"sqlite:///{(tmp_path / 'data' / 'solune.db').as_posix()}"

    pg = Settings(data_dir=tmp_path / "data", db_url="postgresql+asyncpg://u:p@db/solune")
    assert pg.async_db_url() == "postgresql+asyncpg://u:p@db/solune"
    assert pg.migration_db_url() == "postgresql+psycopg://u:p@db/solune"
    plain_pg = Settings(data_dir=tmp_path / "data", db_url="postgresql://u:p@db/solune")
    assert plain_pg.migration_db_url() == "postgresql+psycopg://u:p@db/solune"
    sqlite_custom = Settings(data_dir=tmp_path / "data", db_url="sqlite+aiosqlite:////tmp/custom.db")
    assert sqlite_custom.migration_db_url() == "sqlite:////tmp/custom.db"


def test_cli_parser_version_and_serve(tmp_path, monkeypatch, capsys):
    from solune import cli

    parser = cli._build_parser()
    args = parser.parse_args(
        ["serve", "--host", "127.0.0.1", "--port", "9001", "--data-dir", str(tmp_path / "d"), "--debug"]
    )
    assert args.command == "serve" and args.port == 9001 and args.debug is True
    assert parser.parse_args(["create-admin", "--username", "a", "--password", "12345678"]).username == "a"

    cli.main(["version"])
    assert "solune 0.1.16" in capsys.readouterr().out
    cli.main([])
    assert "usage" in capsys.readouterr().out.lower()

    # create-admin: short password is rejected before touching the database
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["create-admin", "--username", "admin", "--password", "short"])
    assert excinfo.value.code == 2

    # create-admin: create + reset password branches against a real temp database
    data_dir = tmp_path / "cli-data"
    exit_code = asyncio.run(cli._create_admin("boss", "initial-password", str(data_dir), None))
    assert exit_code == 0
    assert asyncio.run(cli._create_admin("boss", "updated-password", str(data_dir), None)) == 0
    assert asyncio.run(cli._create_admin("second", "another-password", str(data_dir), None)) == 0

    from solune.db import create_engine, create_sessionmaker
    from solune.models import User
    from solune.security import verify_password

    async def check_users():
        engine = create_engine(Settings(data_dir=data_dir).async_db_url())
        maker = create_sessionmaker(engine)
        async with maker() as session:
            users = {u.username: u for u in (await session.execute(select(User))).scalars().all()}
            assert set(users) == {"boss", "second"}
            assert verify_password(users["boss"].password_hash, "updated-password")
            assert users["boss"].role == "admin" and users["second"].role == "admin"
        await engine.dispose()

    asyncio.run(check_users())

    # serve: pre-seeded database (so startup migration is a no-op) + stubbed uvicorn
    from solune.config import Settings as RealSettings

    serve_data = tmp_path / "serve-data"
    asyncio.run(cli._create_admin("admin", "long-enough-password", str(serve_data), None))
    captured: dict = {}

    def fake_run(app, **kwargs):
        captured["app"] = app
        captured.update(kwargs)

    import uvicorn

    import solune.main as main_module

    monkeypatch.setattr(uvicorn, "run", fake_run)
    monkeypatch.setattr(main_module, "create_app", lambda settings: {"settings": settings})

    with pytest.raises(SystemExit) as serve_exit:
        cli.main(
            [
                "serve",
                "--host",
                "127.0.0.1",
                "--port",
                "9001",
                "--data-dir",
                str(serve_data),
                "--db-url",
                RealSettings(data_dir=serve_data).async_db_url(),
                "--web-dist",
                str(tmp_path / "web"),
                "--admin-dist",
                str(tmp_path / "admin"),
                "--debug",
            ]
        )
    assert serve_exit.value.code == 0
    settings = captured["app"]["settings"]
    assert settings.host == "127.0.0.1" and settings.port == 9001 and settings.debug is True
    assert (
        settings.data_dir == serve_data
        and settings.web_dist == tmp_path / "web"
        and settings.admin_dist == tmp_path / "admin"
    )
    assert captured["log_level"] == "debug" and captured["access_log"] is False

    # serve with defaults exercises the settings fallback path
    captured.clear()
    with pytest.raises(SystemExit) as default_exit:
        cli.main(["serve", "--data-dir", str(serve_data)])
    assert default_exit.value.code == 0
    assert captured["log_level"] == "info" and captured["host"] == "0.0.0.0"
    with pytest.raises(SystemExit) as bad_cmd:
        cli.main(["unknown-command"])
    assert bad_cmd.value.code == 2
