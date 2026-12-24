"""Hardware-accelerated H.264 encoder detection with a safe software fallback.

Supported acceleration backends: NVIDIA NVENC, Intel Quick Sync (QSV), AMD AMF,
Linux VA-API (``h264_vaapi``) and Apple VideoToolbox. Every candidate is verified with a
tiny real encode before it is selected; if the driver or device is unavailable we fall back
to the next candidate and ultimately libx264.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from dataclasses import dataclass, field

from .config import Settings

# acceleration key, ffmpeg encoder name, human readable label
H264_CANDIDATES: tuple[tuple[str, str, str], ...] = (
    ("nvenc", "h264_nvenc", "NVIDIA NVENC"),
    ("qsv", "h264_qsv", "Intel Quick Sync (QSV)"),
    ("amf", "h264_amf", "AMD AMF"),
    ("vaapi", "h264_vaapi", "VA-API (Linux)"),
    ("videotoolbox", "h264_videotoolbox", "Apple VideoToolbox"),
)


@dataclass
class HardwareInfo:
    encoder: str = "libx264"
    name: str = "软件转码 · libx264"
    acceleration: str = "none"
    available_encoders: list[str] = field(default_factory=list)
    checked_at: float = field(default_factory=time.time)

    @property
    def hardware(self) -> bool:
        return self.acceleration != "none"

    def to_dict(self) -> dict:
        return {
            "encoder": self.encoder,
            "name": self.name,
            "acceleration": self.acceleration,
            "hardware": self.hardware,
            "availableEncoders": self.available_encoders,
        }


def parse_h264_encoders(output: str) -> list[str]:
    """Return candidate encoders present in ``ffmpeg -encoders`` output."""

    found: list[str] = []
    for _key, encoder, _label in H264_CANDIDATES:
        # ffmpeg lists " V....D h264_nvenc  NVIDIA NVENC H.264 encoder"; match as a whole token.
        if encoder in output.split():
            found.append(encoder)
    return found


def pick_candidate(available: list[str], preferred: str) -> tuple[str, str, str] | None:
    preferred = (preferred or "auto").strip().lower()
    for key, encoder, label in H264_CANDIDATES:
        if encoder not in available:
            continue
        if preferred in {"auto", key, encoder}:
            return key, encoder, label
    return None


def candidate_order(available: list[str], preferred: str) -> list[tuple[str, str, str]]:
    """Return every usable candidate in preference order (for selftest fallbacks)."""

    preferred = (preferred or "auto").strip().lower()
    ordered: list[tuple[str, str, str]] = []
    for key, encoder, label in H264_CANDIDATES:
        if encoder not in available:
            continue
        if preferred == "auto" or preferred in {key, encoder}:
            ordered.append((key, encoder, label))
    return ordered


async def _run_quiet(args: list[str], limit: float = 20.0) -> tuple[int, str]:
    try:
        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
        )
    except (FileNotFoundError, OSError):
        return 127, ""
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=limit)
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        await proc.wait()
        return 124, ""
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        with contextlib.suppress(Exception):
            await proc.wait()
        raise
    return proc.returncode or 0, (out or b"").decode("utf-8", errors="replace")


def selftest_args(settings: Settings, encoder: str) -> list[str]:
    """Build the tiny encode command used to verify an encoder actually works."""

    args = [settings.ffmpeg, "-hide_banner", "-loglevel", "error"]
    if encoder == "h264_vaapi":
        args += ["-vaapi_device", settings.hwaccel_device]
    args += [
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=256x144:d=0.2:r=25",
        "-frames:v",
        "3",
    ]
    if encoder == "h264_vaapi":
        args += ["-vf", "format=nv12,hwupload", "-c:v", encoder, "-f", "null", "-"]
    else:
        args += ["-c:v", encoder, "-pix_fmt", "yuv420p", "-f", "null", "-"]
    return args


async def selftest_encoder(settings: Settings, encoder: str) -> bool:
    """Encode a few tiny frames to /dev/null to verify the encoder actually works."""

    code, _out = await _run_quiet(selftest_args(settings, encoder), limit=25.0)
    return code == 0


async def detect_hardware(settings: Settings) -> HardwareInfo:
    """Detect the best usable H.264 encoder.

    ``settings.hwaccel``: ``auto`` (detect + self-test), ``none`` (force libx264),
    or an explicit key/encoder name (``nvenc``, ``qsv``, ``amf``, ``vaapi``, ``videotoolbox``).
    """

    preferred = (settings.hwaccel or "auto").strip().lower()
    if preferred == "none":
        return HardwareInfo()

    code, output = await _run_quiet([settings.ffmpeg, "-hide_banner", "-encoders"], limit=15.0)
    if code != 0:
        return HardwareInfo()
    available = parse_h264_encoders(output)
    for key, encoder, label in candidate_order(available, preferred):
        # Drivers may be missing even when ffmpeg was built with the encoder, so always verify.
        if await selftest_encoder(settings, encoder):
            return HardwareInfo(
                encoder=encoder,
                name=label,
                acceleration=key,
                available_encoders=available,
            )
    return HardwareInfo(available_encoders=available)
