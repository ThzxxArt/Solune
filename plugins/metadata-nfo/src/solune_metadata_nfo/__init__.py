"""NFO metadata provider: reads Jellyfin/Kodi-compatible ``.nfo`` files and local artwork."""

from __future__ import annotations

import contextlib
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from solune_plugin_sdk import (
    MetadataCandidate,
    MetadataQuery,
    MetadataResult,
    Plugin,
    PluginContext,
)

POSTER_NAMES = (
    "poster.jpg",
    "poster.png",
    "poster.webp",
    "folder.jpg",
    "folder.png",
    "cover.jpg",
    "cover.png",
    "movie.jpg",
    "movie.png",
)
BACKDROP_NAMES = (
    "fanart.jpg",
    "fanart.png",
    "backdrop.jpg",
    "backdrop.png",
    "background.jpg",
    "background.png",
)
LOGO_NAMES = ("clearlogo.png", "logo.png")
MAX_IMAGE_BYTES = 15 * 1024 * 1024
_SEASON_DIR_RE = re.compile(
    r"(?i)^(season[.\s_-]*\d{1,2}|s\d{1,2}|specials?)$|^第\s*[0-9零〇一二三四五六七八九十两]+\s*[季部]$"
)


def _read_text(path: Path) -> str | None:
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _find_image(directory: Path, names: tuple[str, ...]) -> bytes | None:
    for name in names:
        candidate = directory / name
        try:
            if candidate.is_file() and candidate.stat().st_size <= MAX_IMAGE_BYTES:
                return candidate.read_bytes()
        except OSError:
            continue
    return None


def _text(root: ET.Element, *names: str) -> str | None:
    for name in names:
        value = root.findtext(name)
        if value and value.strip():
            return value.strip()
    return None


def parse_nfo(content: str) -> dict[str, Any]:
    """Parse a movie/tvshow NFO document into plain fields."""

    text = (content or "").strip()
    if not text:
        return {}
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return {}
    data: dict[str, Any] = {}
    data["title"] = _text(root, "title")
    data["original_title"] = _text(root, "originaltitle")
    year = _text(root, "year")
    if year and year[:4].isdigit():
        data["year"] = int(year[:4])
    data["overview"] = _text(root, "plot", "outline")
    rating = _text(root, "rating")
    if rating:
        with contextlib.suppress(ValueError):
            data["rating"] = float(rating.split("/")[0])
    data["genres"] = [el.text.strip() for el in root.findall("genre") if el.text and el.text.strip()]
    data["tags"] = [el.text.strip() for el in root.findall("tag") if el.text and el.text.strip()]
    data["countries"] = [el.text.strip() for el in root.findall("country") if el.text and el.text.strip()]
    premiered = _text(root, "premiered", "releasedate", "aired")
    if premiered:
        data["premiere_date"] = premiered[:10]
    runtime = _text(root, "runtime")
    if runtime and runtime.split(".")[0].isdigit():
        data["runtime_ms"] = int(runtime.split(".")[0]) * 60_000
    cast: list[dict[str, str]] = []
    for actor in root.findall("actor"):
        name = (actor.findtext("name") or "").strip()
        if name:
            cast.append(
                {
                    "name": name,
                    "role": "actor",
                    "character": (actor.findtext("role") or "").strip(),
                }
            )
    for director in root.findall("director"):
        if director.text and director.text.strip():
            cast.append({"name": director.text.strip(), "role": "director", "character": ""})
    data["cast"] = cast
    external_ids: dict[str, str] = {}
    for uniqueid in root.findall("uniqueid"):
        uid_type = (uniqueid.attrib.get("type") or "").strip().lower()
        value = (uniqueid.text or "").strip()
        if uid_type and value:
            external_ids[uid_type] = value
    data["external_ids"] = external_ids
    return data


def _nfo_candidates(query: MetadataQuery) -> list[tuple[Path, Path, str]]:
    """Ordered ``(nfo_path, asset_dir, root_kind)`` candidates for an item."""

    files = [Path(str(p)) for p in (query.extra.get("_files") or [])]
    dirs = [Path(str(d)) for d in (query.extra.get("_dirs") or [])]
    found: list[tuple[Path, Path, str]] = []
    if query.kind == "movie":
        for file in files:
            nfo = file.parent / f"{file.stem}.nfo"
            if nfo.is_file():
                found.append((nfo, file.parent, "movie"))
        seen: set[Path] = set()
        for directory in dirs:
            if directory in seen:
                continue
            seen.add(directory)
            for name in ("movie.nfo",):
                nfo = directory / name
                if nfo.is_file():
                    found.append((nfo, directory, "movie"))
    else:
        search_dirs: list[Path] = []
        for directory in dirs:
            candidates = [directory, directory.parent]
            if _SEASON_DIR_RE.match(directory.name):
                candidates.append(directory.parent.parent)
            for cand in candidates:
                if cand not in search_dirs:
                    search_dirs.append(cand)
        for directory in search_dirs:
            nfo = directory / "tvshow.nfo"
            if nfo.is_file():
                found.append((nfo, directory, "tvshow"))
    return found


class NfoProvider:
    name = "nfo"

    def __init__(self, ctx: PluginContext) -> None:
        self.ctx = ctx

    async def search(self, query: MetadataQuery) -> list[MetadataCandidate]:
        out: list[MetadataCandidate] = []
        for nfo_path, asset_dir, root_kind in _nfo_candidates(query)[:3]:
            parsed = parse_nfo(_read_text(nfo_path) or "")
            out.append(
                MetadataCandidate(
                    provider="nfo",
                    external_id=str(nfo_path),
                    title=parsed.get("title") or query.title,
                    original_title=parsed.get("original_title"),
                    year=parsed.get("year"),
                    overview=parsed.get("overview") or "",
                    score=1.0,
                    payload={
                        "trusted": True,
                        "nfo": str(nfo_path),
                        "dir": str(asset_dir),
                        "root_kind": root_kind,
                    },
                )
            )
            break
        return out

    async def fetch(self, candidate: MetadataCandidate) -> MetadataResult | None:
        nfo_path = Path(str(candidate.payload.get("nfo") or ""))
        asset_dir = Path(str(candidate.payload.get("dir") or nfo_path.parent))
        parsed = parse_nfo(_read_text(nfo_path) or "")
        if not parsed:
            return None
        extra: dict[str, Any] = {}
        if parsed.get("external_ids"):
            extra["external_ids"] = parsed["external_ids"]
        return MetadataResult(
            provider="nfo",
            external_id=str(nfo_path),
            title=parsed.get("title") or candidate.title,
            original_title=parsed.get("original_title"),
            year=parsed.get("year"),
            overview=parsed.get("overview") or "",
            poster_data=_find_image(asset_dir, POSTER_NAMES),
            backdrop_data=_find_image(asset_dir, BACKDROP_NAMES),
            logo_data=_find_image(asset_dir, LOGO_NAMES),
            ratings={"nfo": parsed["rating"]} if "rating" in parsed else {},
            genres=parsed.get("genres", []),
            tags=parsed.get("tags", []),
            countries=parsed.get("countries", []),
            premiere_date=parsed.get("premiere_date"),
            runtime_ms=parsed.get("runtime_ms"),
            cast=parsed.get("cast", []),
            extra=extra,
        )


class NfoPlugin(Plugin):
    manifest_path = Path(__file__).parent / "solune-plugin.toml"

    async def setup(self, ctx: PluginContext) -> None:
        ctx.register(
            "metadata.provider",
            "nfo",
            NfoProvider(ctx),
            priority=100,
            kinds=["movie", "series", "variety", "short_drama"],
            languages=["*"],
        )


plugin = NfoPlugin()
