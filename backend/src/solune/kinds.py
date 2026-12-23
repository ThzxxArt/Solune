"""Media kind helpers — kinds are declared by ``media.kind`` plugin capabilities."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .plugins.registry import ExtensionRegistry


@dataclass
class KindSpec:
    kind: str
    library_kind: str
    label: str
    label_en: str = ""
    icon: str = "film"
    structure: str = "single"  # single | series | album | photo_album
    extensions: list[str] = field(default_factory=list)
    accent: str = "#F6B64B"
    description: str = ""
    sort_default: str = "recent"
    navigation: bool = True
    episode_label: str = "集"
    order: int = 1000

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "libraryKind": self.library_kind,
            "label": self.label,
            "labelEn": self.label_en,
            "icon": self.icon,
            "structure": self.structure,
            "extensions": self.extensions,
            "accent": self.accent,
            "description": self.description,
            "sortDefault": self.sort_default,
            "navigation": self.navigation,
            "episodeLabel": self.episode_label,
            "order": self.order,
        }


def _spec_from_record(name: str, meta: dict[str, Any]) -> KindSpec:
    try:
        order = int(meta.get("order", 1000))
    except (TypeError, ValueError):
        order = 1000
    return KindSpec(
        kind=str(meta.get("kind") or name),
        library_kind=str(meta.get("library_kind") or name),
        label=str(meta.get("label") or name),
        label_en=str(meta.get("label_en") or ""),
        icon=str(meta.get("icon") or "film"),
        structure=str(meta.get("structure") or "single"),
        extensions=[str(e).lower().lstrip(".") for e in (meta.get("extensions") or [])],
        accent=str(meta.get("accent") or "#F6B64B"),
        description=str(meta.get("description") or ""),
        sort_default=str(meta.get("sort_default") or "recent"),
        navigation=bool(meta.get("navigation", True)),
        episode_label=str(meta.get("episode_label") or "集"),
        order=order,
    )


def _sorted_kind_records(registry: ExtensionRegistry) -> list[Any]:
    records = registry.list("media.kind")
    return sorted(
        records,
        key=lambda record: (
            -record.priority,
            _spec_from_record(record.name, record.meta if isinstance(record.meta, dict) else {}).order,
            record.name,
        ),
    )


def all_kinds(registry: ExtensionRegistry) -> dict[str, KindSpec]:
    """Return kind specs keyed by ``library_kind`` (ordered deterministically by priority / order)."""

    out: dict[str, KindSpec] = {}
    for record in _sorted_kind_records(registry):
        spec = _spec_from_record(record.name, record.meta if isinstance(record.meta, dict) else {})
        out.setdefault(spec.library_kind, spec)
    return out


def kind_for_library(registry: ExtensionRegistry, library_kind: str) -> KindSpec | None:
    for record in _sorted_kind_records(registry):
        meta = record.meta if isinstance(record.meta, dict) else {}
        if str(meta.get("library_kind") or record.name) == library_kind:
            return _spec_from_record(record.name, meta)
    return None


def kind_by_kind(registry: ExtensionRegistry, kind: str) -> KindSpec | None:
    for record in _sorted_kind_records(registry):
        meta = record.meta if isinstance(record.meta, dict) else {}
        if str(meta.get("kind") or record.name) == kind:
            return _spec_from_record(record.name, meta)
    return None


def season_kind(kind: str) -> str:
    return f"{kind}.season"


def episode_kind(kind: str) -> str:
    return f"{kind}.episode"


def track_kind(kind: str) -> str:
    return f"{kind}.track"


def image_kind(kind: str) -> str:
    return f"{kind}.image"


def nav_kinds(registry: ExtensionRegistry) -> list[KindSpec]:
    """Kinds that should appear in the user-side navigation."""

    return [spec for spec in all_kinds(registry).values() if spec.navigation]
