"""Persistent background job queue backed by the ``jobs`` table."""

from __future__ import annotations

import asyncio
import contextlib
import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import Enum
from pathlib import PurePath
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .events import EventBus
from .models import Job, utcnow

logger = structlog.get_logger("solune.jobs")

JobHandler = Callable[[dict[str, Any], "JobContext"], Awaitable[dict[str, Any] | None]]
MAX_ERROR_CHARS = 2000


def _json_safe(value: Any, depth: int = 0) -> Any:
    """Convert handler results into bounded JSON-compatible values before persisting."""

    if depth > 6:
        return str(value)[:500]
    if value is None or isinstance(value, (str, int, bool)):
        return value[:2000] if isinstance(value, str) else value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Enum):
        return _json_safe(value.value, depth + 1)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, PurePath):
        return str(value)[:2000]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= 500:
                break
            out[str(key)[:256]] = _json_safe(item, depth + 1)
        return out
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_json_safe(item, depth + 1) for item in list(value)[:500]]
    return str(value)[:2000]


def _safe_result(result: Any) -> dict[str, Any]:
    if result is None:
        return {}
    if isinstance(result, dict):
        safe = _json_safe(result)
        return safe if isinstance(safe, dict) else {}
    return {"value": _json_safe(result)}


class JobCancelled(Exception):
    """Raised inside a running handler when its job was cancelled."""


@dataclass(slots=True)
class TaskSpec:
    type: str
    handler: JobHandler
    plugin_id: str = "core"
    queue: str = "default"
    max_concurrent: int = 1


class TaskRegistry:
    """Maps job type names to handlers (core handlers and plugin handlers)."""

    def __init__(self) -> None:
        self._tasks: dict[str, TaskSpec] = {}

    def register(
        self,
        type_name: str,
        handler: JobHandler,
        *,
        plugin_id: str = "core",
        queue: str = "default",
        max_concurrent: int = 1,
    ) -> None:
        existing = self._tasks.get(type_name)
        if existing is not None and existing.plugin_id != plugin_id:
            raise PermissionError(f"job type {type_name!r} is already owned by {existing.plugin_id!r}")
        self._tasks[type_name] = TaskSpec(
            type=type_name,
            handler=handler,
            plugin_id=plugin_id,
            queue=queue,
            max_concurrent=max_concurrent,
        )

    def unregister_plugin(self, plugin_id: str) -> None:
        for key in [k for k, spec in self._tasks.items() if spec.plugin_id == plugin_id]:
            self._tasks.pop(key, None)

    def get(self, type_name: str) -> TaskSpec | None:
        return self._tasks.get(type_name)

    def all(self) -> list[TaskSpec]:
        return list(self._tasks.values())


class JobContext:
    """Handed to job handlers: payload, progress reporting and cancellation checks."""

    def __init__(self, job: Job, queue: JobQueue) -> None:
        self.job_id = job.id
        self.type = job.type
        self.payload = job.payload
        self._queue = queue

    def is_cancelled(self) -> bool:
        return self.job_id in self._queue._cancelled

    async def progress(self, pct: float, message: str = "") -> None:
        self.check_cancelled()
        await self._queue.update_job(
            self.job_id,
            progress=max(0.0, min(1.0, float(pct))),
            message=message,
        )

    def check_cancelled(self) -> None:
        if self.is_cancelled():
            raise JobCancelled(self.job_id)


class JobQueue:
    """Database-backed job queue with a small asyncio worker pool.

    Queues: ``scan`` (1 worker, heavy library scans), ``default`` (2), ``io`` (2).
    """

    QUEUE_SIZES: dict[str, int] = {"scan": 1, "default": 2, "io": 2}

    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        events: EventBus,
        tasks: TaskRegistry | None = None,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._events = events
        self.tasks = tasks or TaskRegistry()
        self._workers: list[asyncio.Task[None]] = []
        self._waiters: set[asyncio.Future[None]] = set()
        self._wake_epoch = 0
        self._claim_lock = asyncio.Lock()
        self._cancelled: set[str] = set()
        self._type_sems: dict[str, asyncio.Semaphore] = {}
        self._started = False

    # -- lifecycle --------------------------------------------------------------

    async def start(self) -> None:
        if self._started:
            return
        await self.recover()
        self._started = True
        for queue, count in self.QUEUE_SIZES.items():
            for index in range(count):
                self._workers.append(
                    asyncio.create_task(self._worker(queue), name=f"solune-job-{queue}-{index}")
                )

    async def stop(self) -> None:
        self._started = False
        workers, self._workers = self._workers, []
        for worker in workers:
            worker.cancel()
        for worker in workers:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await worker

    async def recover(self) -> None:
        """Return interrupted jobs to ``pending`` so they are picked up again."""

        async with self._sessionmaker() as session:
            rows = (await session.execute(select(Job).where(Job.status == "running"))).scalars().all()
            for job in rows:
                job.status = "pending"
                job.started_at = None
                job.message = "已从上次中断中恢复"
                self._cancelled.discard(job.id)
            if rows:
                await session.commit()
        self._wakeup()

    # -- public API ---------------------------------------------------------------

    async def submit(
        self,
        type_name: str,
        payload: dict[str, Any] | None = None,
        *,
        queue: str = "default",
        priority: int = 0,
        max_attempts: int = 1,
        created_by: str | None = None,
        dedupe: bool = False,
    ) -> Job:
        payload = payload or {}
        if queue not in self.QUEUE_SIZES:
            queue = "default"
        # Serialize dedupe check + insert so concurrent callers cannot create duplicate active jobs.
        async with self._claim_lock, self._sessionmaker() as session:
            if dedupe:
                active = (
                    (
                        await session.execute(
                            select(Job).where(
                                Job.type == type_name,
                                Job.status.in_(("pending", "running")),
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                for job in active:
                    if job.payload == payload and job.queue == queue:
                        return job
            job = Job(
                type=type_name,
                queue=queue,
                priority=priority,
                payload=payload,
                max_attempts=max(1, max_attempts),
                created_by=created_by,
            )
            session.add(job)
            await session.commit()
            await session.refresh(job)
        self._emit(job)
        self._wakeup()
        return job

    async def get(self, job_id: str) -> Job | None:
        async with self._sessionmaker() as session:
            return await session.get(Job, job_id)

    async def list_jobs(
        self,
        *,
        status: str | None = None,
        type_name: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[Job], int]:
        from sqlalchemy import func

        async with self._sessionmaker() as session:
            stmt = select(Job)
            count_stmt = select(func.count()).select_from(Job)
            if status:
                stmt = stmt.where(Job.status == status)
                count_stmt = count_stmt.where(Job.status == status)
            if type_name:
                stmt = stmt.where(Job.type == type_name)
                count_stmt = count_stmt.where(Job.type == type_name)
            stmt = stmt.order_by(Job.created_at.desc(), Job.id.desc()).limit(limit).offset(offset)
            rows = (await session.execute(stmt)).scalars().all()
            total = int((await session.execute(count_stmt)).scalar_one())
            return list(rows), total

    async def cancel(self, job_id: str) -> bool:
        # Serialize with ``_claim``: otherwise a worker could move a pending job to running
        # between our status check and update, producing a cancelled DB row that still runs.
        async with self._claim_lock, self._sessionmaker() as session:
            job = await session.get(Job, job_id)
            if job is None:
                return False
            if job.status == "pending":
                job.status = "cancelled"
                job.message = "已取消"
                job.finished_at = utcnow()
                await session.commit()
                self._cancelled.discard(job_id)
                self._emit(job)
                return True
            if job.status == "running":
                self._cancelled.add(job_id)
                return True
        return False

    async def retry(self, job_id: str) -> Job | None:
        # Serialize with ``_claim``/``cancel`` so a retried job cannot be claimed between
        # our commit and refresh (which would leak a running state into the response).
        async with self._claim_lock, self._sessionmaker() as session:
            job = await session.get(Job, job_id)
            if job is None or job.status not in {"failed", "cancelled"}:
                return None
            job.status = "pending"
            self._cancelled.discard(job.id)
            job.attempts = 0
            job.progress = 0.0
            job.result = {}
            job.error = None
            job.message = ""
            job.finished_at = None
            job.started_at = None
            job.run_after = utcnow()
            await session.commit()
            await session.refresh(job)
        self._emit(job)
        self._wakeup()
        return job

    # -- internals ------------------------------------------------------------------

    def _wakeup(self) -> None:
        self._wake_epoch += 1
        waiters, self._waiters = self._waiters, set()
        for waiter in waiters:
            if not waiter.done():
                waiter.set_result(None)

    def _emit(self, job: Job) -> None:
        self._events.publish(
            "job.updated",
            {
                "id": job.id,
                "type": job.type,
                "queue": job.queue,
                "status": job.status,
                "progress": job.progress,
                "message": job.message,
                "error": job.error,
                "result": job.result,
            },
        )

    async def update_job(self, job_id: str, **fields: Any) -> None:
        async with self._sessionmaker() as session:
            job = await session.get(Job, job_id)
            if job is None:
                return
            for key, value in fields.items():
                setattr(job, key, value)
            await session.commit()
            await session.refresh(job)
        self._emit(job)

    async def _finish_job(
        self,
        job_id: str,
        *,
        result: Any = None,
        error: str | None = None,
        force_cancel: bool = False,
    ) -> None:
        """Finalize a claimed job atomically with ``cancel`` so cancellation is never lost."""

        async with self._claim_lock, self._sessionmaker() as session:
            job = await session.get(Job, job_id)
            if job is None:
                self._cancelled.discard(job_id)
                return
            cancelled = force_cancel or job_id in self._cancelled
            self._cancelled.discard(job_id)
            if cancelled:
                job.status = "cancelled"
                job.message = "已取消"
                if error is not None:
                    job.error = error
                job.finished_at = utcnow()
            elif error is not None:
                if job.attempts < job.max_attempts:
                    delay = min(300, 5 * (2 ** max(0, job.attempts - 1)))
                    job.status = "pending"
                    job.message = f"将在 {delay} 秒后重试"
                    job.run_after = utcnow() + timedelta(seconds=delay)
                    job.error = error
                else:
                    job.status = "failed"
                    job.message = ""
                    job.error = error
                    job.finished_at = utcnow()
            else:
                job.status = "succeeded"
                job.progress = 1.0
                job.message = ""
                job.error = None
                job.result = _safe_result(result)
                job.finished_at = utcnow()
            await session.commit()
            await session.refresh(job)
        self._emit(job)

    async def _claim(self, queue: str) -> Job | None:
        async with self._claim_lock, self._sessionmaker() as session:
            now = utcnow()
            due = (
                (
                    await session.execute(
                        select(Job)
                        .where(
                            Job.queue == queue,
                            Job.status == "pending",
                            Job.run_after <= now,
                        )
                        .order_by(Job.priority.desc(), Job.created_at.asc())
                        .limit(1)
                    )
                )
                .scalars()
                .all()
            )
            if not due:
                return None
            job = due[0]
            job.status = "running"
            job.started_at = now
            job.attempts += 1
            job.message = "运行中"
            await session.commit()
            await session.refresh(job)
            self._emit(job)
            return job

    async def _worker(self, queue: str) -> None:
        loop = asyncio.get_running_loop()
        while True:
            # A wakeup that lands while ``_claim`` awaits the database must make this worker
            # re-poll immediately; a single shared Event cleared by any worker could lose it.
            epoch = self._wake_epoch
            try:
                job = await self._claim(queue)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("failed to claim job", queue=queue)
                job = None
            if job is not None:
                try:
                    await self._run(job)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    # A persistent database error while persisting the final job state must
                    # never kill the worker task itself; keep draining other queued jobs.
                    logger.exception("job worker failed to finalize job", job_id=job.id, type=job.type)
                continue
            if self._wake_epoch != epoch:
                continue
            waiter: asyncio.Future[None] = loop.create_future()
            self._waiters.add(waiter)
            if self._wake_epoch != epoch:
                self._waiters.discard(waiter)
                continue
            try:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(waiter, timeout=1.0)
            finally:
                self._waiters.discard(waiter)

    async def _run(self, job: Job) -> None:
        spec = self.tasks.get(job.type)
        ctx = JobContext(job, self)
        try:
            if spec is None:
                raise RuntimeError(f"no handler registered for job type {job.type!r}")
            semaphore = self._type_sems.get(spec.type)
            if semaphore is None:
                semaphore = asyncio.Semaphore(max(1, int(spec.max_concurrent or 1)))
                self._type_sems[spec.type] = semaphore
            async with semaphore:
                if job.id in self._cancelled:
                    # Cancelled while queued behind the per-type concurrency limit: never run it.
                    await self._finish_job(job.id, force_cancel=True)
                    return
                result = await spec.handler(job.payload, ctx)
            await self._finish_job(job.id, result=result)
        except JobCancelled:
            await self._finish_job(job.id, force_cancel=True)
        except asyncio.CancelledError:
            # Shutdown path: startup recovery resets the job to pending.
            raise
        except Exception as exc:
            logger.exception("job failed", job_id=job.id, type=job.type)
            error_text = f"{type(exc).__name__}: {exc}"[:MAX_ERROR_CHARS]
            await self._finish_job(job.id, error=error_text)
