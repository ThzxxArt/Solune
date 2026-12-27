"""NFO metadata provider: reads Jellyfin/Kodi-compatible ``.nfo`` files and local artwork."""

from __future__ import annotations

import codecs
import contextlib
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from solune_plugin_sdk import (
    EpisodeInfo,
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
MAX_NFO_BYTES = 2 * 1024 * 1024
MAX_EPISODE_NFOS = 300
_SEASON_DIR_RE = re.compile(
    r"(?i)^(season[.\s_-]*\d{1,2}|s\d{1,2}|specials?)$|^第\s*[0-9零〇一二三四五六七八九十两]+\s*[季部]$"
)
_MPAA_RATINGS = {
    "G": 0,
    "TV-G": 0,
    "TV-Y": 0,
    "TV-Y7": 0,
    "PG": 6,
    "TV-PG": 6,
    "PG-13": 12,
    "TV-14": 12,
    "12": 12,
    "12A": 12,
    "R": 18,
    "NC-17": 18,
    "TV-MA": 18,
    "18": 18,
}
_EXTERNAL_ID_KEYS = {"imdb_id": "imdb", "tvdb_id": "tvdb", "tmdb_id": "tmdb"}


def _read_text(path: Path) -> str | None:
    try:
        with Path(path).open("rb") as handle:
            raw = handle.read(MAX_NFO_BYTES + 1)
    except OSError:
        return None
    if len(raw) > MAX_NFO_BYTES:
        return None
    if raw.startswith(codecs.BOM_UTF32_LE):
        return raw[4:].decode("utf-32-le", errors="replace")
    if raw.startswith(codecs.BOM_UTF32_BE):
        return raw[4:].decode("utf-32-be", errors="replace")
    if raw.startswith(codecs.BOM_UTF8):
        return raw[3:].decode("utf-8", errors="replace")
    if raw.startswith(codecs.BOM_UTF16_LE):
        return raw[2:].decode("utf-16-le", errors="replace")
    if raw.startswith(codecs.BOM_UTF16_BE):
        return raw[2:].decode("utf-16-be", errors="replace")
    for encoding in ("utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _find_image(directory: Path, names: tuple[str, ...]) -> bytes | None:
    try:
        entries = {entry.name.casefold(): entry for entry in Path(directory).iterdir() if entry.is_file()}
    except OSError:
        return None
    for name in names:
        candidate = entries.get(name.casefold())
        if candidate is None:
            continue
        try:
            if candidate.stat().st_size <= MAX_IMAGE_BYTES:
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


def _unique_clean(values: list[str]) -> list[str]:
    cleaned = [value.strip() for value in values if value and value.strip()]
    return list(dict.fromkeys(cleaned))


def _series_int(root: ET.Element, *names: str) -> int | None:
    for name in names:
        value = _text(root, name)
        if not value:
            continue
        try:
            number = int(value.split(".")[0])
        except (TypeError, ValueError):
            continue
        if number >= 0:
            return number
    return None


def _find_named_file(directory: Path, filename: str) -> Path | None:
    """Case-insensitive lookup of one direct child file (``Movie.nfo`` / ``TVShow.nfo``)."""

    wanted = filename.casefold()
    try:
        for entry in Path(directory).iterdir():
            if entry.is_file() and entry.name.casefold() == wanted:
                return entry
    except OSError:
        return None
    return None


def parse_nfo(content: str) -> dict[str, Any]:
    """Parse a movie/tvshow/episode NFO document into plain fields (empty if unusable)."""

    text = (content or "").strip()
    if not text:
        return {}
    upper = text.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        return {}
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        # Kodi-era NFO files frequently contain bare ``&`` characters; retry once after escaping
        # only ampersands that are not already part of an XML entity and dropping control chars.
        repaired = re.sub(r"&(?!(?:[A-Za-z][A-Za-z0-9]+|#\d+|#x[0-9A-Fa-f]+);)", "&amp;", text)
        repaired = "".join(ch for ch in repaired if ch in "\t\n\r" or ord(ch) >= 32)
        try:
            root = ET.fromstring(repaired)
        except ET.ParseError:
            return {}
    data: dict[str, Any] = {}
    title = _text(root, "title")
    if title:
        data["title"] = title
    original_title = _text(root, "originaltitle")
    if original_title:
        data["original_title"] = original_title
    year = _text(root, "year")
    if year and year[:4].isdigit():
        parsed_year = int(year[:4])
        if 1800 <= parsed_year <= 2200:
            data["year"] = parsed_year
    overview = _text(root, "plot", "outline")
    if overview:
        data["overview"] = overview
    thumb = _text(root, "thumb")
    if thumb:
        data["thumb"] = thumb
    rating = _text(root, "rating")
    rating_candidates = (
        [rating]
        if rating
        else [(nested.findtext("value") or "").strip() for nested in root.findall(".//ratings/rating")]
    )
    for candidate in rating_candidates:
        if not candidate:
            continue
        with contextlib.suppress(ValueError):
            value = float(candidate.split("/")[0])
            if math.isfinite(value):
                data["rating"] = max(0.0, min(10.0, value))
                break
    collection = root.find("set")
    collection_name = (collection.findtext("name") or "").strip() if collection is not None else ""
    if collection_name:
        data["collection"] = collection_name
    genres = _unique_clean([el.text or "" for el in root.findall("genre")])
    if genres:
        data["genres"] = genres
    tags = _unique_clean([el.text or "" for el in root.findall("tag")])
    if tags:
        data["tags"] = tags
    countries = _unique_clean([el.text or "" for el in root.findall("country")])
    if countries:
        data["countries"] = countries
    premiered = _text(root, "premiered", "releasedate", "aired")
    if premiered:
        data["premiere_date"] = premiered[:10]
    runtime = _text(root, "runtime")
    if runtime:
        head = runtime.split(".")[0].strip()
        if head.isdigit() and int(head) > 0:
            data["runtime_ms"] = int(head) * 60_000
    mpaa = _text(root, "mpaa")
    if mpaa and mpaa.strip().upper() in _MPAA_RATINGS:
        data["age_rating"] = _MPAA_RATINGS[mpaa.strip().upper()]
    cast: list[dict[str, str]] = []
    seen_cast: set[tuple[str, str, str]] = set()
    for actor in root.findall("actor"):
        if len(cast) >= 200:
            break
        name = (actor.findtext("name") or "").strip()
        if not name:
            continue
        character = (actor.findtext("role") or "").strip()
        key = (name, "actor", character)
        if key in seen_cast:
            continue
        seen_cast.add(key)
        cast.append({"name": name, "role": "actor", "character": character})
    for director in root.findall("director"):
        if len(cast) >= 200:
            break
        name = (director.text or "").strip()
        if not name:
            continue
        key = (name, "director", "")
        if key in seen_cast:
            continue
        seen_cast.add(key)
        cast.append({"name": name, "role": "director", "character": ""})
    for credit in root.findall("credits"):
        if len(cast) >= 200:
            break
        name = (credit.text or "").strip()
        if not name:
            continue
        key = (name, "writer", "")
        if key in seen_cast:
            continue
        seen_cast.add(key)
        cast.append({"name": name, "role": "writer", "character": ""})
    if cast:
        data["cast"] = cast
    external_ids: dict[str, str] = {}
    for uniqueid in root.findall("uniqueid"):
        uid_type = (uniqueid.attrib.get("type") or "").strip().lower()
        value = (uniqueid.text or "").strip()
        if not uid_type or not value:
            continue
        key = _EXTERNAL_ID_KEYS.get(uid_type, uid_type)
        external_ids[key] = value
    if external_ids:
        data["external_ids"] = external_ids
    season = _series_int(root, "season")
    if season is not None:
        data["season"] = season
    episode = _series_int(root, "episode")
    if episode is not None and episode > 0:
        data["episode"] = episode
    return data


def _find_show_nfo(directory: Path) -> tuple[Path, Path] | None:
    current = Path(directory)
    for _ in range(3):
        candidate = _find_named_file(current, "tvshow.nfo")
        if candidate is not None:
            return candidate, current
        if current.parent == current:
            break
        current = current.parent
    return None


def _nfo_candidates(query: MetadataQuery) -> list[tuple[Path, Path, str]]:
    """Ordered ``(nfo_path, asset_dir, root_kind)`` candidates for an item."""

    files = [Path(str(p)) for p in (query.extra.get("_files") or [])]
    dirs = [Path(str(d)) for d in (query.extra.get("_dirs") or [])]
    found: list[tuple[Path, Path, str]] = []
    seen: set[Path] = set()

    def add(nfo_path: Path, asset_dir: Path, root_kind: str) -> None:
        try:
            key = nfo_path.resolve()
        except OSError:
            key = nfo_path
        if key in seen:
            return
        seen.add(key)
        found.append((nfo_path, asset_dir, root_kind))

    if query.kind == "movie":
        for file in files:
            nfo = _find_named_file(file.parent, f"{file.stem}.nfo")
            if nfo is not None:
                add(nfo, file.parent, "movie")
        for directory in dirs:
            nfo = _find_named_file(directory, "movie.nfo")
            if nfo is not None:
                add(nfo, directory, "movie")
    else:
        search_dirs: list[Path] = []
        for directory in dirs:
            if directory not in search_dirs:
                search_dirs.append(directory)
        for file in files:
            if file.parent not in search_dirs:
                search_dirs.append(file.parent)
        for directory in search_dirs:
            hit = _find_show_nfo(directory)
            if hit is not None:
                add(hit[0], hit[1], "tvshow")
    return found


def _episode_nfo_paths(query: MetadataQuery, exclude: Path) -> list[str]:
    try:
        excluded = exclude.resolve()
    except OSError:
        excluded = exclude
    out: list[str] = []
    seen: set[Path] = set()
    for raw in query.extra.get("_files") or []:
        file = Path(str(raw))
        candidate = _find_named_file(file.parent, f"{file.stem}.nfo")
        if candidate is None or candidate.name.lower() == "tvshow.nfo":
            continue
        try:
            key = candidate.resolve()
        except OSError:
            key = candidate
        if key == excluded or key in seen:
            continue
        seen.add(key)
        out.append(str(candidate))
        if len(out) >= MAX_EPISODE_NFOS:
            break
    return out


class NfoProvider:
    name = "nfo"

    def __init__(self, ctx: PluginContext) -> None:
        self.ctx = ctx

    async def search(self, query: MetadataQuery) -> list[MetadataCandidate]:
        for nfo_path, asset_dir, root_kind in _nfo_candidates(query):
            parsed = parse_nfo(_read_text(nfo_path) or "")
            if not parsed:
                continue
            payload: dict[str, Any] = {
                "trusted": True,
                "nfo": str(nfo_path),
                "dir": str(asset_dir),
                "root_kind": root_kind,
            }
            if root_kind == "tvshow":
                episode_paths = _episode_nfo_paths(query, nfo_path)
                if episode_paths:
                    payload["episode_nfos"] = episode_paths
            return [
                MetadataCandidate(
                    provider="nfo",
                    external_id=str(nfo_path),
                    title=parsed.get("title") or query.title,
                    original_title=parsed.get("original_title"),
                    year=parsed.get("year"),
                    overview=parsed.get("overview") or "",
                    score=1.0,
                    payload=payload,
                )
            ]
        return []

    async def fetch(self, candidate: MetadataCandidate) -> MetadataResult | None:
        nfo_path = Path(str(candidate.payload.get("nfo") or ""))
        asset_dir = Path(str(candidate.payload.get("dir") or nfo_path.parent))
        parsed = parse_nfo(_read_text(nfo_path) or "")
        if not parsed:
            return None
        episodes: list[EpisodeInfo] = []
        seen_episodes: set[tuple[int, int]] = set()
        for raw_path in candidate.payload.get("episode_nfos") or []:
            episode_data = parse_nfo(_read_text(Path(str(raw_path))) or "")
            if not episode_data:
                continue
            try:
                season = int(episode_data.get("season") if episode_data.get("season") is not None else 1)
                number = int(episode_data.get("episode") or 0)
            except (TypeError, ValueError):
                continue
            key = (season, number)
            if number <= 0 or key in seen_episodes:
                continue
            seen_episodes.add(key)
            still = str(episode_data.get("thumb") or "").strip()
            episodes.append(
                EpisodeInfo(
                    season_number=season,
                    episode_number=number,
                    title=str(episode_data.get("title") or ""),
                    overview=str(episode_data.get("overview") or ""),
                    air_date=episode_data.get("premiere_date"),
                    still_url=still if still.startswith(("http://", "https://")) else None,
                )
            )
        episodes.sort(key=lambda item: (item.season_number, item.episode_number))
        extra: dict[str, Any] = {}
        if parsed.get("external_ids"):
            extra["external_ids"] = parsed["external_ids"]
        if parsed.get("collection"):
            extra["collection"] = parsed["collection"]
        poster = _find_image(asset_dir, POSTER_NAMES)
        backdrop = _find_image(asset_dir, BACKDROP_NAMES)
        thumb = str(parsed.get("thumb") or "").strip()
        remote_thumb = thumb if thumb.startswith(("http://", "https://")) else None
        return MetadataResult(
            provider="nfo",
            external_id=str(nfo_path),
            title=parsed.get("title") or candidate.title,
            original_title=parsed.get("original_title"),
            year=parsed.get("year"),
            overview=parsed.get("overview") or "",
            poster_url=None if poster is not None else remote_thumb,
            poster_data=poster,
            backdrop_data=backdrop,
            logo_data=_find_image(asset_dir, LOGO_NAMES),
            ratings={"nfo": parsed["rating"]} if "rating" in parsed else {},
            genres=parsed.get("genres", []),
            tags=parsed.get("tags", []),
            countries=parsed.get("countries", []),
            premiere_date=parsed.get("premiere_date"),
            runtime_ms=parsed.get("runtime_ms"),
            age_rating=parsed.get("age_rating"),
            cast=parsed.get("cast", []),
            episodes=episodes,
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
