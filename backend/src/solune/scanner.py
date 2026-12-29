"""Library scanner: enumerate → reconcile → probe/parse/group → enrich → thumbnails → index."""

from __future__ import annotations

import asyncio
import contextlib
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .access import filter_accessible_items
from .jobs import JobCancelled, JobContext
from .kinds import KindSpec, episode_kind, image_kind, kind_for_library, season_kind, track_kind
from .models import (
    Library,
    LibraryPath,
    MediaFile,
    MediaItem,
    MediaStream,
    Storage,
    Subscription,
    User,
    utcnow,
)
from .naming import (
    NameParser,
    ParsedName,
    chinese_to_int,
    fallback_title,
    is_special_dir,
    normalize_title,
    parse_season_dir,
    strip_extension,
    to_sort_title,
)
from .probe import (
    ProbeResult,
    extract_video_frame,
    read_audio_tags,
    read_image_info,
    run_ffprobe,
)
from .storage import LocalStorageBackend

if TYPE_CHECKING:
    from .context import AppContext

logger = structlog.get_logger("solune.scanner")

AUDIO_EXTS = {"mp3", "flac", "m4a", "ogg", "opus", "wav", "aac", "wma", "ape", "alac"}
IMAGE_EXTS = {"jpg", "jpeg", "png", "webp", "gif", "bmp", "tiff", "tif", "heic", "heif", "avif"}
SUB_EXTS = {"srt", "ass", "ssa", "vtt"}


def subtitle_matches_stem(stem: str, sibling_stem: str) -> bool:
    """Whether an external subtitle belongs to the video identified by ``stem``.

    Accepts both ``movie.1080p.mkv`` + ``movie.1080p.zh-Hans.srt`` and the common
    ``Show.S01E02.1080p.mkv`` + ``Show.S01E02.zh-Hans.srt`` layouts.
    """

    stem_cmp = stem.casefold()
    sibling_cmp = sibling_stem.casefold()
    if sibling_cmp == stem_cmp or sibling_cmp.startswith(stem_cmp + "."):
        return True
    marker = re.search(r"(?i)s(\d{1,2})e(\d{1,3})", stem)
    if marker is None:
        return False
    prefix = stem[: marker.start()].rstrip(" ._-").lower()
    sibling = re.search(r"(?i)s(\d{1,2})e(\d{1,3})", sibling_stem)
    if sibling is None:
        return False
    sibling_prefix = sibling_stem[: sibling.start()].rstrip(" ._-").lower()
    return (
        prefix == sibling_prefix
        and int(sibling.group(1)) == int(marker.group(1))
        and int(sibling.group(2)) == int(marker.group(2))
    )


_GENERIC_STEMS = re.compile(r"(?i)^(movie|video|index|main|film|\d{1,3}|正片|电影|sample)$")
_DISC_DIR_RE = re.compile(
    r"(?i)^(?:(?:cd|disc|disk|dvd)[\s._-]*\d{1,2}|第\s*[0-9零〇一二三四五六七八九十两]+\s*(?:碟|盘|张))$"
)


def _parse_disc_dir(name: str) -> int | None:
    """Return the disc number encoded in a ``Disc 2`` / ``第2碟`` directory name."""

    text = (name or "").strip()
    if not text or not _DISC_DIR_RE.match(text):
        return None
    digits = re.search(r"\d{1,2}", text)
    if digits:
        number = int(digits.group())
        return number if number >= 1 else None
    match = re.search(r"第\s*([0-9零〇一二三四五六七八九十两]+)\s*(?:碟|盘|张)", text)
    if match:
        number = chinese_to_int(match.group(1))
        return number if number and number >= 1 else None
    return None


def media_class_for(ext: str, spec: KindSpec) -> str:
    if spec.structure == "photo_album" or ext in IMAGE_EXTS:
        return "image"
    if spec.structure == "album" or ext in AUDIO_EXTS:
        return "audio"
    return "video"


def guess_language(label: str) -> str:
    """Best-effort language tag from a subtitle suffix/filename.

    Matching uses token boundaries so ordinary words such as ``machine`` or ``scene`` can
    never be mistaken for ``chi`` / ``sc`` language markers.
    """

    raw = str(label or "")
    low = raw.lower().replace("_", "-")

    def has_token(pattern: str) -> bool:
        return re.search(rf"(?:^|[^a-z0-9])(?:{pattern})(?=$|[^a-z0-9])", low) is not None

    if "繁" in raw or has_token(r"zh-hant|zh-tw|zh-hk|cht|tc"):
        return "zh-Hant"
    if "简" in raw or "中文" in raw or has_token(r"zh-hans|zh-cn|zh|chs|sc|chi|chinese"):
        return "zh-Hans"
    if "英文" in raw or has_token(r"eng|english|en"):
        return "en"
    if "日文" in raw or has_token(r"jpn|japanese|ja"):
        return "ja"
    return ""


@dataclass
class FoundEntry:
    storage_id: str
    root_path: str
    rel_path: str
    abs_path: str
    size: int
    mtime: float
    fingerprint: str = ""


@dataclass
class ScanStats:
    library_id: str
    found: int = 0
    new: int = 0
    updated: int = 0
    moved: int = 0
    missing: int = 0
    failed: int = 0
    enriched: int = 0
    needs_review: int = 0
    duration_s: float = 0.0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "libraryId": self.library_id,
            "found": self.found,
            "new": self.new,
            "updated": self.updated,
            "moved": self.moved,
            "missing": self.missing,
            "failed": self.failed,
            "enriched": self.enriched,
            "needsReview": self.needs_review,
            "durationSeconds": round(self.duration_s, 2),
            "errors": self.errors[:20],
        }


class Scanner:
    """Orchestrates library scans; runs inside a ``scan`` job worker."""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self.settings = ctx.settings

    # -- public entry point --------------------------------------------------------

    async def scan_library(
        self, library_id: str, progress: JobContext | None = None, *, full: bool = False
    ) -> dict[str, Any]:
        import time

        started = time.monotonic()
        stats = ScanStats(library_id=library_id)

        async with self.ctx.sessionmaker() as session:
            library = await session.get(Library, library_id)
            if library is None:
                raise ValueError("library not found")
            spec = kind_for_library(self.ctx.registry, library.kind)
            if spec is None:
                raise RuntimeError(f"no enabled plugin provides media kind for library {library.kind!r}")
            library_name = library.name
            path_rows = (
                (await session.execute(select(LibraryPath).where(LibraryPath.library_id == library_id)))
                .scalars()
                .all()
            )
            storage_rows = {row.id: row for row in (await session.execute(select(Storage))).scalars().all()}
            path_specs: list[tuple[str, str, list[str], object]] = []
            for row in path_rows:
                storage_row = storage_rows.get(row.storage_id)
                plugin_id = storage_row.plugin_id if storage_row is not None else "local"
                config = dict(storage_row.config or {}) if storage_row is not None else {}
                if storage_row is not None and not getattr(storage_row, "enabled", True):
                    logger.warning(
                        "storage disabled for library path",
                        storage=plugin_id,
                        storage_id=row.storage_id,
                        path=row.root_path,
                    )
                    continue
                try:
                    backend = self.ctx.storages.backend_for(plugin_id, config, storage_id=row.storage_id)
                except Exception:
                    logger.exception(
                        "storage backend unavailable for library path",
                        storage=plugin_id,
                        storage_id=row.storage_id,
                        path=row.root_path,
                    )
                    continue
                if backend is None:
                    logger.warning(
                        "storage backend unavailable for library path",
                        storage=plugin_id,
                        path=row.root_path,
                    )
                    # Never fall back to local disk for a remote storage path.
                    continue
                path_specs.append((row.storage_id, row.root_path, list(row.exclude or []), backend))
            existing_episode_ids = set(
                (
                    await session.execute(
                        select(MediaItem.id).where(
                            MediaItem.library_id == library_id,
                            MediaItem.kind.like("%.episode"),
                        )
                    )
                )
                .scalars()
                .all()
            )

        await self._report(progress, 0.02, "正在枚举文件…")
        entries, failed_pairs = await asyncio.to_thread(
            self._enumerate,
            spec,
            path_specs,
            progress.is_cancelled if progress is not None else None,
        )
        if progress is not None:
            progress.check_cancelled()
        stats.found = len(entries)
        await self._report(progress, 0.06, f"发现 {len(entries)} 个媒体文件，正在比对…")

        changed_ids, new_entries, subtitle_targets = await self._reconcile(
            spec, library_id, entries, stats, path_specs, failed_pairs=failed_pairs, force=full
        )
        await self._report(
            progress, 0.08, f"新增 {len(new_entries)}，变更 {len(changed_ids)}，移动 {stats.moved}"
        )

        # Re-probe files whose content changed at the same location.
        for file_id, changed_entry in changed_ids:
            try:
                await self._refresh_changed_file(spec, file_id, changed_entry)
            except Exception:
                stats.failed += 1
                stats.errors.append(f"{changed_entry.rel_path}: 刷新文件信息失败")
                logger.exception("failed to refresh changed file", path=changed_entry.abs_path)

        # Keep sidecar subtitle tracks in sync with the filesystem (added/removed/moved subtitles).
        dir_cache: dict[str, list[Path]] = {}
        try:
            await self._sync_external_subtitles_batch(spec, subtitle_targets, dir_cache, progress)
        except JobCancelled:
            raise
        except Exception:
            stats.failed += 1
            stats.errors.append("同步外挂字幕失败")
            logger.exception("failed to sync external subtitles", library_id=library_id)
        await self._report(
            progress, 0.1, f"新增 {len(new_entries)}，变更 {len(changed_ids)}，移动 {stats.moved}"
        )

        parser = NameParser(self.ctx.registry)
        top_targets: dict[str, bool] = {}  # top item id → is_new
        total = len(new_entries)
        for index, entry in enumerate(new_entries):
            if progress is not None:
                progress.check_cancelled()
            try:
                result = await self._ingest_entry(spec, library_id, library_name, entry, parser)
            except JobCancelled:
                raise
            except Exception as exc:
                stats.failed += 1
                stats.errors.append(f"{entry.rel_path}: {type(exc).__name__}: {exc}")
                logger.exception("failed to ingest file", path=entry.abs_path)
                continue
            if result is not None:
                top_id, new_top = result
                stats.new += 1
                top_targets[top_id] = top_targets.get(top_id, False) or new_top
            if total and (index % 3 == 0 or index == total - 1):
                await self._report(
                    progress,
                    0.1 + 0.62 * (index + 1) / total,
                    f"正在入库 {index + 1}/{total} · {Path(entry.rel_path).name}",
                )

        # Enrich newly created top-level items and retry previously unfinished ones
        # (a transient provider/network failure must never leave an item undiscovered forever).
        enrich_targets: dict[str, bool] = dict(top_targets)
        async with self.ctx.sessionmaker() as session:
            retry_conditions = [
                MediaItem.library_id == library_id,
                MediaItem.kind == spec.kind,
                MediaItem.deleted_at.is_(None),
                MediaItem.status.in_(("discovered", "pending")),
            ]
            if top_targets:
                retry_conditions.append(MediaItem.id.not_in(list(top_targets)))
            retry_ids = (await session.execute(select(MediaItem.id).where(*retry_conditions))).scalars().all()
        for retry_id in retry_ids:
            enrich_targets.setdefault(retry_id, False)

        enrich_ids = list(enrich_targets)
        for index, top_id in enumerate(enrich_ids):
            if progress is not None:
                progress.check_cancelled()
            outcome = "none"
            enriched_title = ""
            try:
                async with self.ctx.sessionmaker() as session:
                    item = await session.get(MediaItem, top_id)
                    if item is not None and item.status in {"discovered", "pending", "needs_review"}:
                        outcome = await self.ctx.metadata.enrich(session, item)
                        await session.commit()
                        enriched_title = item.title or ""
            except JobCancelled:
                raise
            except Exception as exc:
                logger.exception("metadata enrichment failed for item", item_id=top_id)
                stats.failed += 1
                if len(stats.errors) < 20:
                    stats.errors.append(f"{top_id}: 元数据刮削失败（{type(exc).__name__}）")
                outcome = "error"
            if outcome == "applied":
                stats.enriched += 1
                self.ctx.events.publish(
                    "item.metadata.updated",
                    {
                        "itemId": top_id,
                        "libraryId": library_id,
                        "title": enriched_title,
                        "outcome": outcome,
                    },
                )
            elif outcome == "needs_review":
                stats.needs_review += 1
            if enrich_ids:
                await self._report(
                    progress,
                    0.74 + 0.24 * (index + 1) / len(enrich_ids),
                    f"正在刮削元数据 {index + 1}/{len(enrich_ids)}",
                )

        async with self.ctx.sessionmaker() as session:
            await self._sync_container_counts(session, library_id, spec)
            lib = await session.get(Library, library_id)
            if lib is not None:
                lib.updated_at = utcnow()
            await session.commit()

        for top_id in top_targets:
            self.ctx.events.publish("item.imported", {"itemId": top_id, "libraryId": library_id})

        # Follow / watchlist notifications for newly imported episodes (追更).
        async with self.ctx.sessionmaker() as session:
            watch_events = await self._collect_watch_events(session, library_id, existing_episode_ids)
        for event in watch_events:
            self.ctx.events.publish("episode.imported", event)
            self.ctx.events.publish("watchlist.new_episode", event)

        stats.duration_s = time.monotonic() - started
        payload = stats.to_dict()
        self.ctx.events.publish("library.scanned", payload)
        await self._report(progress, 1.0, "扫描完成")
        return payload

    async def _collect_watch_events(
        self, session: AsyncSession, library_id: str, existing_episode_ids: set[str]
    ) -> list[dict[str, Any]]:
        """Build watchlist events for newly imported episodes with batched lookups.

        Subscriptions, users, series titles and accessibility are resolved in batches so the
        notification tail of a scan does not issue one query per episode/subscriber.
        """

        episode_rows = (
            (
                await session.execute(
                    select(MediaItem).where(
                        MediaItem.library_id == library_id,
                        MediaItem.kind.like("%.episode"),
                    )
                )
            )
            .scalars()
            .all()
        )
        new_episodes = [
            episode
            for episode in episode_rows
            if episode.id not in existing_episode_ids and episode.series_id
        ]
        if not new_episodes:
            return []
        episodes_by_series: dict[str, list[MediaItem]] = {}
        for episode in new_episodes:
            episodes_by_series.setdefault(str(episode.series_id), []).append(episode)
        series_ids = sorted(episodes_by_series)
        subscribers_by_series: dict[str, list[str]] = {}
        for start in range(0, len(series_ids), 400):
            chunk = series_ids[start : start + 400]
            rows = (
                await session.execute(
                    select(Subscription.series_id, Subscription.user_id).where(
                        Subscription.series_id.in_(chunk)
                    )
                )
            ).all()
            for series_id, user_id in rows:
                key = str(series_id)
                uid = str(user_id)
                bucket = subscribers_by_series.setdefault(key, [])
                if uid not in bucket:
                    bucket.append(uid)
        user_ids = sorted({uid for users in subscribers_by_series.values() for uid in users})
        users: dict[str, User] = {}
        for start in range(0, len(user_ids), 400):
            chunk = user_ids[start : start + 400]
            for user in (await session.execute(select(User).where(User.id.in_(chunk)))).scalars().all():
                if not user.disabled:
                    users[user.id] = user
        series_titles: dict[str, str] = {}
        for start in range(0, len(series_ids), 400):
            chunk = series_ids[start : start + 400]
            rows = (
                await session.execute(select(MediaItem.id, MediaItem.title).where(MediaItem.id.in_(chunk)))
            ).all()
            for series_id, title in rows:
                series_titles[str(series_id)] = title or ""
        series_for_user: dict[str, list[str]] = {}
        for series_id, subscriber_ids in subscribers_by_series.items():
            for uid in subscriber_ids:
                if uid in users:
                    series_for_user.setdefault(uid, []).append(series_id)
        accessible_ids_by_user: dict[str, set[str]] = {}
        for uid, followed_series in series_for_user.items():
            candidate_episodes = [
                episode for series_id in followed_series for episode in episodes_by_series.get(series_id, [])
            ]
            visible = await filter_accessible_items(session, candidate_episodes, users[uid])
            accessible_ids_by_user[uid] = {episode.id for episode in visible}
        watch_events: list[dict[str, Any]] = []
        for episode in new_episodes:
            series_id = str(episode.series_id)
            allowed_subscribers = [
                uid
                for uid in subscribers_by_series.get(series_id, [])
                if uid in users and episode.id in accessible_ids_by_user.get(uid, set())
            ]
            if not allowed_subscribers:
                continue
            watch_events.append(
                {
                    "seriesId": episode.series_id,
                    "episodeId": episode.id,
                    "seriesTitle": series_titles.get(series_id, ""),
                    "episodeTitle": episode.title,
                    "seasonNumber": episode.season_number,
                    "episodeNumber": episode.episode_number,
                    "userIds": allowed_subscribers,
                    "libraryId": library_id,
                }
            )
        return watch_events

    # -- enumeration / reconciliation -------------------------------------------------

    def _enumerate(
        self,
        spec: KindSpec,
        path_specs: list[tuple[str, str, list[str], object]],
        should_cancel: object = None,
    ) -> tuple[list[FoundEntry], set[tuple[str, str]]]:
        extensions = set(spec.extensions)
        out: list[FoundEntry] = []
        failed: set[tuple[str, str]] = set()
        for storage_id, root_path, excludes, backend in path_specs:
            if callable(should_cancel) and should_cancel():
                break
            try:
                for found in backend.walk(  # type: ignore[attr-defined]
                    root_path, extensions, excludes, should_cancel=should_cancel
                ):
                    out.append(
                        FoundEntry(
                            storage_id=storage_id,
                            root_path=root_path,
                            rel_path=found.rel_path,
                            abs_path=found.abs_path,
                            size=found.size,
                            mtime=found.mtime,
                        )
                    )
            except Exception:
                logger.exception("failed to enumerate library path", root=root_path)
                failed.add((storage_id, root_path))
            else:
                skipped = getattr(backend, "last_walk_failures", None) or set()
                if skipped:
                    # Some files could not be downloaded/cached: keep existing records protected
                    # from being marked missing while the rest of the tree still gets scanned.
                    logger.warning(
                        "incomplete storage enumeration",
                        storage_id=storage_id,
                        root=root_path,
                        failed=len(skipped),
                    )
                    failed.add((storage_id, root_path))
        return out, failed

    async def _reconcile(
        self,
        spec: KindSpec,
        library_id: str,
        entries: list[FoundEntry],
        stats: ScanStats,
        path_specs: list[tuple[str, str, list[str], object]],
        *,
        failed_pairs: set[tuple[str, str]] | None = None,
        force: bool = False,
    ) -> tuple[list[tuple[str, FoundEntry]], list[FoundEntry], list[tuple[str, FoundEntry]]]:
        failed_pairs = failed_pairs or set()
        storage_pairs = {(storage_id, root) for storage_id, root, _exclude, _backend in path_specs}
        async with self.ctx.sessionmaker() as session:
            # Only files belonging to this library and its current (storage, root) pairs are in scope;
            # another library sharing the same filesystem root must never be reconciled or marked missing.
            db_files: list[MediaFile] = []
            occupied_locations: set[tuple[str, str, str]] = set()
            if storage_pairs:
                pair_filters = [
                    and_(MediaFile.storage_id == storage_id, MediaFile.root_path == root_path)
                    for storage_id, root_path in sorted(storage_pairs)
                ]
                all_rows = (
                    await session.execute(
                        select(MediaFile, MediaItem.library_id)
                        .join(MediaItem, MediaItem.id == MediaFile.item_id)
                        .where(or_(*pair_filters))
                    )
                ).all()
                occupied_locations = {
                    (media_file.storage_id, media_file.root_path, media_file.rel_path)
                    for media_file, _library_id in all_rows
                }
                db_files = [
                    media_file for media_file, item_library_id in all_rows if item_library_id == library_id
                ]
            by_loc = {(f.storage_id, f.root_path, f.rel_path): f for f in db_files}
            by_fp: dict[str, list[MediaFile]] = {}
            for f in db_files:
                if f.fingerprint:
                    by_fp.setdefault(f.fingerprint, []).append(f)
            present_keys = {(e.storage_id, e.root_path, e.rel_path) for e in entries}
            seen_ids: set[str] = set()
            new_entries: list[FoundEntry] = []
            changed: list[tuple[str, FoundEntry]] = []
            subtitle_targets: list[tuple[str, FoundEntry]] = []

            for entry in entries:
                location = (entry.storage_id, entry.root_path, entry.rel_path)
                existing = by_loc.get(location)
                if existing is None and location in occupied_locations:
                    # Another library already owns this exact location (the DB enforces a global
                    # unique constraint on storage/root/rel_path); leave it untouched.
                    continue
                if (
                    not force
                    and existing is not None
                    and existing.size == entry.size
                    and abs(existing.mtime - entry.mtime) < 0.005
                ):
                    if existing.missing_at is not None:
                        existing.missing_at = None
                        existing.updated_at = utcnow()
                    entry.fingerprint = existing.fingerprint
                    seen_ids.add(existing.id)
                    subtitle_targets.append((existing.id, entry))
                    continue

                try:
                    entry.fingerprint = await asyncio.to_thread(
                        LocalStorageBackend.quick_fingerprint, entry.abs_path
                    )
                except OSError:
                    if existing is not None:
                        # A transient read failure must never mark an existing file missing.
                        seen_ids.add(existing.id)
                    continue

                if existing is not None:
                    # Defer updating size/mtime/fingerprint until ``_refresh_changed_file``
                    # successfully probes the new content; otherwise a failed probe would be
                    # treated as "unchanged" forever on subsequent scans.
                    existing.missing_at = None
                    existing.updated_at = utcnow()
                    seen_ids.add(existing.id)
                    changed.append((existing.id, entry))
                    subtitle_targets.append((existing.id, entry))
                    continue

                moved: MediaFile | None = None
                for candidate in by_fp.get(entry.fingerprint, []):
                    if candidate.id in seen_ids:
                        continue
                    if (candidate.storage_id, candidate.root_path, candidate.rel_path) in present_keys:
                        continue  # a second copy; fall through to a new item
                    moved = candidate
                    break
                if moved is not None:
                    moved.root_path = entry.root_path
                    moved.rel_path = entry.rel_path
                    moved.storage_id = entry.storage_id
                    moved.size = entry.size
                    moved.mtime = entry.mtime
                    moved.missing_at = None
                    moved.updated_at = utcnow()
                    seen_ids.add(moved.id)
                    subtitle_targets.append((moved.id, entry))
                    stats.moved += 1
                    continue

                new_entries.append(entry)

            for f in db_files:
                if f.id in seen_ids or f.missing_at is not None:
                    continue
                if (f.storage_id, f.root_path) in failed_pairs:
                    # Remote enumeration failed for this path: never mark its files missing.
                    continue
                f.missing_at = utcnow()
                stats.missing += 1
            await session.commit()
            stats.updated = len(changed)
        return changed, new_entries, subtitle_targets

    async def _refresh_changed_file(self, spec: KindSpec, file_id: str, entry: FoundEntry) -> None:
        ext = entry.abs_path.rsplit(".", 1)[-1].lower()
        mclass = media_class_for(ext, spec)
        probe: ProbeResult | None = None
        info: dict[str, Any] = {}
        if mclass in {"video", "audio"}:
            probe = await run_ffprobe(self.settings, entry.abs_path)
            if probe is None:
                raise RuntimeError("ffprobe 无法读取变更后的媒体文件")
        else:
            info = await asyncio.to_thread(read_image_info, entry.abs_path)
            if not info:
                raise RuntimeError("无法读取变更后的图片文件")
        async with self.ctx.sessionmaker() as session:
            file = await session.get(MediaFile, file_id)
            if file is None:
                return
            old_duration_ms = int(file.duration_ms or 0)
            file.size = entry.size
            file.mtime = entry.mtime
            file.fingerprint = entry.fingerprint
            file.missing_at = None
            file.updated_at = utcnow()
            owner = await session.get(MediaItem, file.item_id)
            if probe is not None:
                file.container = probe.container
                file.duration_ms = probe.duration_ms
                file.width = probe.width
                file.height = probe.height
                file.video_codec = probe.video_codec
                file.audio_codec = probe.audio_codec
                file.bitrate = probe.bitrate
                file.probe = probe.raw
                # Keep the item duration in sync unless metadata already overrode it with a different
                # runtime value.
                if (
                    owner is not None
                    and probe.duration_ms
                    and (not owner.duration_ms or int(owner.duration_ms) == old_duration_ms)
                ):
                    owner.duration_ms = int(probe.duration_ms)
                    owner.updated_at = utcnow()
                await session.execute(
                    delete(MediaStream).where(
                        MediaStream.file_id == file_id,
                        MediaStream.is_external.is_(False),
                    )
                )
                for stream in probe.streams:
                    session.add(self._stream_row(file_id, stream))
            elif info:
                file.width = int(info.get("width") or 0)
                file.height = int(info.get("height") or 0)
                if owner is not None:
                    extra = dict(owner.extra or {})
                    extra["width"] = file.width
                    extra["height"] = file.height
                    owner.extra = extra
                    owner.updated_at = utcnow()
            await session.commit()

    # -- ingestion ---------------------------------------------------------------------

    async def _ingest_entry(
        self,
        spec: KindSpec,
        library_id: str,
        library_name: str,
        entry: FoundEntry,
        parser: NameParser,
    ) -> tuple[str, bool] | None:
        abs_path = Path(entry.abs_path)
        filename = abs_path.name
        stem = strip_extension(filename)
        ext = abs_path.suffix.lower().lstrip(".")
        rel = PurePosixPath(entry.rel_path)
        rel_dir = "" if str(rel.parent) == "." else rel.parent.as_posix()
        dir_parts = [part for part in rel_dir.split("/") if part]
        mclass = media_class_for(ext, spec)
        parsed = parser.parse(stem, spec.kind)

        # Probe outside of a DB session.
        probe: ProbeResult | None = None
        tags: dict[str, Any] = {}
        image_size: dict[str, Any] = {}
        if mclass in {"video", "audio"}:
            probe = await run_ffprobe(self.settings, entry.abs_path)
            if probe is None:
                raise RuntimeError("ffprobe 无法读取媒体文件")
        if mclass == "audio":
            tags = await asyncio.to_thread(read_audio_tags, entry.abs_path)
        elif mclass == "image":
            image_size = await asyncio.to_thread(read_image_info, entry.abs_path)
            if not image_size:
                raise RuntimeError("无法读取图片文件")
        # Extract the video frame before opening a write transaction: ffmpeg can take tens of
        # seconds and must never hold the SQLite writer lock while other requests write.
        backdrop_key: str | None = None
        if mclass == "video":
            backdrop_key = await self._make_backdrop(entry.abs_path, probe.duration_ms if probe else 0)

        async with self.ctx.sessionmaker() as session:
            if spec.structure == "series":
                root_name = Path(entry.root_path).name if entry.root_path else ""
                top, new_top, owner = await self._resolve_series(
                    session, spec, library_id, parsed, stem, dir_parts, parser, root_name
                )
            elif spec.structure == "album":
                top, new_top, owner = await self._resolve_album(
                    session, spec, library_id, parsed, stem, dir_parts, tags
                )
            elif spec.structure == "photo_album":
                top, new_top, owner = await self._resolve_photo(
                    session, spec, library_id, library_name, stem, dir_parts, entry, image_size
                )
            else:
                top, new_top, owner = await self._resolve_single(
                    session, spec, library_id, parsed, stem, dir_parts, parser
                )

            file = await self._create_file(session, spec, owner, entry, probe, ext, mclass, image_size)
            now = utcnow()
            owner.updated_at = now
            if mclass in {"video", "audio"} and probe and probe.duration_ms and owner.duration_ms == 0:
                owner.duration_ms = probe.duration_ms
            if mclass == "video":
                await self._attach_external_subtitles(session, file, entry, rel_dir, spec)
                if not owner.backdrop and backdrop_key:
                    owner.backdrop = backdrop_key
            elif mclass == "image":
                owner.poster = f"file:{file.id}"
                owner.backdrop = owner.poster
                owner.extra = {
                    **(owner.extra or {}),
                    "width": image_size.get("width", 0),
                    "height": image_size.get("height", 0),
                }
                if not top.poster:
                    top.poster = owner.poster
                    top.backdrop = owner.poster
            await session.flush()
            top_extra = ""
            owner_extra = ""
            if spec.structure == "album":
                artist = str((top.extra or {}).get("artist") or "")
                top_extra = artist
                owner_extra = " ".join(part for part in (artist, top.title) if part)
            await self.ctx.search.index_item(session, owner, extra_text=owner_extra)
            if top.id != owner.id and new_top:
                # Container rows only need indexing when first created; re-indexing them for every
                # child file scans the same series/album repeatedly.
                await self.ctx.search.index_item(session, top, extra_text=top_extra)
            top_id, top_new = top.id, new_top
            await session.commit()
        return top_id, top_new

    # -- item resolution per structure ----------------------------------------------------

    async def _find_child(
        self,
        session: AsyncSession,
        kind: str,
        *,
        series_id: str | None = None,
        parent_id: str | None = None,
        conditions: list[Any] | None = None,
    ) -> MediaItem | None:
        stmt = select(MediaItem).where(MediaItem.kind == kind, MediaItem.deleted_at.is_(None))
        if series_id is not None:
            stmt = stmt.where(MediaItem.series_id == series_id)
        if parent_id is not None:
            stmt = stmt.where(MediaItem.parent_id == parent_id)
        for condition in conditions or []:
            stmt = stmt.where(condition)
        stmt = stmt.order_by(MediaItem.created_at).limit(1)
        return (await session.execute(stmt)).scalars().first()

    async def _resolve_series(
        self,
        session: AsyncSession,
        spec: KindSpec,
        library_id: str,
        parsed: ParsedName,
        stem: str,
        dir_parts: list[str],
        parser: NameParser,
        root_name: str = "",
    ) -> tuple[MediaItem, bool, MediaItem]:
        season_index = next(
            (
                index
                for index, part in enumerate(dir_parts)
                if parse_season_dir(part) is not None or is_special_dir(part)
            ),
            None,
        )
        if season_index is not None and season_index > 0:
            # Nested category layouts like ``分类/剧名/Season 1`` use the directory immediately
            # above the season folder as the series title.
            series_dir = dir_parts[season_index - 1]
        elif season_index == 0:
            # The library root itself is the series folder (``Season 1/...``); its name must not
            # become the show title. Prefer the filename title, then the library root folder name.
            series_dir = None
        else:
            series_dir = dir_parts[0] if dir_parts else None
        parsed_dir = parser.parse(series_dir, spec.kind) if series_dir else ParsedName()
        if parsed_dir.title:
            series_title = parsed_dir.title
            series_year = parsed_dir.year
        elif parsed.title and (
            not series_dir or normalize_title(parsed.title) != normalize_title(series_dir)
        ):
            # Flat layout: the filename carries the series title (fansub releases etc.).
            series_title = parsed.title
            series_year = parsed.year
        elif series_dir:
            series_title = series_dir
            series_year = None
        elif root_name:
            series_title = root_name
            series_year = None
        else:
            series_title = parsed.title or fallback_title(stem)
            series_year = parsed.year

        candidates = (
            (
                await session.execute(
                    select(MediaItem)
                    .where(
                        MediaItem.kind == spec.kind,
                        MediaItem.library_id == library_id,
                        func.lower(MediaItem.title) == series_title.lower(),
                    )
                    .order_by(MediaItem.created_at)
                )
            )
            .scalars()
            .all()
        )
        # Prefer an exact year remake match before falling back to an unrated entry;
        # a folder without a year should never shadow an explicit remake year.
        series = next(
            (
                candidate
                for candidate in candidates
                if series_year is not None and candidate.year == series_year
            ),
            None,
        )
        if series is None:
            series = next(
                (candidate for candidate in candidates if series_year is None or candidate.year is None),
                None,
            )
        new_top = False
        if series is None:
            series = MediaItem(
                kind=spec.kind,
                library_id=library_id,
                title=series_title,
                sort_title=to_sort_title(series_title),
                year=series_year,
                status="discovered",
            )
            session.add(series)
            await session.flush()
            new_top = True

        # Season number: explicit in file name > season directory > 1
        season_number = parsed.season
        if season_number is None:
            for part in dir_parts:
                found = parse_season_dir(part)
                if found is not None:
                    season_number = found
                    break
                if is_special_dir(part):
                    season_number = 0
                    break
        if season_number is None:
            season_number = 1

        season = await self._find_child(
            session,
            season_kind(spec.kind),
            series_id=series.id,
            conditions=[MediaItem.season_number == season_number],
        )
        if season is None:
            season = MediaItem(
                kind=season_kind(spec.kind),
                library_id=library_id,
                parent_id=series.id,
                series_id=series.id,
                season_number=season_number,
                title="特别篇" if season_number == 0 else f"第 {season_number} 季",
                sort_title=f"{series.sort_title} {season_number:03d}",
                sort_index=float(season_number),
                status="ready",
            )
            session.add(season)
            await session.flush()

        # Episode resolution
        ep_kind = episode_kind(spec.kind)
        episode_number = parsed.episode
        air_date = parsed.air_date
        episode: MediaItem | None = None
        if episode_number is not None:
            episode = await self._find_child(
                session,
                ep_kind,
                series_id=series.id,
                conditions=[
                    MediaItem.season_number == season_number,
                    MediaItem.episode_number == episode_number,
                ],
            )
        elif air_date:
            episode = await self._find_child(
                session,
                ep_kind,
                series_id=series.id,
                conditions=[MediaItem.season_number == season_number, MediaItem.air_date == air_date],
            )
        if episode is None:
            if episode_number is None:
                max_no = (
                    await session.execute(
                        select(func.max(MediaItem.episode_number)).where(
                            MediaItem.series_id == series.id,
                            MediaItem.season_number == season_number,
                        )
                    )
                ).scalar_one_or_none()
                episode_number = int(max_no or 0) + 1

            if (
                parsed.title
                and normalize_title(parsed.title) != normalize_title(series_title)
                and not parsed.air_date
            ):
                title = parsed.title
            elif parsed.air_date and spec.kind == "variety":
                title = f"第 {episode_number} 期"
            else:
                title = f"第 {episode_number} {spec.episode_label}"
            extra: dict[str, Any] = {}
            if parsed.group:
                extra["release_group"] = parsed.group
            if parsed.episode_end:
                extra["episode_end"] = parsed.episode_end
            episode = MediaItem(
                kind=ep_kind,
                library_id=library_id,
                parent_id=season.id,
                series_id=series.id,
                season_number=season_number,
                episode_number=episode_number,
                sort_index=float(episode_number),
                title=title,
                sort_title=f"{series.sort_title} {season_number:03d} {episode_number:05d}",
                air_date=air_date,
                status="ready",
                extra=extra,
            )
            session.add(episode)
            await session.flush()
        return series, new_top, episode

    async def _sync_container_counts(self, session: AsyncSession, library_id: str, spec: KindSpec) -> None:
        """Keep album/photo-album child counts in camelCase ``extra`` in sync with DB rows."""

        if spec.structure == "album":
            child_kind, key, legacy_key = track_kind(spec.kind), "trackCount", "track_count"
        elif spec.structure == "photo_album":
            child_kind, key, legacy_key = image_kind(spec.kind), "photoCount", "photo_count"
        else:
            return
        rows = (
            await session.execute(
                select(MediaItem.parent_id, func.count(func.distinct(MediaItem.id)))
                .join(MediaFile, MediaFile.item_id == MediaItem.id)
                .where(
                    MediaItem.library_id == library_id,
                    MediaItem.kind == child_kind,
                    MediaItem.deleted_at.is_(None),
                    MediaItem.parent_id.is_not(None),
                    MediaFile.missing_at.is_(None),
                )
                .group_by(MediaItem.parent_id)
            )
        ).all()
        counts = {str(parent_id): int(count) for parent_id, count in rows if parent_id}
        parents = (
            (
                await session.execute(
                    select(MediaItem).where(
                        MediaItem.library_id == library_id,
                        MediaItem.kind == spec.kind,
                        MediaItem.deleted_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        cover_files: dict[str, MediaFile] = {}
        cover_owners: dict[str, MediaItem] = {}
        replacements: dict[str, str | None] = {}
        if spec.structure == "photo_album":
            file_cover_parents = [parent for parent in parents if (parent.poster or "").startswith("file:")]
            poster_file_ids = sorted(
                {
                    str(parent.poster or "")[5:]
                    for parent in file_cover_parents
                    if str(parent.poster or "")[5:]
                }
            )
            for start in range(0, len(poster_file_ids), 400):
                chunk = poster_file_ids[start : start + 400]
                for media_file in (
                    (await session.execute(select(MediaFile).where(MediaFile.id.in_(chunk)))).scalars().all()
                ):
                    cover_files[media_file.id] = media_file
            owner_ids = sorted({media_file.item_id for media_file in cover_files.values()})
            for start in range(0, len(owner_ids), 400):
                chunk = owner_ids[start : start + 400]
                for owner in (
                    (await session.execute(select(MediaItem).where(MediaItem.id.in_(chunk)))).scalars().all()
                ):
                    cover_owners[owner.id] = owner
            invalid_parents: list[MediaItem] = []
            for parent in file_cover_parents:
                poster_file_id = str(parent.poster or "")[5:]
                poster_file = cover_files.get(poster_file_id)
                valid_cover = False
                if poster_file is not None and poster_file.missing_at is None:
                    owner = cover_owners.get(poster_file.item_id)
                    valid_cover = (
                        owner is not None and owner.deleted_at is None and owner.parent_id == parent.id
                    )
                if not valid_cover:
                    invalid_parents.append(parent)
            invalid_ids = [parent.id for parent in invalid_parents]
            first_files: dict[str, str] = {}
            for start in range(0, len(invalid_ids), 400):
                chunk = invalid_ids[start : start + 400]
                ranked = (
                    select(
                        MediaItem.parent_id.label("parent_id"),
                        MediaFile.id.label("file_id"),
                        func.row_number()
                        .over(
                            partition_by=MediaItem.parent_id,
                            order_by=[MediaItem.sort_index, MediaFile.added_at],
                        )
                        .label("rn"),
                    )
                    .select_from(MediaFile)
                    .join(MediaItem, MediaItem.id == MediaFile.item_id)
                    .where(
                        MediaItem.parent_id.in_(chunk),
                        MediaItem.deleted_at.is_(None),
                        MediaFile.missing_at.is_(None),
                    )
                    .subquery()
                )
                rows = (
                    await session.execute(
                        select(ranked.c.parent_id, ranked.c.file_id).where(ranked.c.rn == 1)
                    )
                ).all()
                for parent_id, file_id in rows:
                    if parent_id:
                        first_files[str(parent_id)] = str(file_id)
            for parent in invalid_parents:
                replacement_id = first_files.get(parent.id)
                replacements[parent.id] = f"file:{replacement_id}" if replacement_id else None
        for parent in parents:
            extra = dict(parent.extra or {})
            count = counts.get(parent.id, 0)
            changed = extra.get(key) != count or legacy_key in extra
            if changed:
                extra[key] = count
                extra.pop(legacy_key, None)
            if (
                spec.structure == "photo_album"
                and (parent.poster or "").startswith("file:")
                and parent.id in replacements
            ):
                new_cover = replacements[parent.id]
                parent.poster = new_cover
                parent.backdrop = new_cover
                changed = True
            if changed:
                parent.extra = extra
                parent.updated_at = utcnow()

    async def _resolve_album(
        self,
        session: AsyncSession,
        spec: KindSpec,
        library_id: str,
        parsed: ParsedName,
        stem: str,
        dir_parts: list[str],
        tags: dict[str, Any],
    ) -> tuple[MediaItem, bool, MediaItem]:
        media_dirs = [part for part in dir_parts if not _DISC_DIR_RE.match(part)]
        folder_album = media_dirs[-1] if media_dirs else ""
        folder_artist = media_dirs[-2] if len(media_dirs) >= 2 else ""
        album_title = str(tags.get("album") or folder_album or "未知专辑")
        track_artist = str(tags.get("artist") or folder_artist or "未知艺术家")
        album_artist_tag = str(tags.get("album_artist") or "").strip()
        # An explicit album-artist tag wins; otherwise a two-level Artist/Album folder keeps
        # compilation tracks (different per-track artists) in one album.
        if album_artist_tag:
            artist = album_artist_tag
        elif len(media_dirs) >= 2:
            artist = folder_artist
        else:
            artist = track_artist

        candidates = (
            (
                await session.execute(
                    select(MediaItem).where(
                        MediaItem.kind == spec.kind,
                        MediaItem.library_id == library_id,
                        func.lower(MediaItem.title) == album_title.lower(),
                    )
                )
            )
            .scalars()
            .all()
        )
        album = next((c for c in candidates if (c.extra or {}).get("artist") == artist), None)
        new_top = False
        if album is None:
            album = MediaItem(
                kind=spec.kind,
                library_id=library_id,
                title=album_title,
                sort_title=to_sort_title(album_title),
                year=tags.get("year"),
                status="discovered",
                extra={"artist": artist},
                genres=[],
                tags=[],
            )
            session.add(album)
            await session.flush()
            new_top = True

        track_title = str(tags.get("title") or fallback_title(stem))
        track_number = tags.get("track")
        if not isinstance(track_number, int) or track_number < 1:
            track_number = None
        disc_number = tags.get("disc")
        if not isinstance(disc_number, int) or disc_number < 1:
            disc_number = None
        if disc_number is None:
            disc_number = next(
                (found for part in reversed(dir_parts) if (found := _parse_disc_dir(part)) is not None),
                None,
            )
        tr_kind = track_kind(spec.kind)
        existing_tracks = [
            row
            for row in (
                (
                    await session.execute(
                        select(MediaItem).where(
                            MediaItem.parent_id == album.id,
                            MediaItem.kind == tr_kind,
                            MediaItem.deleted_at.is_(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
        ]

        def same_track(candidate: MediaItem) -> bool:
            if (candidate.title or "").lower() != track_title.lower():
                return False
            candidate_disc: int | None = None
            raw_disc = (candidate.extra or {}).get("disc")
            if isinstance(raw_disc, int) and raw_disc >= 1:
                candidate_disc = raw_disc
            elif isinstance(raw_disc, str) and raw_disc.strip().isdigit():
                parsed_disc = int(raw_disc.strip())
                candidate_disc = parsed_disc if parsed_disc >= 1 else None
            if candidate_disc != disc_number:
                return False
            return not (
                track_number is not None
                and candidate.episode_number is not None
                and int(candidate.episode_number) != int(track_number)
            )

        track = next((candidate for candidate in existing_tracks if same_track(candidate)), None)
        if track is None:
            if track_number is None:
                max_no = (
                    await session.execute(
                        select(func.max(MediaItem.episode_number)).where(
                            MediaItem.parent_id == album.id, MediaItem.kind == tr_kind
                        )
                    )
                ).scalar_one_or_none()
                track_number = int(max_no or 0) + 1
            track_extra: dict[str, Any] = {
                "artist": track_artist,
                "album": album_title,
                "track": int(track_number),
            }
            if artist != track_artist:
                track_extra["album_artist"] = artist
            if disc_number is not None:
                track_extra["disc"] = disc_number
            sort_index = (
                float(int(track_number) + (disc_number - 1) * 1000) if disc_number else float(track_number)
            )
            track = MediaItem(
                kind=tr_kind,
                library_id=library_id,
                parent_id=album.id,
                series_id=album.id,
                episode_number=int(track_number),
                sort_index=sort_index,
                title=track_title,
                sort_title=f"{album.sort_title} {int(track_number):03d}",
                status="ready",
                extra=track_extra,
            )
            session.add(track)
            await session.flush()
        return album, new_top, track

    async def _resolve_photo(
        self,
        session: AsyncSession,
        spec: KindSpec,
        library_id: str,
        library_name: str,
        stem: str,
        dir_parts: list[str],
        entry: FoundEntry,
        image_size: dict[str, Any],
    ) -> tuple[MediaItem, bool, MediaItem]:
        album_title = dir_parts[0] if dir_parts else library_name
        album = await self._find_child(
            session,
            spec.kind,
            conditions=[
                MediaItem.library_id == library_id,
                func.lower(MediaItem.title) == album_title.lower(),
            ],
        )
        new_top = False
        if album is None:
            album = MediaItem(
                kind=spec.kind,
                library_id=library_id,
                title=album_title,
                sort_title=to_sort_title(album_title),
                status="discovered",
                extra={"photoCount": 0},
            )
            session.add(album)
            await session.flush()
            new_top = True

        title = fallback_title(stem) or "未命名照片"
        image = MediaItem(
            kind=image_kind(spec.kind),
            library_id=library_id,
            parent_id=album.id,
            series_id=album.id,
            sort_index=float(entry.mtime),
            title=title,
            sort_title=title.lower(),
            status="ready",
            extra={"width": image_size.get("width", 0), "height": image_size.get("height", 0)},
        )
        session.add(image)
        await session.flush()
        album.extra = {
            **(album.extra or {}),
            "photoCount": int((album.extra or {}).get("photoCount", 0)) + 1,
        }
        return album, new_top, image

    async def _resolve_single(
        self,
        session: AsyncSession,
        spec: KindSpec,
        library_id: str,
        parsed: ParsedName,
        stem: str,
        dir_parts: list[str],
        parser: NameParser,
    ) -> tuple[MediaItem, bool, MediaItem]:
        title = parsed.title
        year = parsed.year
        if not title:
            if dir_parts and _GENERIC_STEMS.match(stem):
                parsed_dir = parser.parse(dir_parts[-1], spec.kind)
                title = parsed_dir.title or dir_parts[-1]
                year = year or parsed_dir.year
            else:
                title = fallback_title(stem)
        title = title or "未命名"
        conditions: list[Any] = [
            MediaItem.library_id == library_id,
            func.lower(MediaItem.title) == title.lower(),
        ]
        existing = await self._find_child(session, spec.kind, conditions=conditions)
        if existing is not None and existing.year and year and existing.year != year:
            existing = None
        if existing is not None:
            return existing, False, existing
        extra: dict[str, Any] = {}
        if parsed.group:
            extra["release_group"] = parsed.group
        if spec.kind == "short_video" and dir_parts:
            extra["author"] = dir_parts[0]
        item = MediaItem(
            kind=spec.kind,
            library_id=library_id,
            title=title,
            sort_title=to_sort_title(title),
            year=year,
            air_date=parsed.air_date,
            status="discovered",
            extra=extra,
        )
        session.add(item)
        await session.flush()
        return item, True, item

    # -- files, streams, subtitles, thumbnails ------------------------------------------------

    @staticmethod
    def _stream_row(file_id: str, stream: Any, *, is_external: bool = False) -> MediaStream:
        return MediaStream(
            file_id=file_id,
            idx=stream.idx,
            kind=stream.kind,
            codec=stream.codec,
            profile=stream.profile,
            width=stream.width,
            height=stream.height,
            channels=stream.channels,
            sample_rate=stream.sample_rate,
            bitrate=stream.bitrate,
            language=stream.language,
            title=stream.title,
            is_default=stream.is_default,
            is_forced=stream.is_forced,
            is_external=is_external,
            path=getattr(stream, "path", None),
            format=stream.format,
        )

    async def _create_file(
        self,
        session: AsyncSession,
        spec: KindSpec,
        item: MediaItem,
        entry: FoundEntry,
        probe: ProbeResult | None,
        ext: str,
        mclass: str,
        image_size: dict[str, Any],
    ) -> MediaFile:
        now = utcnow()
        file = MediaFile(
            item_id=item.id,
            storage_id=entry.storage_id,
            root_path=entry.root_path,
            rel_path=entry.rel_path,
            size=entry.size,
            mtime=entry.mtime,
            fingerprint=entry.fingerprint,
            container=(probe.container if probe else "") or ext,
            duration_ms=probe.duration_ms if probe else 0,
            width=probe.width if probe else int(image_size.get("width") or 0),
            height=probe.height if probe else int(image_size.get("height") or 0),
            video_codec=probe.video_codec if probe else "",
            audio_codec=probe.audio_codec if probe else "",
            bitrate=probe.bitrate if probe else 0,
            probe=probe.raw if probe else {},
            added_at=now,
        )
        session.add(file)
        await session.flush()
        if probe is not None:
            for stream in probe.streams:
                session.add(self._stream_row(file.id, stream))
        if mclass == "video" and item.kind in {spec.kind, episode_kind(spec.kind)}:
            # Relative ordering of single items is by added time for "recent" sorting.
            _ = mclass
        return file

    def _external_subtitle_specs(self, entry: FoundEntry, siblings: list[Path]) -> list[dict[str, str]]:
        abs_path = Path(entry.abs_path)
        rel = PurePosixPath(entry.rel_path)
        rel_dir = "" if str(rel.parent) == "." else rel.parent.as_posix()
        stem = abs_path.stem
        specs: list[dict[str, str]] = []
        seen: set[str] = set()
        for sibling in siblings:
            try:
                if not sibling.is_file():
                    continue
            except OSError:
                continue
            ext = sibling.suffix.lower().lstrip(".")
            if ext not in SUB_EXTS:
                continue
            sib_stem = sibling.stem
            if not subtitle_matches_stem(stem, sib_stem):
                continue
            rel_name = f"{rel_dir}/{sibling.name}" if rel_dir else sibling.name
            label = sib_stem[len(stem) :]
            language = guess_language(label) or guess_language(sibling.name)
            stored_path = (
                str(sibling) if entry.storage_id != "local" else f"{entry.root_path.rstrip('/')}/{rel_name}"
            )
            if stored_path in seen:
                continue
            seen.add(stored_path)
            specs.append(
                {
                    "codec": ext,
                    "format": ext,
                    "language": language,
                    "path": stored_path,
                }
            )
        return specs

    async def _attach_external_subtitles(
        self,
        session: AsyncSession,
        file: MediaFile,
        entry: FoundEntry,
        rel_dir: str,
        spec: KindSpec,
    ) -> None:
        _ = rel_dir, spec
        directory = Path(entry.abs_path).parent
        try:
            siblings = await asyncio.to_thread(lambda: sorted(directory.iterdir()))
        except OSError:
            return
        for item in self._external_subtitle_specs(entry, siblings):
            session.add(
                MediaStream(
                    file_id=file.id,
                    idx=0,
                    kind="subtitle",
                    codec=item["codec"],
                    language=item["language"],
                    title=None,
                    is_external=True,
                    path=item["path"],
                    format=item["format"],
                )
            )

    @staticmethod
    def _is_online_subtitle_path(path: str | None, online_dir: Path) -> bool:
        if not path:
            return False
        try:
            resolved = Path(path).resolve()
        except (OSError, ValueError):
            return False
        return resolved == online_dir or online_dir in resolved.parents

    async def _sync_external_subtitles_batch(
        self,
        spec: KindSpec,
        targets: list[tuple[str, FoundEntry]],
        dir_cache: dict[str, list[Path]],
        progress: JobContext | None = None,
    ) -> None:
        """Synchronize sidecar subtitle tracks for all indexed video files in one DB pass."""

        online_dir = (self.settings.cache_dir / "subtitles" / "online").resolve()
        prepared: list[tuple[str, dict[str, dict[str, str]]]] = []
        for file_id, entry in targets:
            if progress is not None:
                progress.check_cancelled()
            ext = entry.abs_path.rsplit(".", 1)[-1].lower()
            if media_class_for(ext, spec) != "video":
                continue
            directory = Path(entry.abs_path).parent
            cache_key = str(directory)
            siblings = dir_cache.get(cache_key) if cache_key in dir_cache else None
            if siblings is None:
                try:
                    siblings = await asyncio.to_thread(lambda p=directory: sorted(p.iterdir()))
                except OSError:
                    siblings = []
                dir_cache[cache_key] = siblings
            desired = self._external_subtitle_specs(entry, siblings)
            prepared.append((file_id, {item["path"]: item for item in desired}))
        if not prepared:
            return

        async with self.ctx.sessionmaker() as session:
            existing_by_file: dict[str, list[MediaStream]] = {}
            file_ids = [file_id for file_id, _desired in prepared]
            for start in range(0, len(file_ids), 400):
                chunk = file_ids[start : start + 400]
                rows = (
                    (
                        await session.execute(
                            select(MediaStream).where(
                                MediaStream.file_id.in_(chunk),
                                MediaStream.kind == "subtitle",
                                MediaStream.is_external.is_(True),
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                for stream in rows:
                    existing_by_file.setdefault(stream.file_id, []).append(stream)

            changed = False
            for file_id, desired_by_path in prepared:
                existing = existing_by_file.get(file_id, [])
                managed = [
                    stream
                    for stream in existing
                    if stream.path
                    and Path(stream.path).is_absolute()
                    and not self._is_online_subtitle_path(stream.path, online_dir)
                ]
                existing_paths = {str(stream.path or "") for stream in managed}
                for stream in managed:
                    path = str(stream.path or "")
                    if path in desired_by_path:
                        item = desired_by_path[path]
                        if (
                            stream.language != item["language"]
                            or stream.format != item["format"]
                            or stream.codec != item["codec"]
                        ):
                            stream.language = item["language"]
                            stream.format = item["format"]
                            stream.codec = item["codec"]
                            changed = True
                        continue
                    await session.delete(stream)
                    changed = True
                for path, item in desired_by_path.items():
                    if path in existing_paths:
                        continue
                    session.add(
                        MediaStream(
                            file_id=file_id,
                            idx=0,
                            kind="subtitle",
                            codec=item["codec"],
                            language=item["language"],
                            title=None,
                            is_external=True,
                            path=path,
                            format=item["format"],
                        )
                    )
                    changed = True
            if changed:
                await session.commit()

    async def _make_backdrop(self, abs_path: str, duration_ms: int) -> str | None:
        at = 2.0 if duration_ms > 8000 else 0.0
        tmp_dir = self.settings.cache_dir / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        tmp = tmp_dir / f"frame_{Path(abs_path).stem}_{abs(hash(abs_path)) % 100000}.jpg"
        ok = await extract_video_frame(self.settings, abs_path, tmp, at)
        if not ok and at > 0:
            ok = await extract_video_frame(self.settings, abs_path, tmp, 0.0)
        if not ok:
            with contextlib.suppress(OSError):
                tmp.unlink()
            return None
        try:
            data = await asyncio.to_thread(tmp.read_bytes)
            return await asyncio.to_thread(self.ctx.images.import_bytes, data)
        except Exception:
            logger.warning("failed to import video frame", path=abs_path)
            return None
        finally:
            with contextlib.suppress(OSError):
                tmp.unlink()

    # -- progress helper ---------------------------------------------------------------

    @staticmethod
    async def _report(progress: JobContext | None, pct: float, message: str) -> None:
        if progress is not None:
            await progress.progress(pct, message)
