"""In-process async event bus with bounded queue and per-handler timeouts."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
from collections import defaultdict
from collections.abc import Callable
from typing import Any

import structlog

logger = structlog.get_logger("solune.events")

Handler = Callable[[dict[str, Any]], Any]


class EventBus:
    """Fire-and-forget pub/sub used by the kernel and plugins.

    Domain events are published after the producing transaction commits. Slow or
    failing subscribers never block publishers: dispatch happens on a dedicated
    worker with a bounded queue and a per-handler timeout.
    """

    def __init__(self, max_queue: int = 4000, handler_timeout: float = 15.0) -> None:
        self._subs: dict[str, list[tuple[str | None, Handler]]] = defaultdict(list)
        self._all_subs: list[Callable[[str, dict[str, Any]], Any]] = []
        self._queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue(maxsize=max_queue)
        self._worker: asyncio.Task[None] | None = None
        self._handler_timeout = handler_timeout

    # -- lifecycle ------------------------------------------------------------

    def start(self) -> None:
        if self._worker is None or self._worker.done():
            self._worker = asyncio.create_task(self._consume(), name="solune-event-bus")

    async def stop(self) -> None:
        worker, self._worker = self._worker, None
        if worker is None:
            return
        with contextlib.suppress(asyncio.QueueFull):
            self._queue.put_nowait(None)
        try:
            await asyncio.wait_for(worker, timeout=3.0)
        except (TimeoutError, asyncio.CancelledError):
            worker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await worker

    # -- subscriptions ----------------------------------------------------------

    def subscribe(self, event_type: str, handler: Handler, plugin_id: str | None = None) -> None:
        self._subs[event_type].append((plugin_id, handler))

    def subscribe_all(self, handler: Callable[[str, dict[str, Any]], Any]) -> None:
        """Subscribe to every event type (kernel-only; receives ``(event_type, payload)``)."""

        self._all_subs.append(handler)

    def unsubscribe_plugin(self, plugin_id: str) -> None:
        for event_type in list(self._subs):
            remaining = [(p, h) for p, h in self._subs[event_type] if p != plugin_id]
            if remaining:
                self._subs[event_type] = remaining
            else:
                del self._subs[event_type]

    # -- publishing -------------------------------------------------------------

    def publish(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        """Queue an event for dispatch. Safe to call from sync code inside the loop."""

        if self._worker is None or self._worker.done():
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                return
            self.start()
        item = (event_type, payload or {})
        try:
            self._queue.put_nowait(item)
        except asyncio.QueueFull:
            dropped_name = event_type
            with contextlib.suppress(asyncio.QueueEmpty):
                dropped = self._queue.get_nowait()
                dropped_name = dropped[0] if isinstance(dropped, tuple) else "shutdown"
                self._queue.task_done()
            logger.warning("event queue full, dropping oldest event", dropped=dropped_name)
            with contextlib.suppress(asyncio.QueueFull):
                self._queue.put_nowait(item)

    async def drain(self) -> None:
        """Wait until all queued events have been dispatched (mainly for tests)."""

        if self._worker is not None and not self._worker.done():
            await asyncio.wait_for(self._queue.join(), timeout=10.0)

    async def _consume(self) -> None:
        while True:
            item = await self._queue.get()
            try:
                if item is None:
                    return
                event_type, payload = item
                await self._dispatch(event_type, payload)
            finally:
                self._queue.task_done()

    async def _dispatch(self, event_type: str, payload: dict[str, Any]) -> None:
        handlers = list(self._subs.get(event_type, ())) + list(self._subs.get("*", ()))
        calls = [self._invoke(handler, payload, event_type, plugin_id) for plugin_id, handler in handlers]
        calls.extend(
            self._invoke(handler, (event_type, payload), event_type, "__kernel__", pass_args=True)
            for handler in list(self._all_subs)
        )
        if calls:
            await asyncio.gather(*calls)

    async def _invoke(
        self,
        handler: Callable[..., Any],
        payload: Any,
        event_type: str,
        source: str | None,
        *,
        pass_args: bool = False,
    ) -> None:
        try:
            if inspect.iscoroutinefunction(handler):
                result = handler(*payload) if pass_args else handler(payload)
            else:
                # Sync handlers may perform blocking I/O or CPU work: run them in a worker thread
                # and still enforce the per-handler timeout instead of stalling the event loop.
                args = payload if pass_args else (payload,)
                result = await asyncio.wait_for(
                    asyncio.to_thread(handler, *args), timeout=self._handler_timeout
                )
            if inspect.isawaitable(result):
                await asyncio.wait_for(result, timeout=self._handler_timeout)
        except Exception:
            logger.exception("event handler failed", event_type=event_type, plugin=source)
