"""Media probing: ffprobe, audio tags, image info and frame extraction."""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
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
MAX_PROBE_BYTES = 4 * 1024 * 1024
MAX_PROBE_STREAMS = 128
MAX_DB_INT = 2_147_483_647


class _ProbeOutputTooLarge(Exception):
    pass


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
    if isinstance(value, bool):
        return 0
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    if not math.isfinite(number):
        return 0
    try:
        parsed = int(number)
    except (OverflowError, ValueError):
        return 0
    return max(-MAX_DB_INT - 1, min(MAX_DB_INT, parsed))


def _tags(stream: dict[str, Any]) -> dict[str, Any]:
    tags = stream.get("tags")
    return tags if isinstance(tags, dict) else {}


def _lang(stream: dict[str, Any]) -> str:
    return str(_tags(stream).get("language") or "").strip()[:32]


def _title(stream: dict[str, Any]) -> str:
    return str(_tags(stream).get("title") or "").strip()[:255]


async def _read_probe_output(stream: asyncio.StreamReader, limit: int) -> bytes:
    chunks: list[bytes] = []
    size = 0
    while True:
        chunk = await stream.read(65536)
        if not chunk:
            break
        size += len(chunk)
        if size > limit:
            raise _ProbeOutputTooLarge
        chunks.append(chunk)
    return b"".join(chunks)


def _probe_raw_summary(data: dict[str, Any], fmt: dict[str, Any]) -> dict[str, Any]:
    """Keep only bounded fields needed by the playback decision (`_file_has_video`)."""

    format_summary = {
        key: fmt.get(key) for key in ("format_name", "duration", "bit_rate", "size") if key in fmt
    }
    streams: list[dict[str, Any]] = []
    raw_streams = data.get("streams")
    for stream in (raw_streams if isinstance(raw_streams, list) else [])[:MAX_PROBE_STREAMS]:
        if not isinstance(stream, dict):
            continue
        item = {
            key: stream.get(key)
            for key in (
                "index",
                "codec_type",
                "codec_name",
                "profile",
                "width",
                "height",
                "channels",
                "sample_rate",
                "bit_rate",
            )
            if key in stream
        }
        disposition = stream.get("disposition")
        if isinstance(disposition, dict):
            item["disposition"] = {
                key: bool(disposition.get(key))
                for key in ("default", "forced", "attached_pic")
                if key in disposition
            }
        tags = stream.get("tags")
        if isinstance(tags, dict):
            item["tags"] = {
                str(key)[:64]: str(value)[:256]
                for key, value in list(tags.items())[:16]
                if isinstance(key, str) and isinstance(value, (str, int, float))
            }
        streams.append(item)
    return {"format": format_summary, "streams": streams}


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
            stderr=asyncio.subprocess.DEVNULL,
            stdin=asyncio.subprocess.DEVNULL,
        )
    except (FileNotFoundError, OSError):
        return None
    if proc.stdout is None:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        with contextlib.suppress(Exception):
            await proc.wait()
        return None

    async def _kill() -> None:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        with contextlib.suppress(Exception):
            await proc.wait()

    try:
        stdout = await asyncio.wait_for(_read_probe_output(proc.stdout, MAX_PROBE_BYTES), timeout=30)
    except (_ProbeOutputTooLarge, TimeoutError):
        await _kill()
        return None
    except BaseException:
        await _kill()
        raise
    try:
        await asyncio.wait_for(proc.wait(), timeout=5)
    except TimeoutError:
        await _kill()
        return None
    if proc.returncode != 0 or not stdout:
        return None
    try:
        data = json.loads(stdout.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        return None

    if not isinstance(data, dict):
        return None
    raw_format = data.get("format")
    fmt = raw_format if isinstance(raw_format, dict) else {}
    try:
        duration_ms = max(0, int(float(fmt.get("duration") or 0) * 1000))
    except (TypeError, ValueError, OverflowError):
        duration_ms = 0
    duration_ms = min(duration_ms, MAX_DB_INT)
    result = ProbeResult(
        container=normalize_container(str(fmt.get("format_name") or ""), Path(path).suffix)[:32],
        duration_ms=duration_ms,
        bitrate=_to_int(fmt.get("bit_rate")),
        raw=_probe_raw_summary(data, fmt),
    )
    raw_streams = data.get("streams")
    for stream in raw_streams if isinstance(raw_streams, list) else []:
        if len(result.streams) >= MAX_PROBE_STREAMS:
            break
        if not isinstance(stream, dict):
            continue
        disposition = stream.get("disposition")
        disposition = disposition if isinstance(disposition, dict) else {}
        if disposition.get("attached_pic"):
            continue
        ctype = stream.get("codec_type")
        index = _to_int(stream.get("index"))
        if ctype == "video":
            info = StreamInfo(
                idx=index,
                kind="video",
                codec=str(stream.get("codec_name") or "")[:64],
                profile=str(stream.get("profile") or "")[:64],
                width=_to_int(stream.get("width")),
                height=_to_int(stream.get("height")),
                bitrate=_to_int(stream.get("bit_rate")),
                language=_lang(stream),
                title=_title(stream),
                is_default=bool(disposition.get("default")),
            )
            if not result.video_codec:
                result.video_codec = info.codec[:32]
                result.width = info.width
                result.height = info.height
            result.streams.append(info)
        elif ctype == "audio":
            result.streams.append(
                StreamInfo(
                    idx=index,
                    kind="audio",
                    codec=str(stream.get("codec_name") or "")[:64],
                    profile=str(stream.get("profile") or "")[:64],
                    channels=_to_int(stream.get("channels")),
                    sample_rate=_to_int(stream.get("sample_rate")),
                    bitrate=_to_int(stream.get("bit_rate")),
                    language=_lang(stream),
                    title=_title(stream),
                    is_default=bool(disposition.get("default")),
                )
            )
        elif ctype == "subtitle":
            raw_codec = str(stream.get("codec_name") or "").lower()[:64]
            result.streams.append(
                StreamInfo(
                    idx=index,
                    kind="subtitle",
                    codec=raw_codec,
                    language=_lang(stream),
                    title=_title(stream),
                    is_default=bool(disposition.get("default")),
                    is_forced=bool(disposition.get("forced")),
                    format=_SUB_CODEC_MAP.get(raw_codec, raw_codec or "srt")[:16],
                )
            )
    if not result.audio_codec:
        for info in result.streams:
            if info.kind == "audio":
                result.audio_codec = info.codec[:32]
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
    raw_tags = getattr(audio, "tags", None)
    tags = raw_tags if raw_tags is not None else {}

    def value_for(*keys: str) -> Any:
        for key in keys:
            try:
                value = tags.get(key)
            except Exception:
                value = None
            if value is not None and value != "" and value != [] and value != ():
                return value
        return None

    def first(*keys: str) -> str | None:
        value = value_for(*keys)
        if not value:
            return None
        if isinstance(value, (list, tuple)):
            for entry in value:
                text = str(entry).strip()[:512]
                if text:
                    return text
            return None
        text = str(value).strip()[:512]
        return text or None

    def _number(value: Any) -> int | None:
        if isinstance(value, bool):
            return None
        if isinstance(value, int):
            return value if value > 0 else None
        if isinstance(value, float):
            if not math.isfinite(value):
                return None
            number = int(value)
            return number if number > 0 else None
        if isinstance(value, (list, tuple)):
            for entry in value:
                number = _number(entry)
                if number is not None:
                    return number
            return None
        if isinstance(value, bytes):
            value = value.decode("ascii", "ignore")
        match = re.match(r"\s*(\d+)", str(value))
        if not match or len(match.group(1)) > 9:
            return None
        number = int(match.group(1))
        return number if number > 0 else None

    def _first_number(*keys: str) -> int | None:
        return _number(value_for(*keys))

    track_no = _first_number("tracknumber", "TRACKNUMBER", "TRCK", "trkn")
    disc_no = _first_number("discnumber", "DISCNUMBER", "TPOS", "disk")
    date = first("date", "DATE", "TYER", "TDRC", "\xa9day", "year")
    year: int | None = None
    if date:
        match = re.match(r"(\d{4})", date)
        if match:
            year = int(match.group(1))
    try:
        duration_ms = int(float(getattr(getattr(audio, "info", None), "length", 0) or 0) * 1000)
    except (TypeError, ValueError, OverflowError):
        duration_ms = 0
    duration_ms = max(0, min(MAX_DB_INT, duration_ms))

    # Album artist (TPE2 / aART / albumartist) groups compilation albums; disc numbers keep
    # multi-disc albums in playback order. MP4 atoms (©nam/©ART/aART/©alb/trkn/disk/©day)
    # and Vorbis uppercase keys are read alongside ID3 frames.
    return {
        "title": first("title", "TITLE", "TIT2", "\xa9nam"),
        "artist": first("artist", "ARTIST", "TPE1", "\xa9ART", "albumartist"),
        "album_artist": first("albumartist", "ALBUMARTIST", "album_artist", "TPE2", "aART"),
        "album": first("album", "ALBUM", "TALB", "\xa9alb"),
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
            width, height = int(img.width), int(img.height)
            try:
                orientation = img.getexif().get(274)
            except Exception:
                orientation = None
            if orientation in {5, 6, 7, 8}:
                width, height = height, width
            return {"width": width, "height": height}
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
        with contextlib.suppress(Exception):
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
    async def probe(binary: str) -> bool:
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
        return code == 0

    results = await asyncio.gather(probe(settings.ffmpeg), probe(settings.ffprobe))
    return all(results)
