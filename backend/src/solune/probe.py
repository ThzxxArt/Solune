"""Media probing: ffprobe, audio tags, image info and frame extraction."""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import Settings

_SUB_CODEC_MAP = {
    "subrip": "srt",
    "srt": "srt",
    "ass": "ass",
    "ssa": "ass",
    "webvtt": "vtt",
    "mov_text": "srt",
    "hdmv_pgs_subtitle": "pgs",
    "dvd_subtitle": "vobsub",
    "text": "srt",
}

_IMAGE_EXTS = {"jpg", "jpeg", "png", "webp", "gif", "bmp", "tiff", "tif", "heic", "heif", "avif"}


@dataclass
class StreamInfo:
    idx: int
    kind: str  # video | audio | subtitle
    codec: str = ""
    profile: str = ""
    width: int = 0
    height: int = 0
    channels: int = 0
    sample_rate: int = 0
    bitrate: int = 0
    language: str = ""
    title: str = ""
    is_default: bool = False
    is_forced: bool = False
    format: str = ""


@dataclass
class ProbeResult:
    container: str = ""
    duration_ms: int = 0
    width: int = 0
    height: int = 0
    video_codec: str = ""
    audio_codec: str = ""
    bitrate: int = 0
    streams: list[StreamInfo] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)


def normalize_container(format_name: str, ext: str = "") -> str:
    fname = (format_name or "").lower()
    ext = ext.lower().lstrip(".")
    if "mp4" in fname:
        return "mp4"
    if ext == "webm":
        return "webm"
    if "matroska" in fname:
        return "mkv"
    if "webm" in fname:
        return "webm"
    if "avi" in fname:
        return "avi"
    if "mpegts" in fname or "mpeg-ts" in fname:
        return "ts"
    if "flv" in fname:
        return "flv"
    if fname.startswith("mov"):
        return "mov"
    if "mp3" in fname:
        return "mp3"
    if "flac" in fname:
        return "flac"
    if "ogg" in fname:
        return "ogg"
    if "wav" in fname:
        return "wav"
    if "aac" in fname:
        return "aac"
    if "m4a" in fname or ext == "m4a":
        return "m4a"
    if any(k in fname for k in ("image2", "png_pipe", "jpeg_pipe", "webp_pipe", "mjpeg")):
        return "image"
    return ext or fname.split(",")[0]


def _to_int(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _lang(stream: dict[str, Any]) -> str:
    return str((stream.get("tags") or {}).get("language") or "").strip()


def _title(stream: dict[str, Any]) -> str:
    return str((stream.get("tags") or {}).get("title") or "").strip()[:255]


async def run_ffprobe(settings: Settings, path: str | Path) -> ProbeResult | None:
    """Probe a media file with ffprobe. Returns ``None`` when unavailable/unreadable."""

    try:
        proc = await asyncio.create_subprocess_exec(
            settings.ffprobe,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except (FileNotFoundError, OSError):
        return None
    try:
        stdout, _stderr = await asyncio.wait_for(proc.communicate(), timeout=30)
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        await proc.wait()
        return None
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        with contextlib.suppress(Exception):
            await proc.wait()
        raise
    if proc.returncode != 0 or not stdout:
        return None
    try:
        data = json.loads(stdout.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        return None

    fmt = data.get("format") or {}
    try:
        duration_ms = max(0, int(float(fmt.get("duration") or 0) * 1000))
    except (TypeError, ValueError, OverflowError):
        duration_ms = 0
    result = ProbeResult(
        container=normalize_container(fmt.get("format_name", ""), Path(path).suffix),
        duration_ms=duration_ms,
        bitrate=_to_int(fmt.get("bit_rate")),
        raw=data,
    )
    for stream in data.get("streams") or []:
        disposition = stream.get("disposition") or {}
        if disposition.get("attached_pic"):
            continue
        ctype = stream.get("codec_type")
        index = _to_int(stream.get("index"))
        if ctype == "video":
            info = StreamInfo(
                idx=index,
                kind="video",
                codec=str(stream.get("codec_name") or ""),
                profile=str(stream.get("profile") or ""),
                width=_to_int(stream.get("width")),
                height=_to_int(stream.get("height")),
                bitrate=_to_int(stream.get("bit_rate")),
                language=_lang(stream),
                title=_title(stream),
                is_default=bool(disposition.get("default")),
            )
            if not result.video_codec:
                result.video_codec = info.codec
                result.width = info.width
                result.height = info.height
            result.streams.append(info)
        elif ctype == "audio":
            result.streams.append(
                StreamInfo(
                    idx=index,
                    kind="audio",
                    codec=str(stream.get("codec_name") or ""),
                    profile=str(stream.get("profile") or ""),
                    channels=_to_int(stream.get("channels")),
                    sample_rate=_to_int(stream.get("sample_rate")),
                    bitrate=_to_int(stream.get("bit_rate")),
                    language=_lang(stream),
                    title=_title(stream),
                    is_default=bool(disposition.get("default")),
                )
            )
        elif ctype == "subtitle":
            raw_codec = str(stream.get("codec_name") or "").lower()
            result.streams.append(
                StreamInfo(
                    idx=index,
                    kind="subtitle",
                    codec=raw_codec,
                    language=_lang(stream),
                    title=_title(stream),
                    is_default=bool(disposition.get("default")),
                    is_forced=bool(disposition.get("forced")),
                    format=_SUB_CODEC_MAP.get(raw_codec, raw_codec or "srt"),
                )
            )
    if not result.audio_codec:
        for info in result.streams:
            if info.kind == "audio":
                result.audio_codec = info.codec
                break
    return result


def read_audio_tags(path: str | Path) -> dict[str, Any]:
    """Read ID3/Vorbis/MP4 audio tags with mutagen (best effort)."""

    try:
        from mutagen import File as MutagenFile
    except Exception:  # pragma: no cover - mutagen is a hard dependency
        return {}
    try:
        audio = MutagenFile(str(path), easy=False)
    except Exception:
        return {}
    if audio is None:
        return {}
    tags = audio.tags or {}

    def first(*keys: str) -> str | None:
        for key in keys:
            try:
                value = tags.get(key)
            except Exception:
                value = None
            if value:
                if isinstance(value, (list, tuple)):
                    value = value[0]
                text = str(value).strip()
                if text:
                    return text
        return None

    def _first_number(keys: tuple[str, ...]) -> int | None:
        value = first(*keys)
        if not value:
            return None
        match = re.match(r"\d+", value)
        if not match:
            return None
        number = int(match.group())
        return number if number > 0 else None

    track_no = _first_number(("tracknumber", "TRCK", "trkn"))
    disc_no = _first_number(("discnumber", "TPOS", "disk"))
    date = first("date", "TYER", "TDRC", "year")
    year: int | None = None
    if date:
        match = re.match(r"(\d{4})", date)
        if match:
            year = int(match.group(1))
    try:
        duration_ms = int(float(getattr(getattr(audio, "info", None), "length", 0) or 0) * 1000)
    except (TypeError, ValueError):
        duration_ms = 0

    # Album artist (TPE2 / aART / albumartist) groups compilation albums; disc numbers keep
    # multi-disc albums in playback order.
    return {
        "title": first("title", "TIT2"),
        "artist": first("artist", "TPE1", "albumartist"),
        "album_artist": first("albumartist", "album_artist", "TPE2", "aART"),
        "album": first("album", "TALB"),
        "track": track_no,
        "disc": disc_no,
        "year": year,
        "duration_ms": duration_ms,
    }


def read_image_info(path: str | Path) -> dict[str, Any]:
    """Return ``{width, height}`` for an image, using Pillow (with HEIC support)."""

    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except Exception:
        pass
    from PIL import Image

    try:
        with Image.open(str(path)) as img:
            return {"width": int(img.width), "height": int(img.height)}
    except Exception:
        return {}


def is_image_path(path: str | Path) -> bool:
    return Path(path).suffix.lower().lstrip(".") in _IMAGE_EXTS


async def extract_video_frame(
    settings: Settings, source: str | Path, target: str | Path, at_seconds: float | None = None
) -> bool:
    """Grab one frame as a JPEG (max width 1280). Returns True on success."""

    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    at = 0.0 if at_seconds is None else max(0.0, float(at_seconds))
    cmd = [
        settings.ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{at:.2f}",
        "-i",
        str(source),
        "-frames:v",
        "1",
        "-vf",
        "scale='min(1280,iw)':-2",
        "-q:v",
        "3",
        "-y",
        str(target),
    ]
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
        )
    except (FileNotFoundError, OSError):
        return False
    try:
        _out, _err = await asyncio.wait_for(proc.communicate(), timeout=40)
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        await proc.wait()
        return False
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        with contextlib.suppress(Exception):
            await proc.wait()
        raise
    return proc.returncode == 0 and target.exists() and target.stat().st_size > 0


async def ffmpeg_available(settings: Settings) -> bool:
    for binary in (settings.ffmpeg, settings.ffprobe):
        try:
            proc = await asyncio.create_subprocess_exec(
                binary, "-version", stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL
            )
        except (FileNotFoundError, OSError):
            return False
        try:
            code = await asyncio.wait_for(proc.wait(), timeout=5)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            with contextlib.suppress(Exception):
                await proc.wait()
            return False
        except BaseException:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            with contextlib.suppress(Exception):
                await proc.wait()
            raise
        if code != 0:
            return False
    return True
