"""Data shapes shared between the kernel metadata pipeline and metadata providers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class MetadataQuery:
    """What the kernel knows about an item before scraping."""

    title: str
    kind: str
    year: int | None = None
    library_kind: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class MetadataCandidate:
    """One search hit returned by a provider; safe to persist as JSON via ``payload``."""

    provider: str = ""
    external_id: str = ""
    title: str = ""
    original_title: str | None = None
    year: int | None = None
    overview: str = ""
    poster_url: str | None = None
    backdrop_url: str | None = None
    score: float = 0.0
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class EpisodeInfo:
    season_number: int
    episode_number: int
    title: str = ""
    overview: str = ""
    air_date: str | None = None
    still_url: str | None = None


@dataclass
class MetadataResult:
    """Full metadata for one item, fetched from a provider."""

    provider: str = ""
    external_id: str = ""
    title: str = ""
    original_title: str | None = None
    year: int | None = None
    overview: str = ""
    poster_url: str | None = None
    backdrop_url: str | None = None
    logo_url: str | None = None
    # Providers that read local files (e.g. NFO) can hand over bytes directly.
    poster_data: bytes | None = None
    backdrop_data: bytes | None = None
    logo_data: bytes | None = None
    ratings: dict[str, float] = field(default_factory=dict)
    genres: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    countries: list[str] = field(default_factory=list)
    premiere_date: str | None = None
    runtime_ms: int | None = None
    age_rating: int | None = None
    cast: list[dict[str, str]] = field(default_factory=list)
    seasons: list[dict[str, Any]] = field(default_factory=list)
    episodes: list[EpisodeInfo] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)


class MetadataProvider(Protocol):
    """Interface a ``metadata.provider`` extension must implement."""

    name: str

    async def search(self, query: MetadataQuery) -> list[MetadataCandidate]: ...

    async def fetch(self, candidate: MetadataCandidate) -> MetadataResult | None: ...
