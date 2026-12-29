"""Chinese-aware naming helpers: pinyin sorting/indexing, numerals, filename rules."""

from __future__ import annotations

import datetime as dt
import re
import threading
import unicodedata
from dataclasses import dataclass, field

from pypinyin import Style, lazy_pinyin

from .plugins.registry import ExtensionRegistry

_CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
_T2S_CONVERTER = None
_T2S_UNAVAILABLE = False
_T2S_LOCK = threading.Lock()


def _to_simplified(text: str) -> str:
    """Convert Traditional Chinese titles to Simplified so scraping and sorting stay symmetric."""

    global _T2S_CONVERTER, _T2S_UNAVAILABLE
    if not text or _T2S_UNAVAILABLE:
        return text
    if _T2S_CONVERTER is None:
        with _T2S_LOCK:
            if _T2S_CONVERTER is None and not _T2S_UNAVAILABLE:
                try:
                    import opencc

                    _T2S_CONVERTER = opencc.OpenCC("t2s")
                except Exception:
                    _T2S_UNAVAILABLE = True
    if _T2S_CONVERTER is None:
        return text
    try:
        return str(_T2S_CONVERTER.convert(text))
    except Exception:
        return text


_UNIT_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
_UNIT_VALUES = {"十": 10, "百": 100, "千": 1000}
_RELEASE_TAG_RE = re.compile(
    r"(?i)[.\s_\[\(【（]+(?:1080p|2160p|720p|480p|4k|8k|uhd|bluray|blu-ray|bdrip|web-dl|webrip|web|hdtv|"
    r"remux|hdrip|dvdrip|x264|x265|h\.?264|h\.?265|hevc|avc|av1|10bit|8bit|hdr|dv|dovi|aac|ac3|eac3|"
    r"dts(?:-hd)?|truehd|flac|mp3|proper|repack|internal|(?:19|20)\d{2}|国语|粤语|中字|中文字幕|中英双字|中英字幕|"
    r"简繁|简繁日|简繁内封|简日|繁日|内封|外挂|双语|高清|超清|蓝光|国语中字)(?=[.\s_\-\[\]\(\)）】]|$)"
)


def chinese_to_int(text: str) -> int | None:
    """Convert Arabic digits or Chinese numerals like ``二十三`` / ``一百零五`` to int."""

    text = text.strip()
    if not text:
        return None
    if text.isdecimal():
        try:
            return int(text)
        except ValueError:
            return None
    total = 0
    current = 0
    seen = False
    for ch in text:
        if ch in _UNIT_DIGITS:
            current = _UNIT_DIGITS[ch]
            seen = True
        elif ch in _UNIT_VALUES:
            unit = _UNIT_VALUES[ch]
            total += (current or 1) * unit
            current = 0
            seen = True
        else:
            return None
    if not seen:
        return None
    return total + current


def strip_extension(filename: str) -> str:
    return filename.rsplit(".", 1)[0] if "." in filename else filename


def to_sort_title(title: str) -> str:
    """Pinyin-based sort key so Chinese titles sort by pronunciation."""

    try:
        parts = lazy_pinyin(title, style=Style.NORMAL)
    except Exception:
        parts = [title]
    joined = " ".join(p.lower() for p in parts if p and p.strip())
    # Pinyin expansion can exceed the database column width (512); truncate deterministically so
    # SQLite and PostgreSQL behave identically for very long CJK titles.
    return (joined.strip() or str(title or "").lower())[:512]


def pinyin_index(text: str) -> tuple[str, str]:
    """Return ``(full_pinyin, initials)`` for search, ASCII lowercase only."""

    try:
        syllables = lazy_pinyin(text, style=Style.NORMAL, errors="default")
    except Exception:
        return "", ""
    cleaned = [re.sub(r"[^a-z0-9]", "", s.lower()) for s in syllables]
    cleaned = [s for s in cleaned if s]
    return "".join(cleaned), "".join(s[0] for s in cleaned)


def normalize_title(title: str) -> str:
    text = _to_simplified(unicodedata.normalize("NFKC", str(title or ""))).lower()
    return re.sub(r"[\s\-_.·:：,，。/\\'\"!?！？()（）\[\]【】《》]+", "", text)


def escape_like(value: str, escape: str = "!") -> str:
    """Escape LIKE wildcards so user input is matched literally with ``ESCAPE '!'``."""

    text = str(value or "")
    return text.replace(escape, escape * 2).replace("%", escape + "%").replace("_", escape + "_")


def like_contains(value: str, escape: str = "!") -> str:
    return f"%{escape_like(value, escape)}%"


def parse_season_dir(name: str) -> int | None:
    text = name.strip()
    patterns = (
        r"(?i)^season[.\s_-]*(\d{1,2})$",
        r"(?i)^s(\d{1,2})$",
        r"^第\s*([0-9零〇一二三四五六七八九十百两]+)\s*季$",
        r"^第\s*([0-9零〇一二三四五六七八九十百两]+)\s*部$",
    )
    for pattern in patterns:
        match = re.match(pattern, text)
        if match:
            return chinese_to_int(match.group(1))
    return None


def is_special_dir(name: str) -> bool:
    return bool(
        re.match(r"(?i)^(specials?|extras?|sps?|ova|oad|花絮|特典|番外篇?|特别篇|特別篇)$", name.strip())
    )


def normalize_date(value: str) -> str | None:
    digits = re.sub(r"\D", "", value)
    if len(digits) != 8:
        return None
    year, month, day = int(digits[:4]), int(digits[4:6]), int(digits[6:8])
    if not 1900 <= year <= 2100:
        return None
    try:
        parsed = dt.date(year, month, day)
    except ValueError:
        return None
    return parsed.isoformat()


def clean_title(title: str) -> str:
    text = title.strip(" ._-·[]【】()（）")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def fallback_title(stem: str) -> str:
    """Best-effort title from a file stem with release tags stripped."""

    text = _RELEASE_TAG_RE.split(stem)[0]
    text = re.sub(r"[._]+", " ", text)
    text = clean_title(text)
    return text or stem.strip()


@dataclass
class ParsedName:
    title: str | None = None
    season: int | None = None
    episode: int | None = None
    episode_end: int | None = None
    year: int | None = None
    air_date: str | None = None
    group: str | None = None
    range_start: int | None = None
    range_end: int | None = None
    fields: dict[str, str] = field(default_factory=dict)


class NameParser:
    """Runs filename rules registered by ``filename.parser`` plugins."""

    def __init__(self, registry: ExtensionRegistry) -> None:
        self._rules: list[tuple[str, dict]] = []
        for record in registry.list("filename.parser"):
            meta = record.meta if isinstance(record.meta, dict) else {}
            for rule in meta.get("rules") or []:
                if isinstance(rule, dict) and rule.get("pattern"):
                    self._rules.append((record.plugin_id, rule))
        self._compiled: dict[tuple[str, str], re.Pattern[str] | None] = {}

    def reload(self, registry: ExtensionRegistry) -> None:
        self.__init__(registry)

    def _compile(self, plugin_id: str, rule: dict) -> re.Pattern[str] | None:
        key = (plugin_id, str(rule.get("id") or rule["pattern"]))
        if key not in self._compiled:
            try:
                self._compiled[key] = re.compile(str(rule["pattern"]))
            except re.error:
                self._compiled[key] = None
        return self._compiled[key]

    def parse(self, text: str, kind: str | None = None) -> ParsedName:
        """Parse a file stem / directory name; returns the first rule producing a title."""

        text = text.strip()
        for plugin_id, rule in self._rules:
            kinds = rule.get("kinds")
            if kind and kinds and kind not in kinds:
                continue
            pattern = self._compile(plugin_id, rule)
            if pattern is None:
                continue
            match = pattern.search(text)
            if not match:
                continue
            parsed = self._to_parsed({k: v for k, v in match.groupdict().items() if v is not None})
            if (
                parsed.title
                or parsed.season is not None
                or parsed.episode is not None
                or parsed.air_date is not None
                or parsed.range_start is not None
            ):
                return parsed
        return ParsedName()

    @staticmethod
    def _to_parsed(groups: dict[str, str]) -> ParsedName:
        out = ParsedName(fields=dict(groups))
        if groups.get("title"):
            out.title = clean_title(str(groups["title"]))
        if groups.get("group"):
            out.group = clean_title(str(groups["group"]))
        year = groups.get("year")
        if year and str(year).isdigit():
            out.year = int(year)
        season = groups.get("season") or groups.get("season_cn")
        if season is not None:
            out.season = chinese_to_int(str(season))
        episode = groups.get("episode") or groups.get("episode_cn")
        if episode is not None:
            out.episode = chinese_to_int(str(episode))
        if groups.get("episode_end") is not None:
            out.episode_end = chinese_to_int(str(groups["episode_end"]))
        if groups.get("air_date"):
            out.air_date = normalize_date(str(groups["air_date"]))
        for key, attr in (("range_start", "range_start"), ("range_end", "range_end")):
            if groups.get(key) and str(groups[key]).isdigit():
                setattr(out, attr, int(groups[key]))
        return out
