"""Subtitle helpers: text decoding, SRT/ASS → WebVTT conversion (for browser playback)."""

from __future__ import annotations

import re
from pathlib import Path

SUB_EXTENSIONS = {"srt", "ass", "ssa", "vtt", "sub"}


def decode_subtitle_bytes(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "big5", "utf-16"):
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def srt_to_vtt(content: str) -> str:
    text = content.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if text.upper().startswith("WEBVTT"):
        return text + "\n"
    hhmmss = re.compile(r"(\d{1,3}):(\d{2}):(\d{2})[,.](\d{1,3})")
    mmss = re.compile(r"(?<![\d:])(\d{1,2}):(\d{2})[,.](\d{1,3})")

    def full(match: re.Match[str]) -> str:
        return f"{int(match.group(1)):02d}:{match.group(2)}:{match.group(3)}.{match.group(4).ljust(3, '0')}"

    def short(match: re.Match[str]) -> str:
        return f"00:{int(match.group(1)):02d}:{match.group(2)}.{match.group(3).ljust(3, '0')}"

    normalized: list[str] = []
    for line in text.split("\n"):
        if "-->" in line:  # only rewrite timing lines, never subtitle text
            line = mmss.sub(short, hhmmss.sub(full, line))
        normalized.append(line)
    return "WEBVTT\n\n" + "\n".join(normalized) + "\n"


def _ass_time_to_vtt(value: str) -> str:
    # 0:00:01.50 → 00:00:01.500
    parts = value.strip().split(":")
    if len(parts) != 3:
        return "00:00:00.000"
    hours = int(float(parts[0]))
    minutes = int(float(parts[1]))
    seconds = float(parts[2])
    total_ms = round((hours * 3600 + minutes * 60 + seconds) * 1000)
    ms = total_ms % 1000
    secs = (total_ms // 1000) % 60
    mins = (total_ms // 60000) % 60
    hrs = total_ms // 3600000
    return f"{hrs:02d}:{mins:02d}:{secs:02d}.{ms:03d}"


_ASS_TAG_RE = re.compile(r"\{[^}]*\}")


def _clean_ass_text(value: str) -> str:
    text = _ASS_TAG_RE.sub("", value)
    text = text.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ")
    text = text.replace("{", "(").replace("}", ")")
    return text.strip()


def ass_to_vtt(content: str) -> str:
    lines = content.replace("\ufeff", "").splitlines()
    in_events = False
    fields: list[str] = []
    cues: list[tuple[str, str, str]] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_events = stripped.lower() == "[events]"
            continue
        if not in_events:
            continue
        if stripped.lower().startswith("format:"):
            fields = [f.strip().lower() for f in stripped.split(":", 1)[1].split(",")]
            continue
        if stripped.lower().startswith("dialogue:"):
            payload = stripped.split(":", 1)[1].lstrip()
            if not fields:
                fields = [
                    "layer",
                    "start",
                    "end",
                    "style",
                    "name",
                    "marginl",
                    "marginr",
                    "marginv",
                    "effect",
                    "text",
                ]
            parts = payload.split(",", len(fields) - 1)
            if len(parts) < len(fields):
                continue
            row = dict(zip(fields, parts, strict=False))
            start = _ass_time_to_vtt(row.get("start", ""))
            end = _ass_time_to_vtt(row.get("end", ""))
            text = _clean_ass_text(row.get("text", ""))
            if text:
                cues.append((start, end, text))
    cues.sort(key=lambda c: c[0])
    out = ["WEBVTT", ""]
    for start, end, text in cues:
        out.append(f"{start} --> {end}")
        out.append(text)
        out.append("")
    return "\n".join(out)


def subtitle_to_vtt(content: str, fmt: str) -> str:
    fmt = (fmt or "").lower()
    if fmt in {"ass", "ssa"}:
        return ass_to_vtt(content)
    return srt_to_vtt(content)


def subtitle_to_vtt_file(path: str | Path, fmt: str = "") -> str:
    file = Path(path)
    content = decode_subtitle_bytes(file.read_bytes())
    if not fmt:
        fmt = file.suffix.lower().lstrip(".")
    return subtitle_to_vtt(content, fmt)
