"""Playback decision engine, HLS transcode sessions and HTTP Range streaming."""

from __future__ import annotations

import asyncio
import contextlib
import mimetypes
import os
import re
import secrets
import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import structlog
from fastapi import Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy import select
from uuid_utils import uuid7

from .models import MediaFile, PlaybackSession, utcnow

if TYPE_CHECKING:
    from .context import AppContext

logger = structlog.get_logger("solune.playback")

BUILTIN_PROFILES: list[dict[str, Any]] = [
    {
        "id": "auto",
        "label": "自动",
        "description": "根据源分辨率与带宽自动选择档位",
        "max_height": 1080,
        "maxrate_kbps": 5000,
        "preset": "veryfast",
        "crf": 23,
        "audio_bitrate": "160k",
    },
    {
        "id": "1080p",
        "label": "1080p 高清",
        "description": "H.264 + AAC，最高 5 Mbps",
        "max_height": 1080,
        "maxrate_kbps": 5000,
        "preset": "veryfast",
        "crf": 23,
        "audio_bitrate": "160k",
    },
    {
        "id": "720p",
        "label": "720p 流畅",
        "description": "H.264 + AAC，最高 2.8 Mbps",
        "max_height": 720,
        "maxrate_kbps": 2800,
        "preset": "veryfast",
        "crf": 24,
        "audio_bitrate": "128k",
    },
    {
        "id": "480p",
        "label": "480p 省流",
        "description": "H.264 + AAC，最高 1.4 Mbps",
        "max_height": 480,
        "maxrate_kbps": 1400,
        "preset": "veryfast",
        "crf": 26,
        "audio_bitrate": "96k",
    },
]

_CODEC_ALIASES = {
    "avc": "h264",
    "avc1": "h264",
    "h.264": "h264",
    "x264": "h264",
    "h265": "hevc",
    "h.265": "hevc",
    "hvc1": "hevc",
    "hev1": "hevc",
    "x265": "hevc",
    "vp09": "vp9",
    "vp8": "vp8",
    "av01": "av1",
    "mp4a": "aac",
    "mp3": "mp3",
    "opus": "opus",
    "vorbis": "vorbis",
    "flac": "flac",
    "ac3": "ac3",
    "eac3": "eac3",
    "dts": "dts",
    "truehd": "truehd",
    "pcm_s16le": "pcm",
    "pcm_s24le": "pcm",
    "pcm": "pcm",
    "wav": "pcm",
}

_CONTAINER_ALIASES = {
    "matroska": "mkv",
    "mkv": "mkv",
    "mov": "mp4",
    "m4v": "mp4",
    "mp4": "mp4",
    "webm": "webm",
    "mpegts": "ts",
    "ts": "ts",
    "avi": "avi",
    "flv": "flv",
    "mp3": "mp3",
    "flac": "flac",
    "ogg": "ogg",
    "oga": "ogg",
    "opus": "ogg",
    "wav": "wav",
    "m4a": "m4a",
    "aac": "aac",
}
AUDIO_ONLY_CONTAINERS = {"mp3", "flac", "ogg", "wav", "m4a", "aac"}


def normalize_codec(value: str) -> str:
    low = (value or "").strip().lower()
    if low.startswith("pcm_"):
        return "pcm"
    return _CODEC_ALIASES.get(low, low)


def normalize_container_name(value: str) -> str:
    low = (value or "").strip().lower().lstrip(".")
    return _CONTAINER_ALIASES.get(low, low)


def _profile_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(low, min(high, number))


def collect_profiles(registry: Any) -> dict[str, dict[str, Any]]:
    """Built-in transcode profiles merged with validated ``transcode.profile`` plugins."""

    profiles: dict[str, dict[str, Any]] = {p["id"]: dict(p) for p in BUILTIN_PROFILES}
    for record in registry.list("transcode.profile"):
        meta = record.meta if isinstance(record.meta, dict) else {}
        preset = str(meta.get("preset") or "veryfast").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", preset):
            preset = "veryfast"
        raw_bitrate = str(meta.get("audio_bitrate") or "160k").strip()
        audio_bitrate = raw_bitrate if re.fullmatch(r"[1-9][0-9]{1,3}k", raw_bitrate) else "160k"
        profile = {
            "id": record.name,
            "label": str(meta.get("label") or record.name)[:120],
            "description": str(meta.get("description") or "")[:300],
            "max_height": _dimension(meta.get("max_height"), 1080),
            "maxrate_kbps": _profile_int(meta.get("maxrate_kbps"), 5000, 100, 100_000),
            "preset": preset,
            "crf": _profile_int(meta.get("crf"), 23, 0, 51),
            "audio_bitrate": audio_bitrate,
        }
        profiles[record.name] = profile
    return profiles


def _dimension(value: Any, default: int) -> int:
    try:
        number = int(value) if value not in (None, "", 0) else int(default)
    except (TypeError, ValueError, OverflowError):
        number = int(default)
    return max(1, min(100000, number))


def _pick_profile(
    file: MediaFile, caps: dict[str, Any], prefs: dict[str, Any], profiles: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    max_height = _dimension(caps.get("maxHeight"), 2160)
    max_width = _dimension(caps.get("maxWidth"), 3840)
    requested = str(prefs.get("quality") or "auto")
    if requested != "auto" and requested in profiles:
        chosen = dict(profiles[requested])
        # An explicit quality wish may never exceed the client's advertised resolution box.
        chosen["max_height"] = min(_dimension(chosen.get("max_height"), 1080), max_height)
        return chosen
    source_height = int(file.height or 0)
    source_width = int(file.width or 0)
    desired = min(1080, source_height or 1080, max_height)
    if source_width > 0 and source_height > 0 and max_width < source_width:
        # Fit the client's width box too so profile selection matches the real output size.
        desired = min(desired, max(1, int(source_height * max_width / source_width)))
    bandwidth = caps.get("bandwidthKbps")
    if isinstance(bandwidth, (int, float)):
        if bandwidth < 1500:
            desired = min(desired, 480)
        elif bandwidth < 3000:
            desired = min(desired, 720)
    for profile_id, height in (("1080p", 1080), ("720p", 720), ("480p", 480)):
        if desired >= height or height == 480:
            return profiles[profile_id]
    return profiles["1080p"]


def _file_has_video(file: MediaFile) -> bool:
    """Best-effort video stream detection that also handles probe failures gracefully."""

    probe = getattr(file, "probe", None)
    if isinstance(probe, dict) and isinstance(probe.get("streams"), list):
        streams = probe["streams"]
        if streams:
            return any(
                isinstance(stream, dict)
                and stream.get("codec_type") == "video"
                and not (stream.get("disposition") or {}).get("attached_pic")
                for stream in streams
            )
    if file.video_codec:
        return True
    if file.audio_codec:
        return False
    # Probe unavailable: infer from container name/extension; default to video for safety.
    # ``MediaFile.container`` falls back to the file extension when ffprobe failed.
    ext = str(file.container or "").lower().lstrip(".")
    if ext in AUDIO_ONLY_CONTAINERS:
        return False
    return bool(ext) or bool(getattr(file, "duration_ms", 0))


def decide_playback(
    file: MediaFile,
    caps: dict[str, Any],
    prefs: dict[str, Any],
    profiles: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Return an explainable playback decision: ``direct`` / ``remux`` / ``transcode``."""

    caps_containers = {normalize_container_name(c) for c in caps.get("containers") or []}
    caps_video = {normalize_codec(c) for c in caps.get("videoCodecs") or []}
    caps_audio = {normalize_codec(c) for c in caps.get("audioCodecs") or []}
    container = normalize_container_name(file.container)
    vcodec = normalize_codec(file.video_codec)
    acodec = normalize_codec(file.audio_codec)
    max_height = _dimension(caps.get("maxHeight"), 2160)
    max_width = _dimension(caps.get("maxWidth"), 3840)
    supports_hls = bool(caps.get("hls", True))

    reasons: list[dict[str, str]] = []
    has_video = _file_has_video(file)
    video_copy = False
    audio_copy = False
    profile: dict[str, Any] | None = None
    requested_quality = str(prefs.get("quality") or "auto")
    requested_profile = profiles.get(requested_quality) if requested_quality != "auto" else None
    source_height = int(file.height or 0)
    quality_requires_scale = False
    if requested_profile is not None:
        requested_height = min(_dimension(requested_profile.get("max_height"), 1080), max_height)
        quality_requires_scale = source_height <= 0 or source_height > requested_height

    if not has_video:
        audio_ok = bool(acodec) and acodec in caps_audio
        if audio_ok:
            mode = "direct"
            reasons.append({"code": "direct_play", "detail": "音频编码受支持，可直接播放"})
        else:
            mode = "transcode"
            profile = _pick_profile(file, caps, prefs, profiles)
            reasons.append(
                {
                    "code": "audio_codec_unsupported",
                    "detail": f"音频编码 {file.audio_codec} 不兼容，转码为 AAC",
                }
            )
    else:
        video_ok = vcodec in caps_video
        audio_ok = (not acodec) or acodec in caps_audio
        container_ok = container in caps_containers
        resolution_ok = int(file.height or 0) <= max_height and int(file.width or 0) <= max_width
        if not video_ok:
            mode = "transcode"
            reasons.append(
                {
                    "code": "video_codec_unsupported",
                    "detail": f"源视频编码 {file.video_codec} 不在客户端支持列表内",
                }
            )
        elif not resolution_ok:
            # Resolution limits require real video scaling, so they take precedence over
            # remux choices (video copy cannot satisfy a smaller client viewport).
            mode = "transcode"
            reasons.append(
                {
                    "code": "resolution_limit",
                    "detail": (
                        f"源分辨率 {file.width}×{file.height} 超过客户端上限 {max_width}×{max_height}"
                    ),
                }
            )
        elif quality_requires_scale and requested_profile is not None:
            mode = "transcode"
            reasons.append(
                {
                    "code": "quality_profile",
                    "detail": f"已选择转码档位 {requested_profile['label']}，需要缩放视频流",
                }
            )
        elif not container_ok:
            mode = "remux"
            reasons.append(
                {"code": "container_unsupported", "detail": f"容器 {container} 不兼容，重封装为 fMP4 HLS"}
            )
        elif not audio_ok:
            mode = "remux"
            reasons.append(
                {
                    "code": "audio_codec_unsupported",
                    "detail": f"音频编码 {file.audio_codec} 不兼容，转码为 AAC",
                }
            )
        else:
            mode = "direct"
            reasons.append({"code": "direct_play", "detail": "容器与音视频编码均可直接播放，无需转码"})

        if mode == "direct":
            pass
        elif mode == "remux":
            video_copy = True
            audio_copy = audio_ok
        else:
            profile = _pick_profile(file, caps, prefs, profiles)
            video_copy = False
            audio_copy = False
            if profile["id"] != "auto" and not any(r.get("code") == "quality_profile" for r in reasons):
                reasons.append(
                    {
                        "code": "quality_profile",
                        "detail": f"转码档位 {profile['label']}（{profile['maxrate_kbps']} kbps）",
                    }
                )

    if mode != "direct" and not supports_hls:
        reasons.append({"code": "hls_unavailable", "detail": "客户端未声明 HLS 能力，仍返回 HLS 方案"})

    return {
        "mode": mode,
        "reasons": reasons,
        "container": container,
        "videoCodec": vcodec,
        "audioCodec": acodec,
        "hasVideo": has_video,
        "videoCopy": video_copy,
        "audioCopy": audio_copy,
        "profile": (
            {
                "id": profile["id"],
                "label": profile["label"],
                "maxHeight": profile["max_height"],
                "maxrateKbps": profile["maxrate_kbps"],
            }
            if profile is not None
            else None
        ),
        "_profileFull": profile,
        "_maxWidth": max_width,
    }


def build_ffmpeg_args(
    ffmpeg_bin: str,
    source: str | Path,
    hls_dir: Path,
    *,
    mode: str,
    video_copy: bool,
    audio_copy: bool,
    profile: dict[str, Any],
    source_height: int,
    has_video: bool = True,
    video_encoder: str = "libx264",
    hwaccel_device: str = "/dev/dri/renderD128",
    source_width: int = 0,
    max_width: int = 0,
) -> list[str]:
    """Build the ffmpeg argument vector for an HLS (fMP4) transcode or remux session."""

    args: list[str] = [ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
    encoder = video_encoder or "libx264"
    if has_video and not video_copy and encoder == "h264_vaapi":
        args += ["-vaapi_device", hwaccel_device]
    args += ["-i", str(source)]
    if has_video:
        args += ["-map", "0:v:0?"]
    args += ["-map", "0:a:0?", "-sn", "-dn"]
    max_height = _dimension(profile.get("max_height"), 1080)
    try:
        raw_max_width = int(max_width or 0)
    except (TypeError, ValueError, OverflowError):
        raw_max_width = 0
    box_width = _dimension(raw_max_width, 0) if raw_max_width > 0 else 0
    src_height = max(0, int(source_height or 0))
    src_width = max(0, int(source_width or 0))
    scale_filter: str | None = None
    if has_video and not video_copy:
        needs_height = src_height > max_height
        needs_width = bool(box_width and src_width > box_width)
        if needs_height or needs_width:
            if src_width > 0 and src_height > 0:
                ratio = min(
                    1.0,
                    max_height / src_height,
                    (box_width / src_width) if box_width else 1.0,
                )
                target_w = max(2, (int(src_width * ratio) // 2) * 2)
                target_h = max(2, (int(src_height * ratio) // 2) * 2)
                if box_width and target_w > box_width:
                    target_w = max(2, (box_width // 2) * 2)
                if target_h > max_height:
                    target_h = max(2, (max_height // 2) * 2)
                scale_filter = f"scale={target_w}:{target_h}"
            elif needs_width and box_width:
                scale_filter = f"scale={max(2, (box_width // 2) * 2)}:-2"
            elif needs_height:
                scale_filter = f"scale=-2:{max_height}"
    needs_scale = scale_filter is not None
    if has_video:
        if video_copy:
            args += ["-c:v", "copy"]
        else:
            preset = str(profile.get("preset") or "veryfast")
            crf = str(profile.get("crf") or 23)
            maxrate = int(profile.get("maxrate_kbps") or 5000)
            rate = ["-maxrate", f"{maxrate}k", "-bufsize", f"{maxrate * 2}k"]
            if encoder == "h264_nvenc":
                args += [
                    "-c:v",
                    "h264_nvenc",
                    "-preset",
                    "p4",
                    "-rc",
                    "vbr",
                    "-cq",
                    crf,
                    "-b:v",
                    f"{maxrate}k",
                    *rate,
                    "-pix_fmt",
                    "yuv420p",
                    "-profile:v",
                    "high",
                ]
            elif encoder == "h264_qsv":
                args += [
                    "-c:v",
                    "h264_qsv",
                    "-preset",
                    "veryfast",
                    "-global_quality",
                    crf,
                    *rate,
                    "-pix_fmt",
                    "nv12",
                    "-profile:v",
                    "high",
                ]
            elif encoder == "h264_amf":
                args += [
                    "-c:v",
                    "h264_amf",
                    "-quality",
                    "balanced",
                    "-rc",
                    "cbr",
                    "-b:v",
                    f"{maxrate}k",
                    *rate,
                    "-pix_fmt",
                    "yuv420p",
                ]
            elif encoder == "h264_vaapi":
                args += [
                    "-c:v",
                    "h264_vaapi",
                    "-b:v",
                    f"{maxrate}k",
                    *rate,
                    "-profile:v",
                    "high",
                ]
                filters = ["format=nv12", "hwupload"]
                if needs_scale and scale_filter:
                    filters.insert(0, scale_filter)
                args += ["-vf", ",".join(filters)]
            elif encoder == "h264_videotoolbox":
                args += [
                    "-c:v",
                    "h264_videotoolbox",
                    "-b:v",
                    f"{maxrate}k",
                    *rate,
                    "-pix_fmt",
                    "yuv420p",
                    "-profile:v",
                    "high",
                ]
            else:
                args += [
                    "-c:v",
                    "libx264",
                    "-preset",
                    preset,
                    "-crf",
                    crf,
                    "-pix_fmt",
                    "yuv420p",
                    "-profile:v",
                    "high",
                    *rate,
                ]
            if needs_scale and encoder != "h264_vaapi" and scale_filter:
                args += ["-vf", scale_filter]
    if audio_copy:
        args += ["-c:a", "copy"]
    else:
        args += ["-c:a", "aac", "-b:a", str(profile.get("audio_bitrate") or "160k"), "-ac", "2"]
    args += [
        "-f",
        "hls",
        "-hls_time",
        "4",
        "-hls_playlist_type",
        "event",
        "-hls_segment_type",
        "fmp4",
        "-hls_flags",
        "independent_segments",
        "-hls_fmp4_init_filename",
        "init.mp4",
        "-hls_segment_filename",
        str(hls_dir / "seg_%05d.m4s"),
        str(hls_dir / "index.m3u8"),
    ]
    return args


class TranscodeManager:
    """Owns ffmpeg HLS processes, their temporary directories and concurrency slots."""

    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self.settings = ctx.settings
        self._procs: dict[str, asyncio.subprocess.Process] = {}
        self._last_access: dict[str, float] = {}
        self._reaper: asyncio.Task[None] | None = None
        self._semaphore: asyncio.Semaphore | None = None
        self._slot_holders: set[str] = set()
        self._queued: set[str] = set()
        self._session_meta: dict[str, dict[str, Any]] = {}
        self._watchers: dict[str, asyncio.Task[None]] = {}

    async def recover(self) -> None:
        """Stop leftover sessions from a previous process and clear their scratch directories."""

        async with self.ctx.sessionmaker() as session:
            rows = (
                (await session.execute(select(PlaybackSession).where(PlaybackSession.status == "active")))
                .scalars()
                .all()
            )
            changed = False
            for row in rows:
                row.status = "stopped"
                row.stopped_at = utcnow()
                changed = True
            if changed:
                await session.commit()
        root = self.settings.transcodes_dir.resolve()
        if root.is_dir():
            for child in list(root.iterdir()):
                if child.is_dir():
                    await asyncio.to_thread(shutil.rmtree, child, True)
                else:
                    with contextlib.suppress(OSError):
                        child.unlink()

    def start(self) -> None:
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self._max_concurrent())
        if self._reaper is None or self._reaper.done():
            self._reaper = asyncio.create_task(self._reap_loop(), name="solune-transcode-reaper")

    def _max_concurrent(self) -> int:
        return max(1, int(getattr(self.settings, "transcode_max_concurrent", 2) or 1))

    def _sem(self) -> asyncio.Semaphore:
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self._max_concurrent())
        return self._semaphore

    async def _acquire_slot(self, session_id: str) -> None:
        self._queued.add(session_id)
        try:
            await self._sem().acquire()
        finally:
            self._queued.discard(session_id)
        self._slot_holders.add(session_id)

    def _release_slot(self, session_id: str) -> None:
        if session_id in self._slot_holders:
            self._slot_holders.discard(session_id)
            self._sem().release()

    async def _watch_proc(self, session_id: str, proc: asyncio.subprocess.Process) -> None:
        """Release the concurrency slot as soon as ffmpeg finishes (HLS files stay until idle reaping)."""

        try:
            await proc.wait()
        except asyncio.CancelledError:
            return
        finally:
            self._release_slot(session_id)

    async def stop(self) -> None:
        if self._reaper is not None:
            self._reaper.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._reaper
            self._reaper = None
        for watcher in list(self._watchers.values()):
            watcher.cancel()
        self._watchers.clear()
        for session_id in list(self._procs):
            await self.stop_session(session_id, mark_db=False)
        for session_id in list(self._slot_holders):
            self._release_slot(session_id)
        self._queued.clear()

    def touch(self, session_id: str) -> None:
        if session_id in self._last_access:
            self._last_access[session_id] = time.monotonic()

    @staticmethod
    def _proc_cpu_seconds(pid: int | None) -> float | None:
        if not pid:
            return None
        try:
            fields = (Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")).split()
            ticks = int(fields[13]) + int(fields[14])
            return ticks / float(os.sysconf("SC_CLK_TCK"))
        except Exception:
            return None

    def snapshot(self) -> dict[str, Any]:
        """Return live transcode queue/session stats (encoder, CPU time, output size)."""

        now = time.monotonic()
        sessions: list[dict[str, Any]] = []
        for session_id in sorted(self._slot_holders | self._queued | set(self._session_meta)):
            meta = self._session_meta.get(session_id, {})
            if session_id in self._queued:
                state = "queued"
            elif session_id in self._slot_holders:
                state = "active"
            else:
                state = "completed"
            hls_dir = self.settings.transcodes_dir / session_id
            segments = 0
            size_bytes = 0
            if hls_dir.is_dir():
                for candidate in hls_dir.glob("seg_*.m4s"):
                    with contextlib.suppress(OSError):
                        segments += 1
                        size_bytes += candidate.stat().st_size
            proc = self._procs.get(session_id)
            pid = proc.pid if proc is not None else meta.get("pid")
            cpu = self._proc_cpu_seconds(pid)
            base_cpu = meta.get("cpuBase")
            sessions.append(
                {
                    "sessionId": session_id,
                    "state": state,
                    "mode": meta.get("mode", ""),
                    "encoder": meta.get("encoder", ""),
                    "profileId": meta.get("profileId", ""),
                    "pid": pid,
                    "elapsedSeconds": round(max(0.0, now - float(meta.get("startedAt") or now)), 2),
                    "cpuSeconds": (
                        round(max(0.0, cpu - float(base_cpu)), 2)
                        if cpu is not None and base_cpu is not None
                        else None
                    ),
                    "segments": segments,
                    "bytes": size_bytes,
                }
            )
        return {
            "maxConcurrent": self._max_concurrent(),
            "active": len(self._slot_holders),
            "queued": len(self._queued),
            "sessions": sessions,
        }

    async def _launch(
        self,
        hls_dir: Path,
        source: Path,
        decision: dict[str, Any],
        profile: dict[str, Any],
        file: MediaFile,
        encoder: str,
    ) -> tuple[asyncio.subprocess.Process, Path]:
        args = build_ffmpeg_args(
            self.settings.ffmpeg,
            source,
            hls_dir,
            mode=decision["mode"],
            video_copy=bool(decision.get("videoCopy")),
            audio_copy=bool(decision.get("audioCopy")),
            profile=profile,
            source_height=int(file.height or 0),
            has_video=bool(decision.get("hasVideo", True)),
            video_encoder=encoder,
            hwaccel_device=self.settings.hwaccel_device,
            source_width=int(file.width or 0),
            max_width=int(decision.get("_maxWidth") or 0),
        )
        log_path = hls_dir / "ffmpeg.log"
        with log_path.open("ab") as log_file:
            proc = await asyncio.create_subprocess_exec(
                *args,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=log_file,
                stdin=asyncio.subprocess.DEVNULL,
            )
        return proc, log_path

    async def create_session(
        self,
        *,
        user_id: str,
        file: MediaFile,
        item_id: str | None,
        decision: dict[str, Any],
        client: dict[str, Any],
    ) -> PlaybackSession:
        mode = decision["mode"]
        session_id = str(uuid7())
        token = secrets.token_urlsafe(24)
        hls_dir = self.settings.transcodes_dir / session_id
        profile = decision.get("_profileFull") or {}
        session = PlaybackSession(
            id=session_id,
            user_id=user_id,
            item_id=item_id,
            file_id=file.id,
            mode=mode,
            profile_id=str(profile.get("id") or ""),
            token=token,
            hls_dir=str(hls_dir) if mode != "direct" else None,
            status="active",
            client=client or {},
            started_at=utcnow(),
            last_heartbeat=utcnow(),
        )
        acquired = False
        try:
            if mode != "direct":
                # Queue behind other HLS sessions when the concurrency limit is reached.
                await self._acquire_slot(session_id)
                acquired = True
                self._session_meta[session_id] = {
                    "mode": mode,
                    "encoder": "copy" if decision.get("videoCopy") else "libx264",
                    "profileId": str(profile.get("id") or ""),
                    "startedAt": time.monotonic(),
                    "cpuBase": None,
                    "pid": None,
                }
                hls_dir.mkdir(parents=True, exist_ok=True)
                async with self.ctx.sessionmaker() as lookup_session:
                    source = await self.ctx.storages.path_for(lookup_session, file)
                preferred = "libx264" if decision.get("videoCopy") else self.ctx.hardware.encoder
                encoders = [preferred] if preferred == "libx264" else [preferred, "libx264"]
                log_path = hls_dir / "ffmpeg.log"
                ready = False
                last_error = ""
                for encoder in encoders:
                    try:
                        proc, log_path = await self._launch(hls_dir, source, decision, profile, file, encoder)
                    except (FileNotFoundError, OSError) as exc:
                        await asyncio.to_thread(shutil.rmtree, hls_dir, True)
                        raise RuntimeError("无法启动 ffmpeg，请确认服务器已安装 ffmpeg") from exc
                    self._procs[session_id] = proc
                    self._last_access[session_id] = time.monotonic()
                    meta = self._session_meta[session_id]
                    meta["encoder"] = "copy" if decision.get("videoCopy") else encoder
                    meta["pid"] = proc.pid
                    cpu_now = self._proc_cpu_seconds(proc.pid)
                    meta["cpuBase"] = cpu_now if cpu_now is not None else 0.0
                    ready = await self._wait_ready(hls_dir, proc)
                    if ready:
                        if encoder != "libx264":
                            logger.info(
                                "transcoding with hardware encoder",
                                encoder=encoder,
                                session_id=session_id,
                            )
                        break
                    with contextlib.suppress(Exception):
                        proc.kill()
                        await proc.wait()
                    self._procs.pop(session_id, None)
                    self._last_access.pop(session_id, None)
                    tail = await asyncio.to_thread(self._tail_log, log_path)
                    last_error = tail or "ffmpeg 未生成播放列表"
                    await asyncio.to_thread(shutil.rmtree, hls_dir, True)
                    hls_dir.mkdir(parents=True, exist_ok=True)
                    if encoder == "libx264":
                        break
                    logger.warning(
                        "hardware transcode failed, falling back to libx264",
                        encoder=encoder,
                        session_id=session_id,
                    )
                if not ready:
                    await asyncio.to_thread(shutil.rmtree, hls_dir, True)
                    raise RuntimeError(f"转码启动失败：{last_error}")
                proc = self._procs.get(session_id)
                if proc is not None:
                    old = self._watchers.pop(session_id, None)
                    if old is not None and not old.done():
                        old.cancel()
                    self._watchers[session_id] = asyncio.create_task(
                        self._watch_proc(session_id, proc), name=f"solune-transcode-watch-{session_id}"
                    )
            async with self.ctx.sessionmaker() as session_db:
                session_db.add(session)
                await session_db.commit()
                await session_db.refresh(session)
        except BaseException:
            # Covers cancellation and DB errors too; never leak ffmpeg processes, slots or temp dirs.
            watcher = self._watchers.pop(session_id, None)
            if watcher is not None and not watcher.done():
                watcher.cancel()
            proc = self._procs.pop(session_id, None)
            if proc is not None and proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                with contextlib.suppress(Exception):
                    await proc.wait()
            self._last_access.pop(session_id, None)
            self._session_meta.pop(session_id, None)
            if acquired:
                self._release_slot(session_id)
            if hls_dir.exists():
                with contextlib.suppress(Exception):
                    await asyncio.to_thread(shutil.rmtree, hls_dir, True)
            raise
        self.ctx.events.publish(
            "playback.started",
            {
                "sessionId": session_id,
                "userId": user_id,
                "itemId": item_id,
                "fileId": file.id,
                "mode": mode,
                "title": "",
            },
        )
        return session

    async def stop_session(self, session_id: str, *, mark_db: bool = True) -> None:
        watcher = self._watchers.pop(session_id, None)
        if watcher is not None and not watcher.done():
            watcher.cancel()
        proc = self._procs.pop(session_id, None)
        if proc is not None and proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=3.0)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                await proc.wait()
        self._last_access.pop(session_id, None)
        self._session_meta.pop(session_id, None)
        self._release_slot(session_id)
        hls_dir = (self.settings.transcodes_dir / session_id).resolve()
        if self.settings.transcodes_dir.resolve() in hls_dir.parents:
            await asyncio.to_thread(shutil.rmtree, hls_dir, True)
        if mark_db:
            owner_user_id: str | None = None
            async with self.ctx.sessionmaker() as session_db:
                row = await session_db.get(PlaybackSession, session_id)
                if row is not None:
                    owner_user_id = row.user_id
                    if row.status != "stopped":
                        row.status = "stopped"
                        row.stopped_at = utcnow()
                        await session_db.commit()
            payload: dict[str, Any] = {"sessionId": session_id}
            if owner_user_id:
                payload["userId"] = owner_user_id
            self.ctx.events.publish("playback.stopped", payload)

    @staticmethod
    def _tail_log(log_path: Path, limit: int = 400) -> str:
        try:
            data = log_path.read_bytes()[-limit:]
            text = data.decode("utf-8", errors="replace").strip()
            return " / ".join(line for line in text.splitlines() if line.strip())[-300:]
        except OSError:
            return ""

    @staticmethod
    async def _wait_ready(hls_dir: Path, proc: asyncio.subprocess.Process, timeout_s: float = 25.0) -> bool:
        deadline = time.monotonic() + timeout_s
        playlist = hls_dir / "index.m3u8"
        init_file = hls_dir / "init.mp4"

        def ready() -> bool:
            if not (playlist.exists() and init_file.exists()):
                return False
            for candidate in hls_dir.glob("seg_*.m4s"):
                try:
                    if candidate.stat().st_size > 0:
                        return True
                except OSError:
                    continue
            return False

        while time.monotonic() < deadline:
            if ready():
                return True
            if proc.returncode is not None:
                # A process that exits with only an empty playlist/init segment did not produce
                # playable media; treat it as a failed start so hardware fallback can run.
                return ready()
            await asyncio.sleep(0.1)
        return False

    async def _reap_loop(self) -> None:
        idle = max(10, int(self.settings.transcode_idle_seconds))
        while True:
            await asyncio.sleep(15)
            now = time.monotonic()
            for session_id, last in list(self._last_access.items()):
                if now - last > idle:
                    logger.info("reaping idle transcode session", session_id=session_id)
                    with contextlib.suppress(Exception):
                        await self.stop_session(session_id)


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #


def media_mime(path: str | Path) -> str:
    return mimetypes.guess_type(str(path))[0] or "application/octet-stream"


async def _iter_file(path: Path, start: int, end: int, chunk_size: int = 256 * 1024):
    with path.open("rb") as fh:
        fh.seek(start)
        remaining = end - start + 1
        while remaining > 0:
            data = await asyncio.to_thread(fh.read, min(chunk_size, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data


_RANGE_RE = __import__("re").compile(r"^bytes=(\d*)-(\d*)$")


def file_stream_response(request: Request, path: Path, media_type: str | None = None) -> Response:
    """Serve a file with HTTP Range support (single range) for ``<video>`` seeking."""

    if not path.is_file():
        return Response(status_code=404)
    mime = media_type or media_mime(path)
    size = path.stat().st_size
    range_header = request.headers.get("range")
    if range_header:
        match = _RANGE_RE.match(range_header.strip())
        if match:
            start_s, end_s = match.groups()
            # Python 3.11+ caps int() conversion at 4300 digits; reject oversized numbers as
            # an unsatisfiable range instead of letting ValueError surface as a 500.
            if len(start_s) > 18 or len(end_s) > 18:
                return Response(
                    status_code=416,
                    headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"},
                )
            if start_s == "" and end_s == "":
                return Response(
                    status_code=416, headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"}
                )
            if start_s == "" and end_s:
                length = int(end_s)
                start = max(0, size - length)
                end = size - 1
            else:
                start = int(start_s or 0)
                end = int(end_s) if end_s else size - 1
            if start >= size or start > end:
                return Response(
                    status_code=416, headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes"}
                )
            end = min(end, size - 1)
            headers = {
                "Content-Range": f"bytes {start}-{end}/{size}",
                "Accept-Ranges": "bytes",
                "Content-Length": str(end - start + 1),
                "Cache-Control": "no-store",
            }
            return StreamingResponse(
                _iter_file(path, start, end), status_code=206, media_type=mime, headers=headers
            )
    return FileResponse(
        path,
        media_type=mime,
        headers={"Accept-Ranges": "bytes", "Cache-Control": "no-store"},
    )
