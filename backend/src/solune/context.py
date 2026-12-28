"""Application context: wires kernel services together (single container per app)."""

from __future__ import annotations

import asyncio
import time
import weakref
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from .cast import CastService
from .config import Settings
from .danmaku import DanmakuService
from .db import create_engine, create_sessionmaker
from .events import EventBus
from .hardware import HardwareInfo
from .images import ImageService
from .intro_detect import IntroDetectionService
from .jobs import JobContext, JobQueue
from .marketplace import MarketplaceService
from .metadata import MetadataService
from .models import Storage
from .party import PartyManager
from .playback import TranscodeManager
from .plugins.registry import ExtensionRegistry
from .plugins.runtime import PluginRuntime
from .scanner import Scanner
from .search import SearchService
from .storage import StorageManager
from .subtitles_online import AssistantService, SubtitleSearchService
from .ws import WsHub


@dataclass
class AppContext:
    settings: Settings
    engine: AsyncEngine
    sessionmaker: async_sessionmaker[AsyncSession]
    secret: str
    registry: ExtensionRegistry
    events: EventBus
    jobs: JobQueue
    runtime: PluginRuntime
    storages: StorageManager
    images: ImageService
    search: SearchService
    metadata: MetadataService
    scanner: Scanner
    transcode: TranscodeManager
    ws: WsHub
    started_at: float = 0.0
    hardware: HardwareInfo = field(default_factory=HardwareInfo)
    party: PartyManager = field(default_factory=PartyManager)
    danmaku: DanmakuService = None  # type: ignore[assignment]
    subtitle_search: SubtitleSearchService = None  # type: ignore[assignment]
    assistant: AssistantService = None  # type: ignore[assignment]
    cast: CastService = None  # type: ignore[assignment]
    marketplace: MarketplaceService = None  # type: ignore[assignment]
    intro: IntroDetectionService = None  # type: ignore[assignment]
    setup_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    admin_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    login_failures: dict[str, list[float]] = field(default_factory=dict)
    login_locks: dict[str, asyncio.Lock] = field(default_factory=dict)
    # Weak single-flight locks keyed by subtitle cache path; waiters keep their lock alive.
    subtitle_locks: Any = field(default_factory=weakref.WeakValueDictionary)
    _ffmpeg_status: tuple[float, bool] | None = None
    _ffmpeg_probe_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def ffmpeg_available(self, *, refresh: bool = False, ttl_seconds: float = 60.0) -> bool:
        """Whether ffmpeg/ffprobe respond, cached briefly so dashboard polling stays cheap."""

        cached = self._ffmpeg_status
        now = time.monotonic()
        if not refresh and cached is not None and now - cached[0] < ttl_seconds:
            return cached[1]
        async with self._ffmpeg_probe_lock:
            cached = self._ffmpeg_status
            now = time.monotonic()
            if not refresh and cached is not None and now - cached[0] < ttl_seconds:
                return cached[1]
            from .probe import ffmpeg_available as probe_ffmpeg

            result = await probe_ffmpeg(self.settings)
            self._ffmpeg_status = (time.monotonic(), result)
            return result

    @classmethod
    def create(cls, settings: Settings) -> AppContext:
        settings.ensure_dirs()
        secret = settings.resolve_secret()
        engine = create_engine(settings.async_db_url())
        sessionmaker = create_sessionmaker(engine)
        registry = ExtensionRegistry()
        events = EventBus()
        jobs = JobQueue(sessionmaker, events)
        ctx = cls(
            settings=settings,
            engine=engine,
            sessionmaker=sessionmaker,
            secret=secret,
            registry=registry,
            events=events,
            jobs=jobs,
            runtime=None,  # type: ignore[arg-type]
            storages=StorageManager(settings),
            images=ImageService(
                settings.images_dir,
                settings.photos_dir,
                max_bytes=max(0, int(getattr(settings, "image_cache_mb", 0) or 0)) * 1024 * 1024,
            ),
            search=SearchService(),
            metadata=None,  # type: ignore[arg-type]
            scanner=None,  # type: ignore[arg-type]
            transcode=None,  # type: ignore[arg-type]
            ws=WsHub(),
            started_at=time.time(),
        )
        ctx.runtime = PluginRuntime(ctx)
        ctx.storages.bind(registry)
        ctx.metadata = MetadataService(ctx)
        ctx.scanner = Scanner(ctx)
        ctx.transcode = TranscodeManager(ctx)
        ctx.danmaku = DanmakuService(ctx)
        ctx.subtitle_search = SubtitleSearchService(ctx)
        ctx.assistant = AssistantService(ctx)
        ctx.cast = CastService(ctx)
        ctx.marketplace = MarketplaceService(ctx)
        ctx.intro = IntroDetectionService(ctx)
        ctx.ws.bind_events(events)
        _register_core_tasks(ctx)
        return ctx

    async def dispose(self) -> None:
        self.storages.close_all()
        await self.engine.dispose()


def _register_core_tasks(ctx: AppContext) -> None:
    async def handle_scan(payload: dict[str, Any], progress: JobContext) -> dict[str, Any]:
        return await ctx.scanner.scan_library(
            str(payload["libraryId"]), progress, full=bool(payload.get("full"))
        )

    ctx.jobs.tasks.register("scan.library", handle_scan, plugin_id="core", queue="scan", max_concurrent=1)


async def ensure_default_storage(ctx: AppContext) -> None:
    """Make sure the built-in local storage row exists."""

    async with ctx.sessionmaker() as session:
        row = (
            (await session.execute(select(Storage).where(Storage.plugin_id == "local").limit(1)))
            .scalars()
            .first()
        )
        if row is None:
            session.add(Storage(id="local", plugin_id="local", name="本地存储", config={}))
            await session.commit()
