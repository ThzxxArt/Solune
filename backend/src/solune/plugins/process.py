"""Process-isolated plugin runtime: JSON-RPC over stdin/stdout for ``runtime = "process"`` plugins.

Drop-in plugins can opt out of in-process execution by declaring::

    [plugin]
    runtime = "process"

    [process]
    command = ["python", "worker.py"]
    events = ["item.imported"]

The kernel launches ``command`` inside the plugin directory with a sanitized environment and
talks newline-delimited JSON-RPC (requests ``{id, method, params}`` → responses
``{id, result}`` / ``{id, error}``). External plugins never receive kernel objects, database
sessions or secrets; every capability is mediated through this message channel.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import math
from pathlib import Path
from typing import TYPE_CHECKING, Any

import structlog

from solune_plugin_sdk import (
    EpisodeInfo,
    MetadataCandidate,
    MetadataQuery,
    MetadataResult,
    Plugin,
)

from .sandbox import SandboxSpec, clean_env, sandbox_status

if TYPE_CHECKING:
    from solune_plugin_sdk import PluginContext

logger = structlog.get_logger("solune.plugins.process")

MAX_RESPONSE_BYTES = 4 * 1024 * 1024
RPC_TIMEOUT = 30.0


def _clean_env(plugin_id: str) -> dict[str, str]:
    return clean_env(plugin_id)


def _safe_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError, OverflowError):
        return None


def _safe_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value) if value not in (None, "") else None
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number is not None and math.isfinite(number) else None


def _string_list(value: Any, limit: int = 200) -> list[str]:
    """Coerce a worker-supplied list (or single scalar) into bounded strings."""

    if isinstance(value, (str, int, float)) and not isinstance(value, bool):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for entry in value[:limit]:
        if isinstance(entry, bool) or not isinstance(entry, (str, int, float)):
            continue
        text = str(entry).strip()[:256]
        if text:
            out.append(text)
    return out


def _dict_list(value: Any, limit: int = 200) -> list[dict[str, Any]]:
    if not isinstance(value, (list, tuple)):
        return []
    return [entry for entry in value[:limit] if isinstance(entry, dict)]


def candidate_from_dict(data: dict[str, Any]) -> MetadataCandidate:
    return MetadataCandidate(
        provider=str(data.get("provider") or ""),
        external_id=str(data.get("external_id") or data.get("externalId") or ""),
        title=str(data.get("title") or ""),
        original_title=data.get("original_title") or data.get("originalTitle"),
        year=_safe_int(data.get("year")),
        overview=str(data.get("overview") or ""),
        poster_url=data.get("poster_url") or data.get("posterUrl"),
        backdrop_url=data.get("backdrop_url") or data.get("backdropUrl"),
        score=_safe_float(data.get("score")) or 0.0,
        payload=dict(data.get("payload") or {}) if isinstance(data.get("payload"), dict) else {},
    )


def result_from_dict(data: dict[str, Any]) -> MetadataResult:
    episodes = []
    raw_episodes = data.get("episodes")
    for raw in raw_episodes if isinstance(raw_episodes, (list, tuple)) else []:
        if not isinstance(raw, dict):
            continue
        season = _safe_int(
            raw.get("season_number") if raw.get("season_number") is not None else raw.get("seasonNumber")
        )
        number = _safe_int(
            raw.get("episode_number") if raw.get("episode_number") is not None else raw.get("episodeNumber")
        )
        if number is None:
            continue
        episodes.append(
            EpisodeInfo(
                season_number=season if season is not None else 1,
                episode_number=number,
                title=str(raw.get("title") or "")[:512],
                overview=str(raw.get("overview") or "")[:50000],
                air_date=raw.get("air_date") or raw.get("airDate"),
                still_url=raw.get("still_url") or raw.get("stillUrl"),
            )
        )
    ratings: dict[str, float] = {}
    raw_ratings = data.get("ratings")
    if isinstance(raw_ratings, dict):
        for key, value in list(raw_ratings.items())[:64]:
            number = _safe_float(value)
            if number is not None:
                ratings[str(key)[:64]] = number
    runtime = _safe_int(
        data.get("runtime_ms") if data.get("runtime_ms") is not None else data.get("runtimeMs")
    )
    raw_extra = data.get("extra")
    return MetadataResult(
        provider=str(data.get("provider") or ""),
        external_id=str(data.get("external_id") or data.get("externalId") or ""),
        title=str(data.get("title") or ""),
        original_title=data.get("original_title") or data.get("originalTitle"),
        year=_safe_int(data.get("year")),
        overview=str(data.get("overview") or ""),
        poster_url=data.get("poster_url") or data.get("posterUrl"),
        backdrop_url=data.get("backdrop_url") or data.get("backdropUrl"),
        logo_url=data.get("logo_url") or data.get("logoUrl"),
        ratings=ratings,
        genres=_string_list(data.get("genres")),
        tags=_string_list(data.get("tags")),
        countries=_string_list(data.get("countries")),
        premiere_date=data.get("premiere_date") or data.get("premiereDate"),
        runtime_ms=runtime,
        age_rating=_safe_int(
            data.get("age_rating") if data.get("age_rating") is not None else data.get("ageRating")
        ),
        cast=_dict_list(data.get("cast")),
        seasons=_dict_list(data.get("seasons")),
        episodes=episodes,
        extra=dict(raw_extra) if isinstance(raw_extra, dict) else {},
    )


class ProcessRpc:
    """Line-delimited JSON-RPC client bound to one worker subprocess."""

    def __init__(
        self,
        plugin_id: str,
        cwd: Path,
        command: list[str],
        *,
        sandbox: SandboxSpec | None = None,
    ) -> None:
        self.plugin_id = plugin_id
        self.cwd = cwd
        self.command = command
        self.sandbox = sandbox or SandboxSpec(
            plugin_id=plugin_id, cwd=cwd, command=command, env=clean_env(plugin_id)
        )
        self.sandbox_backend = ""
        self.process: asyncio.subprocess.Process | None = None
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._next_id = 0
        self._reader_task: asyncio.Task[None] | None = None
        self._stderr_task: asyncio.Task[None] | None = None
        self._write_lock = asyncio.Lock()
        self._failed_reason: str | None = None
        self._config: dict[str, Any] = {}

    async def _teardown_launch(self) -> None:
        process = self.process
        self._failed_reason = None
        self._fail_pending(RuntimeError("插件启动失败"))
        if process is not None and process.returncode is None:
            with contextlib.suppress(Exception):
                if process.stdin is not None:
                    process.stdin.close()
            with contextlib.suppress(ProcessLookupError):
                process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=2.0)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    process.kill()
                with contextlib.suppress(Exception):
                    await process.wait()
        for task in (self._reader_task, self._stderr_task):
            if task is not None and not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        self._reader_task = None
        self._stderr_task = None
        self.process = None
        self._pending.clear()

    async def _launch_and_ping(self) -> None:
        argv, env, preexec, backend = self.sandbox.launch()
        self.sandbox_backend = backend
        self._failed_reason = None
        kwargs: dict[str, Any] = {
            "cwd": str(self.cwd),
            "env": env,
            "stdin": asyncio.subprocess.PIPE,
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.PIPE,
            "limit": MAX_RESPONSE_BYTES,
        }
        if preexec is not None:
            kwargs["preexec_fn"] = preexec
        self.process = await asyncio.create_subprocess_exec(*argv, **kwargs)
        if backend != "none":
            logger.info("plugin process sandbox active", plugin=self.plugin_id, backend=backend)
        self._reader_task = asyncio.create_task(self._read_loop())
        self._stderr_task = asyncio.create_task(self._stderr_loop())
        # Hand the (already merged) plugin configuration to the worker during the startup handshake;
        # this is the only channel through which config-reliant out-of-process plugins can see it.
        await self.call("ping", {"config": self._config}, timeout=8.0)

    async def start(self, *, config: dict[str, Any] | None = None) -> None:
        self._config = dict(config or {})
        try:
            await self._launch_and_ping()
        except BaseException as exc:
            await self._teardown_launch()
            if (
                not isinstance(exc, Exception)
                or self.sandbox.mode != "auto"
                or self.sandbox_backend != "bwrap"
            ):
                raise
            # Only a host/bubblewrap availability failure may downgrade to rlimits. A worker that
            # started inside bwrap and then failed/crashed/rejected ping must never escape to the
            # weaker backend by intentionally aborting its first launch.
            if await self.sandbox.bwrap_usable():
                logger.warning(
                    "plugin failed to start inside bubblewrap; refusing to downgrade sandbox",
                    plugin=self.plugin_id,
                )
                raise
            logger.warning(
                "bubblewrap sandbox unavailable/failed; falling back to rlimits",
                plugin=self.plugin_id,
            )
            self.sandbox.mode = "limits"
            try:
                await self._launch_and_ping()
            except BaseException:
                await self._teardown_launch()
                raise

    async def _stderr_loop(self) -> None:
        process = self.process
        if process is None or process.stderr is None:
            return
        while True:
            try:
                line = await process.stderr.readline()
            except (ValueError, asyncio.LimitOverrunError):
                # An extremely long stderr line must not kill log forwarding for the worker.
                logger.warning("plugin stderr line exceeded read limit", plugin=self.plugin_id)
                with contextlib.suppress(Exception):
                    await process.stderr.read(65536)
                continue
            if not line:
                return
            logger.debug(
                "plugin stderr", plugin=self.plugin_id, line=line.decode("utf-8", "replace").rstrip()[:300]
            )

    async def _read_loop(self) -> None:
        process = self.process
        if process is None or process.stdout is None:
            return
        while True:
            try:
                line = await process.stdout.readline()
            except (ValueError, asyncio.LimitOverrunError):
                reason = "插件响应超过大小限制"
                self._failed_reason = reason
                self._fail_pending(RuntimeError(reason))
                with contextlib.suppress(Exception):
                    process.kill()
                return
            if not line:
                reason = self._failed_reason or "插件进程已退出"
                self._failed_reason = reason
                self._fail_pending(RuntimeError(reason))
                return
            try:
                message = json.loads(line.decode("utf-8", "replace"))
            except ValueError:
                logger.warning("invalid JSON from plugin", plugin=self.plugin_id)
                continue
            if not isinstance(message, dict):
                logger.warning(
                    "invalid RPC message shape from plugin",
                    plugin=self.plugin_id,
                    type=type(message).__name__,
                )
                continue
            request_id = message.get("id")
            if isinstance(request_id, bool) or not isinstance(request_id, (int, str)):
                logger.warning("invalid RPC request id from plugin", plugin=self.plugin_id)
                continue
            future = self._pending.pop(request_id, None)
            if future is None or future.done():
                continue
            if message.get("error") is not None:
                future.set_exception(RuntimeError(str(message["error"])))
            else:
                future.set_result(message.get("result"))

    def _fail_pending(self, exc: Exception) -> None:
        for future in list(self._pending.values()):
            if not future.done():
                future.set_exception(exc)
        self._pending.clear()

    async def _abort_worker(self, reason: str) -> None:
        """Mark the worker unusable after a timed-out call and terminate it."""

        self._failed_reason = reason
        self._fail_pending(RuntimeError(reason))
        process = self.process
        if process is not None and process.returncode is None:
            with contextlib.suppress(Exception):
                if process.stdin is not None:
                    process.stdin.close()
            with contextlib.suppress(Exception):
                process.kill()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(process.wait(), timeout=2.0)

    async def call(
        self,
        method: str,
        params: dict[str, Any],
        *,
        timeout: float = RPC_TIMEOUT,  # noqa: ASYNC109
    ) -> Any:
        process = self.process
        if self._failed_reason:
            raise RuntimeError(self._failed_reason)
        if process is None or process.stdin is None or process.returncode is not None:
            raise RuntimeError("插件进程未运行")
        self._next_id += 1
        request_id = self._next_id
        # Serialize before registering the pending future so an unserializable param cannot leak it.
        payload = json.dumps({"id": request_id, "method": method, "params": params}, ensure_ascii=False)
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        try:
            async with self._write_lock:
                process.stdin.write((payload + "\n").encode("utf-8"))
                await process.stdin.drain()
        except BaseException:
            # Covers stdin failures, timeouts and cancellation while draining the write lock;
            # no pending future may outlive a call that never reached the reader loop.
            self._pending.pop(request_id, None)
            raise
        try:
            return await asyncio.wait_for(future, timeout=timeout)
        except TimeoutError:
            self._pending.pop(request_id, None)
            reason = f"插件调用 {method} 超时"
            await self._abort_worker(reason)
            raise RuntimeError(reason) from None
        except BaseException:
            # Caller cancellation must not leave a stale pending future behind until close().
            self._pending.pop(request_id, None)
            raise

    async def close(self) -> None:
        process = self.process
        self._failed_reason = "插件已停止"
        self._fail_pending(RuntimeError("插件已停止"))
        if process is not None and process.returncode is None:
            with contextlib.suppress(Exception):
                if process.stdin is not None:
                    process.stdin.close()
            try:
                await asyncio.wait_for(process.wait(), timeout=2.0)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), timeout=2.0)
                except TimeoutError:
                    with contextlib.suppress(ProcessLookupError):
                        process.kill()
                    with contextlib.suppress(Exception):
                        await process.wait()
        for task in (self._reader_task, self._stderr_task):
            if task is not None and not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task


class _ProcessMetadataProvider:
    def __init__(self, rpc: ProcessRpc, name: str) -> None:
        self.rpc = rpc
        self.name = name

    async def search(self, query: MetadataQuery) -> list[MetadataCandidate]:
        payload = {
            "title": query.title,
            "kind": query.kind,
            "year": query.year,
            "library_kind": query.library_kind,
            "extra": query.extra,
        }
        raw = await self.rpc.call("search", payload)
        items = raw if isinstance(raw, list) else []
        candidates: list[MetadataCandidate] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                candidates.append(candidate_from_dict(item))
            except (TypeError, ValueError):
                continue
        return candidates

    async def fetch(self, candidate: MetadataCandidate) -> MetadataResult | None:
        raw = await self.rpc.call("fetch", {"candidate": dataclasses.asdict(candidate)})
        if not isinstance(raw, dict):
            return None
        try:
            return result_from_dict(raw)
        except (TypeError, ValueError):
            return None


class _ProcessNotificationChannel:
    def __init__(self, rpc: ProcessRpc, name: str) -> None:
        self.rpc = rpc
        self.name = name

    async def send(self, event_type: str, payload: dict[str, Any]) -> bool:
        try:
            result = await self.rpc.call("send", {"event_type": event_type, "payload": payload})
            return bool(result) if result is not None else True
        except Exception:
            return False


class _ProcessDanmakuProvider:
    def __init__(self, rpc: ProcessRpc, name: str) -> None:
        self.rpc = rpc
        self.name = name

    async def fetch_comments(self, context: dict[str, Any]) -> list[dict[str, Any]]:
        raw = await self.rpc.call("fetch_comments", {"context": context})
        return [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []


class _ProcessSubtitleProvider:
    def __init__(self, rpc: ProcessRpc, name: str) -> None:
        self.rpc = rpc
        self.name = name

    async def search(self, context: dict[str, Any]) -> list[dict[str, Any]]:
        raw = await self.rpc.call("search_subtitles", {"context": context})
        return [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []

    async def download(self, result_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        raw = await self.rpc.call("download_subtitle", {"result_id": result_id, "payload": payload})
        if not isinstance(raw, dict):
            raise RuntimeError("无效的字幕下载响应")
        content = raw.get("content")
        if isinstance(content, str):
            raw["content"] = content.encode("utf-8")
        return raw


class ProcessPlugin(Plugin):
    """Drop-in plugin executed out of process over the JSON-RPC worker protocol."""

    def __init__(self, manifest_path: Path, manifest: dict[str, Any] | None = None) -> None:
        self.manifest_path = Path(manifest_path)
        self._manifest = manifest
        self._rpc: ProcessRpc | None = None
        self._ctx: PluginContext | None = None
        self._events: list[str] = []

    @property
    def manifest(self) -> dict[str, Any] | None:  # type: ignore[override]
        return self._manifest

    @manifest.setter
    def manifest(self, value: dict[str, Any] | None) -> None:
        self._manifest = value

    def _command(self) -> list[str]:
        block = (self.manifest or {}).get("process") or {}
        command = block.get("command") or ["python", "worker.py"]
        if not isinstance(command, list) or not command or not all(isinstance(part, str) for part in command):
            raise ValueError("process.command 必须是字符串数组")
        return command

    async def setup(self, ctx: PluginContext) -> None:
        manifest = ctx.manifest
        command = self._command()
        cwd = self.manifest_path.parent
        sandbox = SandboxSpec.from_manifest(
            plugin_id=ctx.plugin_id, manifest=manifest, cwd=cwd, command=command
        )
        rpc = ProcessRpc(ctx.plugin_id, cwd, command, sandbox=sandbox)
        try:
            await rpc.start(config=ctx.config)
        except BaseException:
            await rpc.close()
            raise
        self._rpc = rpc
        self._ctx = ctx
        try:
            for capability in manifest.get("capabilities", []):
                point = str(capability.get("point") or "")
                name = str(capability.get("name") or point.rsplit(".", 1)[-1] or "worker")
                priority = int(capability.get("priority", 50))
                meta = dict(capability.get("meta") or {})
                if point == "metadata.provider":
                    ctx.register(
                        point,
                        name,
                        _ProcessMetadataProvider(rpc, name),
                        priority=priority,
                        **meta,
                    )
                elif point == "notification.channel":
                    ctx.register(
                        point,
                        name,
                        _ProcessNotificationChannel(rpc, name),
                        priority=priority,
                        **meta,
                    )
                elif point == "danmaku.provider":
                    ctx.register(
                        point,
                        name,
                        _ProcessDanmakuProvider(rpc, name),
                        priority=priority,
                        **meta,
                    )
                elif point == "subtitle.provider":
                    ctx.register(
                        point,
                        name,
                        _ProcessSubtitleProvider(rpc, name),
                        priority=priority,
                        **meta,
                    )
            events = (manifest.get("process") or {}).get("events") or []
            self._events = [str(event) for event in events if isinstance(event, str)]

            async def forward(event_type: str, payload: dict[str, Any]) -> None:
                if self._rpc is not None:
                    with contextlib.suppress(Exception):
                        await self._rpc.call("on_event", {"event_type": event_type, "payload": payload})

            for event_name in self._events:
                ctx.subscribe(event_name, lambda payload, name=event_name: forward(name, payload))
        except Exception:
            await rpc.close()
            self._rpc = None
            raise

    async def on_disable(self) -> None:
        rpc = self._rpc
        self._rpc = None
        if rpc is not None:
            await rpc.close()

    @property
    def sandbox_backend(self) -> str:
        return self._rpc.sandbox_backend if self._rpc is not None else ""


__all__ = [
    "ProcessPlugin",
    "ProcessRpc",
    "candidate_from_dict",
    "result_from_dict",
    "sandbox_status",
]
