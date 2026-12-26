"""Subtitle helpers: text decoding, SRT/ASS → WebVTT conversion (for browser playback)."""

from __future__ import annotations

import codecs
import math
import re
from pathlib import Path

SUB_EXTENSIONS = {"srt", "ass", "ssa", "vtt", "sub"}
MAX_SUBTITLE_BYTES = 5 * 1024 * 1024


def _legacy_text_score(text: str) -> int:
    """Rank a decoded legacy-CJK candidate so Big5 noise does not beat GB18030 (and vice versa)."""

    score = 0
    for ch in text:
        code = ord(ch)
        if ch == "\ufffd":
            score -= 10
        elif code < 0x80:
            score += 1 if ch.isprintable() or ch in "\r\n\t" else -5
        elif 0x4E00 <= code <= 0x9FFF:
            score += 2
        elif 0x3000 <= code <= 0x303F or 0xFF00 <= code <= 0xFFEF:
            score += 1
        elif 0xE000 <= code <= 0xF8FF:
            score -= 12
        elif 0x3040 <= code <= 0x30FF:
            score -= 2
        elif ch.isprintable():
            score -= 1
        else:
            score -= 8
    return score


def decode_subtitle_bytes(data: bytes) -> str:
    """Decode subtitle text, preferring BOM-declared UTF-16 over legacy CJK encodings."""

    if data.startswith(codecs.BOM_UTF32_LE):
        return data[4:].decode("utf-32-le", errors="replace")
    if data.startswith(codecs.BOM_UTF32_BE):
        return data[4:].decode("utf-32-be", errors="replace")
    if data.startswith(codecs.BOM_UTF8):
        return data[3:].decode("utf-8", errors="replace")
    if data.startswith(codecs.BOM_UTF16_LE):
        return data[2:].decode("utf-16-le", errors="replace")
    if data.startswith(codecs.BOM_UTF16_BE):
        return data[2:].decode("utf-16-be", errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass
    legacy: list[str] = []
    for encoding in ("gb18030", "big5"):
        try:
            legacy.append(data.decode(encoding))
        except (UnicodeDecodeError, LookupError):
            continue
    if legacy:
        if len(legacy) == 1:
            return legacy[0]
        # GB18030 accepts almost every Big5 byte sequence (often as kana/PUA noise); compare
        # both strict decodings instead of blindly trusting the first successful codec.
        gb_text, big5_text = legacy[0], legacy[1]
        return big5_text if _legacy_text_score(big5_text) > _legacy_text_score(gb_text) else gb_text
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


def _ass_time_to_vtt(value: str) -> str | None:
    # 0:00:01.50 → 00:00:01.500
    parts = value.strip().split(":")
    if len(parts) != 3:
        return None
    try:
        hours = int(float(parts[0]))
        minutes = int(float(parts[1]))
        seconds = float(parts[2])
    except (TypeError, ValueError, OverflowError):
        return None
    if not (math.isfinite(seconds) and math.isfinite(hours) and math.isfinite(minutes)):
        return None
    if hours < 0 or minutes < 0 or seconds < 0 or hours > 100_000 or minutes > 100_000:
        return None
    total_ms = round((hours * 3600 + minutes * 60 + seconds) * 1000)
    if not math.isfinite(total_ms) or total_ms > 10**12:
        return None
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
            if start is None or end is None or end <= start:
                continue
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


_SRT_TIME_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
)


def _ass_time(hours: str, minutes: str, seconds: str, millis: str) -> str:
    ms = int(millis.ljust(3, "0")[:3])
    cs = ms // 10
    return f"{int(hours)}:{int(minutes):02d}:{int(seconds):02d}.{cs:02d}"


def srt_to_ass(content: str, *, title: str = "Solune") -> str:
    """Convert SRT/WebVTT cues into a basic ASS file (used when JASSUB renders non-ASS tracks)."""

    text = content.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    cues: list[tuple[str, str, list[str]]] = []
    index = 0
    time_re = re.compile(
        r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*"
        r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
    )
    short_re = re.compile(r"(\d{1,2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2})[,.](\d{1,3})")
    while index < len(lines):
        line = lines[index].strip()
        match = time_re.search(line)
        if match:
            start = _ass_time(*match.group(1, 2, 3, 4))
            end = _ass_time(*match.group(5, 6, 7, 8))
        else:
            short = short_re.search(line)
            if not short:
                index += 1
                continue
            start = _ass_time("0", short.group(1), short.group(2), short.group(3))
            end = _ass_time("0", short.group(4), short.group(5), short.group(6))
        index += 1
        cue_lines: list[str] = []
        while index < len(lines) and lines[index].strip():
            raw = lines[index].strip()
            raw = re.sub(r"<[^>]+>", "", raw)
            raw = raw.replace("{", "(").replace("}", ")").replace("\\", "\\\\")
            cue_lines.append(raw)
            index += 1
        if cue_lines:
            cues.append((start, end, cue_lines))
        index += 1
    safe_title = " ".join(str(title or "Solune").splitlines()).strip()[:120] or "Solune"
    header = [
        "[Script Info]",
        f"Title: {safe_title}",
        "ScriptType: v4.00+",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "PlayResX: 1920",
        "PlayResY: 1080",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Default,Noto Sans CJK SC,52,&H00FFFFFF,&H000000FF,&H00141414,&H80000000,"
        "0,0,0,0,100,100,0,0,1,2.5,1,2,40,40,52,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    events = []
    for start, end, cue_lines in cues:
        dialogue_text = "\\N".join(cue_lines)
        events.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{dialogue_text}")
    return "\n".join(header + events) + "\n"


def subtitle_to_ass(content: str, fmt: str, *, title: str = "Solune") -> str:
    """Return ASS source unchanged, or convert SRT/VTT to a basic ASS document."""

    fmt = (fmt or "").lower()
    if fmt in {"ass", "ssa"}:
        return content
    return srt_to_ass(content, title=title)


def read_subtitle_file(path: str | Path, *, max_bytes: int = MAX_SUBTITLE_BYTES) -> bytes:
    file = Path(path)
    try:
        size = file.stat().st_size
    except OSError as exc:
        raise ValueError(f"无法读取字幕文件：{exc}") from exc
    if size > max_bytes:
        raise ValueError("字幕文件超过 5 MiB 大小限制")
    with file.open("rb") as handle:
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("字幕文件超过 5 MiB 大小限制")
    return data


def subtitle_to_ass_file(path: str | Path, fmt: str = "", *, title: str = "Solune") -> str:
    file = Path(path)
    content = decode_subtitle_bytes(read_subtitle_file(file))
    if not fmt:
        fmt = file.suffix.lower().lstrip(".")
    return subtitle_to_ass(content, fmt, title=title)


def subtitle_to_vtt_file(path: str | Path, fmt: str = "") -> str:
    file = Path(path)
    content = decode_subtitle_bytes(read_subtitle_file(file))
    if not fmt:
        fmt = file.suffix.lower().lstrip(".")
    return subtitle_to_vtt(content, fmt)
