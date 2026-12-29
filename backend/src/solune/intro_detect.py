"""Automatic intro/outro detection from chapter metadata and cross-episode audio fingerprints.

The detector is intentionally conservative and explainable:

1. If episodes carry chapter metadata with titles such as ``Opening`` / ``片头`` / ``片尾`` /
   ``Ending``, those chapter boundaries are used directly (source ``chapters``).
2. Otherwise we extract a tiny mono PCM window (default 4 kHz) from the start and end of
   every episode and compute one spectral fingerprint per second (Goertzel band energies).
   Pairwise alignment finds contiguous segments that repeat across episodes, which are
   aggregated (median start/end) into a series-level suggestion (source ``fingerprint``).

Results are cached by the API layer in ``metadata_cache`` for 7 days; detection never runs
during normal scans so it can not slow down library ingestion.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import re
import struct
from dataclasses import dataclass, field
from statistics import median
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import MediaFile, MediaItem

if TYPE_CHECKING:
    from .context import AppContext

logger = structlog.get_logger("solune.intro_detect")

SAMPLE_RATE = 4000
SCAN_WINDOW_SECONDS = 240
FRAME_SECONDS = 1.0
FRAME_SAMPLES = int(SAMPLE_RATE * FRAME_SECONDS)
DEFAULT_BANDS = (80.0, 140.0, 220.0, 330.0, 500.0, 750.0, 1100.0, 1600.0)
SILENCE_RMS = 18.0
MIN_MATCH_FRAMES = 4
MATCH_THRESHOLD = 0.82
MAX_SHIFT_FRAMES = 120
MAX_EPISODES = 6

_CHAPTER_KEYWORDS = {
    "intro": (
        "intro",
        "opening",
        "op",
        "ncop",
        "片头",
        "片头曲",
        "开场",
        "序章",
        "theme",
    ),
    "outro": (
        "outro",
        "ending",
        "end",
        "ed",
        "nced",
        "credits",
        "片尾",
        "片尾曲",
        "尾声",
        "预告",
    ),
}


@dataclass(slots=True)
class Segment:
    start_ms: int
    end_ms: int
    source: str = "fingerprint"
    confidence: float = 0.0
    count: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "startMs": int(self.start_ms),
            "endMs": int(self.end_ms),
            "source": self.source,
            "confidence": round(float(self.confidence), 3),
            "count": int(self.count),
        }


@dataclass(slots=True)
class DetectionResult:
    intro: Segment | None = None
    outro: Segment | None = None
    episodes: int = 0
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "intro": self.intro.to_dict() if self.intro else None,
            "outro": self.outro.to_dict() if self.outro else None,
            "episodes": self.episodes,
            "notes": self.notes,
        }


# --------------------------------------------------------------------------- #
# Chapter parsing
# --------------------------------------------------------------------------- #


def classify_chapter_title(title: str) -> str | None:
    low = (title or "").strip().lower()
    if not low:
        return None
    if re.match(r"^(?:op|ncop)\s*\d+$", low):
        return "intro"
    if re.match(r"^(?:ed|nced)\s*\d+$", low):
        return "outro"
    for kind in ("outro", "intro"):
        keywords = _CHAPTER_KEYWORDS[kind]
        for keyword in keywords:
            if keyword in {"op", "ed", "end"}:
                if low == keyword or low.startswith(keyword + " ") or low.startswith(keyword + "."):
                    return kind
                if keyword == "end" and low.startswith("ending"):
                    return kind
                continue
            if keyword in low:
                return kind
    return None


def parse_chapters(payload: dict[str, Any]) -> dict[str, Segment]:
    """Extract intro/outro ranges from ``ffprobe -show_chapters`` JSON."""

    out: dict[str, Segment] = {}
    chapters = payload.get("chapters") or []
    if not isinstance(chapters, list):
        return out
    for chapter in chapters:
        if not isinstance(chapter, dict):
            continue
        tags = chapter.get("tags") or {}
        title = str(tags.get("title") or tags.get("TITLE") or chapter.get("title") or "")
        kind = classify_chapter_title(title)
        if kind is None or kind in out:
            continue
        try:
            start = float(chapter.get("start_time") or 0)
            end = float(chapter.get("end_time") or 0)
        except (TypeError, ValueError, OverflowError):
            continue
        if not (math.isfinite(start) and math.isfinite(end)) or start < 0:
            continue
        if end <= start or end - start < 1.0:
            continue
        out[kind] = Segment(
            start_ms=round(start * 1000),
            end_ms=round(end * 1000),
            source="chapters",
            confidence=1.0,
            count=1,
        )
    return out


# --------------------------------------------------------------------------- #
# Audio fingerprinting
# --------------------------------------------------------------------------- #


def _goertzel_power(samples: list[int], rate: int, freq: float) -> float:
    n = len(samples)
    if n == 0:
        return 0.0
    omega = 2.0 * math.pi * freq / rate
    coeff = 2.0 * math.cos(omega)
    s0 = s1 = s2 = 0.0
    for sample in samples:
        s0 = sample + coeff * s1 - s2
        s2 = s1
        s1 = s0
    power = s1 * s1 + s2 * s2 - coeff * s1 * s2
    return max(0.0, power) / (n * n)


def frame_fingerprint(samples: list[int], rate: int = SAMPLE_RATE) -> list[float] | None:
    """Return a normalised band-energy vector for one frame, or ``None`` for silence."""

    if not samples:
        return None
    rms = math.sqrt(sum(sample * sample for sample in samples) / len(samples))
    if rms < SILENCE_RMS:
        return None
    powers = [_goertzel_power(samples, rate, freq) for freq in DEFAULT_BANDS]
    # Log compression equalises loudness differences between encodes.
    logs = [math.log1p(power * 1e-3) for power in powers]
    mean = sum(logs) / len(logs)
    variance = sum((value - mean) ** 2 for value in logs) / len(logs)
    std = math.sqrt(variance) or 1.0
    return [(value - mean) / std for value in logs]


def pcm_to_frames(
    pcm: bytes, rate: int = SAMPLE_RATE, frame_samples: int = FRAME_SAMPLES
) -> list[list[float] | None]:
    """Convert signed 16-bit little-endian mono PCM into per-second fingerprints."""

    count = len(pcm) // 2
    if count == 0:
        return []
    samples = struct.unpack(f"<{count}h", pcm[: count * 2])
    frames: list[list[float] | None] = []
    for offset in range(0, len(samples), frame_samples):
        chunk = list(samples[offset : offset + frame_samples])
        if len(chunk) < frame_samples // 2:
            break
        frames.append(frame_fingerprint(chunk, rate))
    return frames


def frame_similarity(a: list[float] | None, b: list[float] | None) -> float:
    if a is None or b is None:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return max(-1.0, min(1.0, dot / (na * nb)))


def _overlap_similarity(
    a: list[list[float] | None], b: list[list[float] | None], shift: int, max_len: int
) -> tuple[float, int]:
    matched = 0.0
    total = 0
    for index in range(min(len(a), max_len)):
        other = index + shift
        if other < 0 or other >= len(b):
            continue
        fa, fb = a[index], b[other]
        if fa is None or fb is None:
            continue
        total += 1
        matched += frame_similarity(fa, fb)
    return (matched / total if total else 0.0), total


def find_aligned_segment(
    a: list[list[float] | None],
    b: list[list[float] | None],
    *,
    max_shift: int = MAX_SHIFT_FRAMES,
    max_len: int = 180,
    threshold: float = MATCH_THRESHOLD,
    min_frames: int = MIN_MATCH_FRAMES,
) -> tuple[int, int, int, int, float] | None:
    """Find a repeated contiguous segment between two episodes' fingerprint sequences.

    Returns ``(a_start, a_end, b_start, b_end, confidence)`` in frame indices (end exclusive)
    or ``None`` when no repeated segment of at least ``min_frames`` seconds exists.
    """

    best_shift = 0
    best_positive = -1.0
    for shift in range(-max_shift, max_shift + 1):
        positive = 0.0
        active = 0
        for index in range(min(len(a), max_len)):
            other = index + shift
            if other < 0 or other >= len(b):
                continue
            fa, fb = a[index], b[other]
            if fa is None or fb is None:
                continue
            active += 1
            sim = frame_similarity(fa, fb)
            if sim >= threshold:
                positive += sim
        if active >= min_frames and positive > best_positive:
            best_positive = positive
            best_shift = shift
    if best_positive <= 0:
        return None

    # Walk the aligned sequences and find the longest run where frames stay similar.
    run_start: int | None = None
    run_end: int | None = None
    best_run: tuple[int, int] | None = None
    for index in range(min(len(a), max_len)):
        other = index + best_shift
        if other < 0 or other >= len(b):
            if (
                run_start is not None
                and run_end is not None
                and (best_run is None or run_end - run_start > best_run[1] - best_run[0])
            ):
                best_run = (run_start, run_end)
            run_start = run_end = None
            continue
        fa, fb = a[index], b[other]
        similar = fa is not None and fb is not None and frame_similarity(fa, fb) >= threshold
        if similar:
            if run_start is None:
                run_start = index
            run_end = index + 1
        elif run_start is not None:
            if best_run is None or run_end - run_start > best_run[1] - best_run[0]:
                best_run = (run_start, run_end)
            run_start = run_end = None
    if (
        run_start is not None
        and run_end is not None
        and (best_run is None or run_end - run_start > best_run[1] - best_run[0])
    ):
        best_run = (run_start, run_end)
    if best_run is None or best_run[1] - best_run[0] < min_frames:
        return None
    a_start, a_end = best_run
    b_start, b_end = a_start + best_shift, a_end + best_shift
    if b_start < 0 or b_end > len(b):
        return None
    confidence = 0.0
    count = 0
    for index in range(a_start, a_end):
        fa, fb = a[index], b[index + best_shift]
        if fa is not None and fb is not None:
            confidence += frame_similarity(fa, fb)
            count += 1
    confidence = confidence / count if count else 0.0
    return a_start, a_end, b_start, b_end, confidence


def _outro_segment(duration_ms: int, total_frames: int, start_frame: int, end_frame: int) -> tuple[int, int]:
    """Convert a reversed-frame range ``[start_frame, end_frame)`` to absolute ms."""

    effective = duration_ms if duration_ms > 0 else total_frames * 1000
    start_ms = max(0, effective - end_frame * 1000)
    end_ms = max(start_ms, effective - start_frame * 1000)
    return start_ms, end_ms


def detect_cross_episode(
    episodes: list[list[list[float] | None]],
    *,
    window_seconds: float = SCAN_WINDOW_SECONDS,
    episode_durations_ms: list[int] | None = None,
    kind: str = "intro",
) -> Segment | None:
    """Aggregate repeated segments across episode fingerprints into a median suggestion."""

    if len(episodes) < 2:
        return None
    pairs: list[tuple[tuple[int, int], tuple[int, int], float]] = []
    max_len = int(window_seconds)
    for first in range(len(episodes)):
        for second in range(first + 1, min(len(episodes), first + 4)):
            reversed_pair = kind == "outro"
            a = list(reversed(episodes[first])) if reversed_pair else episodes[first]
            b = list(reversed(episodes[second])) if reversed_pair else episodes[second]
            match = find_aligned_segment(a, b, max_len=max_len)
            if match is None:
                continue
            a_start, a_end, b_start, b_end, confidence = match
            if reversed_pair:
                d_a = (episode_durations_ms or [0] * len(episodes))[first]
                d_b = (episode_durations_ms or [0] * len(episodes))[second]
                seg_a = _outro_segment(d_a, len(episodes[first]), a_start, a_end)
                seg_b = _outro_segment(d_b, len(episodes[second]), b_start, b_end)
            else:
                seg_a = (a_start * 1000, a_end * 1000)
                seg_b = (b_start * 1000, b_end * 1000)
            pairs.append((seg_a, seg_b, confidence))
    if not pairs:
        return None
    all_pairs = [pair for entry in pairs for pair in (entry[0], entry[1])]
    starts = sorted(pair[0] for pair in all_pairs)
    ends = sorted(pair[1] for pair in all_pairs)
    start_ms = int(median(starts))
    end_ms = int(median(ends))
    if end_ms - start_ms < MIN_MATCH_FRAMES * 1000:
        return None
    confidence = sum(entry[2] for entry in pairs) / len(pairs)
    return Segment(
        start_ms=start_ms,
        end_ms=end_ms,
        source="fingerprint",
        confidence=confidence,
        count=len(episodes),
    )


# --------------------------------------------------------------------------- #
# External process helpers
# --------------------------------------------------------------------------- #


async def _run_quiet(args: list[str], timeout: float = 30.0) -> tuple[int, bytes]:  # noqa: ASYNC109
    try:
        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
        )
    except (FileNotFoundError, OSError):
        return 127, b""
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        with contextlib.suppress(Exception):
            await proc.wait()
        return 124, b""
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        with contextlib.suppress(Exception):
            await proc.wait()
        raise
    return proc.returncode or 0, out or b""


async def probe_chapters(
    ffprobe_bin: str,
    source: str,
    timeout: float = 20.0,  # noqa: ASYNC109
) -> dict[str, Segment]:
    args = [
        ffprobe_bin,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_chapters",
        "-i",
        source,
    ]
    code, out = await _run_quiet(args, timeout=timeout)
    if code != 0 or not out:
        return {}
    try:
        payload = json.loads(out.decode("utf-8", errors="replace"))
    except ValueError:
        return {}
    return parse_chapters(payload)


async def extract_frames(
    ffmpeg_bin: str,
    source: str,
    *,
    start_seconds: float,
    duration_seconds: float,
    timeout: float = 45.0,  # noqa: ASYNC109
) -> list[list[float] | None]:
    args = [
        ffmpeg_bin,
        "-v",
        "error",
        "-nostdin",
        "-ss",
        f"{max(0.0, start_seconds):.2f}",
        "-t",
        f"{max(0.5, duration_seconds):.2f}",
        "-i",
        source,
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-f",
        "s16le",
        "-",
    ]
    code, out = await _run_quiet(args, timeout=timeout)
    if code != 0 or not out:
        return []
    return await asyncio.to_thread(pcm_to_frames, out)


# --------------------------------------------------------------------------- #
# Service
# --------------------------------------------------------------------------- #


class IntroDetectionService:
    """Detect series-level intro/outro suggestions for an item."""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self._locks: dict[str, asyncio.Lock] = {}

    @staticmethod
    def cache_key(target_id: str) -> str:
        return f"skipauto:{target_id}"

    async def _episode_sources(self, session: AsyncSession, item: MediaItem) -> list[tuple[str, Any, int]]:
        target = item
        if (item.kind or "").endswith(".episode") and item.series_id:
            series = await session.get(MediaItem, item.series_id)
            if series is not None:
                target = series
        rows: list[MediaItem]
        if target.kind.endswith(".episode"):
            rows = [target]
        elif target.kind.endswith(".season"):
            rows = list(
                (
                    await session.execute(
                        select(MediaItem)
                        .where(
                            MediaItem.parent_id == target.id,
                            MediaItem.kind.like("%.episode"),
                            MediaItem.deleted_at.is_(None),
                        )
                        .order_by(MediaItem.season_number, MediaItem.episode_number)
                    )
                )
                .scalars()
                .all()
            )
            if not rows:
                rows = [target]
        else:
            rows = list(
                (
                    await session.execute(
                        select(MediaItem)
                        .where(
                            MediaItem.series_id == target.id,
                            MediaItem.kind.like("%.episode"),
                            MediaItem.deleted_at.is_(None),
                        )
                        .order_by(MediaItem.season_number, MediaItem.episode_number)
                    )
                )
                .scalars()
                .all()
            )
            if not rows:
                rows = [target]
            regular = [row for row in rows if (row.season_number or 0) != 0]
            if regular:
                rows = regular
        rows = rows[:MAX_EPISODES]
        out: list[tuple[str, Any, int]] = []
        for episode in rows:
            file = (
                await session.execute(
                    select(MediaFile)
                    .where(MediaFile.item_id == episode.id, MediaFile.missing_at.is_(None))
                    .order_by(MediaFile.added_at)
                    .limit(1)
                )
            ).scalar_one_or_none()
            if file is None:
                continue
            path = await self.ctx.storages.path_for(session, file)
            if not path.is_file():
                continue
            out.append((episode.id, path, int(file.duration_ms or 0)))
        return out

    async def detect(self, session: AsyncSession, item: MediaItem) -> DetectionResult:
        sources = await self._episode_sources(session, item)
        result = DetectionResult(episodes=len(sources))
        if not sources:
            result.notes.append("没有可分析的视频文件")
            return result

        source_list = list(sources)
        semaphore = asyncio.Semaphore(3)

        async def probe_episode(path: Any) -> dict[str, Segment]:
            async with semaphore:
                return await probe_chapters(self.ctx.settings.ffprobe, str(path))

        # Probe chapters first (bounded concurrency); if every episode already provides chapter
        # markers for a kind, skip the expensive head/tail audio extraction entirely.
        chapter_results = await asyncio.gather(*(probe_episode(path) for _id, path, _dur in source_list))
        chapter_hits: dict[str, list[Segment]] = {"intro": [], "outro": []}
        for chapters in chapter_results:
            for kind in ("intro", "outro"):
                if kind in chapters:
                    chapter_hits[kind].append(chapters[kind])
        need_intro = not chapter_hits["intro"]
        need_outro = not chapter_hits["outro"]

        async def extract_episode(
            path: Any, duration_ms: int
        ) -> tuple[
            list[list[float] | None],
            int | None,
            list[list[float] | None],
            int | None,
        ]:
            if not need_intro and not need_outro:
                return [], None, [], None
            window = min(float(SCAN_WINDOW_SECONDS), max(1.0, (duration_ms / 1000) if duration_ms else 60.0))
            async with semaphore:
                frames: list[list[float] | None] = []
                tail: list[list[float] | None] = []
                if need_intro:
                    frames = await extract_frames(
                        self.ctx.settings.ffmpeg,
                        str(path),
                        start_seconds=0.0,
                        duration_seconds=window,
                    )
                if need_outro and duration_ms > 0:
                    outro_start = max(0.0, duration_ms / 1000 - window)
                    tail = await extract_frames(
                        self.ctx.settings.ffmpeg,
                        str(path),
                        start_seconds=outro_start,
                        duration_seconds=window,
                    )
            return (
                frames,
                duration_ms if frames else None,
                tail,
                duration_ms if tail else None,
            )

        intro_frames: list[list[list[float] | None]] = []
        outro_frames: list[list[list[float] | None]] = []
        intro_durations: list[int] = []
        outro_durations: list[int] = []
        extracted = await asyncio.gather(
            *(extract_episode(path, duration_ms) for _id, path, duration_ms in source_list)
        )
        for frames, intro_duration, tail, outro_duration in extracted:
            if frames:
                intro_frames.append(frames)
                intro_durations.append(int(intro_duration or 0))
            if tail:
                outro_frames.append(tail)
                outro_durations.append(int(outro_duration or 0))

        if chapter_hits["intro"]:
            hits = chapter_hits["intro"]
            result.intro = Segment(
                start_ms=int(median([hit.start_ms for hit in hits])),
                end_ms=int(median([hit.end_ms for hit in hits])),
                source="chapters",
                confidence=1.0,
                count=len(hits),
            )
        elif len(intro_frames) >= 2:
            result.intro = await asyncio.to_thread(
                detect_cross_episode,
                intro_frames,
                window_seconds=min(float(SCAN_WINDOW_SECONDS), 180.0),
                episode_durations_ms=intro_durations,
                kind="intro",
            )
        if chapter_hits["outro"]:
            hits = chapter_hits["outro"]
            result.outro = Segment(
                start_ms=int(median([hit.start_ms for hit in hits])),
                end_ms=int(median([hit.end_ms for hit in hits])),
                source="chapters",
                confidence=1.0,
                count=len(hits),
            )
        elif len(outro_frames) >= 2:
            result.outro = await asyncio.to_thread(
                detect_cross_episode,
                outro_frames,
                window_seconds=min(float(SCAN_WINDOW_SECONDS), 180.0),
                episode_durations_ms=outro_durations,
                kind="outro",
            )
        if result.intro is None and result.outro is None:
            result.notes.append("未检测到跨集重复片段或章节标记")
        return result

    async def detect_cached(self, session: AsyncSession, target_id: str) -> dict[str, Any] | None:
        return await self.ctx.metadata.cache_get(session, self.cache_key(target_id))

    async def detect_and_cache(
        self, session: AsyncSession, item: MediaItem, target_id: str, *, refresh: bool = False
    ) -> dict[str, Any]:
        # Single-flight per target so concurrent requests do not launch duplicate ffmpeg pipelines.
        lock = self._locks.setdefault(target_id, asyncio.Lock())
        async with lock:
            try:
                if not refresh:
                    cached = await self.detect_cached(session, target_id)
                    if cached:
                        return cached
                result = await self.detect(session, item)
                payload = result.to_dict()
                await self.ctx.metadata.cache_set(
                    session, self.cache_key(target_id), "intro-detect", payload, ttl_days=7
                )
                await session.commit()
                return payload
            finally:
                if len(self._locks) > 256:
                    for key in list(self._locks):
                        if key != target_id and not self._locks[key].locked():
                            self._locks.pop(key, None)
