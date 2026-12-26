"""Solune plugin SDK — the stable contract between the Solune kernel and plugins.

Plugins must depend only on this package (and their own third-party dependencies),
never on kernel-private modules under ``solune.kernel``.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from solune_plugin_sdk.metadata import (
    EpisodeInfo,
    MetadataCandidate,
    MetadataProvider,
    MetadataQuery,
    MetadataResult,
)
from solune_plugin_sdk.storage import FoundFile, RemoteCacheBackend, RemoteFile

__version__ = "0.1.19"
API_VERSION = "1.0"

ENTRYPOINT_GROUP = "solune.plugins"
MANIFEST_FILENAME = "solune-plugin.toml"

_PLUGIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")


class ManifestError(ValueError):
    """Raised when a plugin manifest is structurally invalid."""


class ExtensionPoints:
    """Well-known extension point identifiers provided by the kernel."""

    MEDIA_KIND = "media.kind"
    FILENAME_PARSER = "filename.parser"
    METADATA_PROVIDER = "metadata.provider"
    TRANSCODE_PROFILE = "transcode.profile"
    THEME = "theme"
    UI_SLOT = "ui.slot"
    RECOMMEND_SIMILAR = "recommend.similar"
    TASK_HANDLER = "task.handler"
    EVENT_HANDLER = "event.handler"
    AUTH_PROVIDER = "auth.provider"
    NOTIFICATION_CHANNEL = "notification.channel"
    STORAGE_BACKEND = "storage.backend"
    DANMAKU_PROVIDER = "danmaku.provider"
    SUBTITLE_PROVIDER = "subtitle.provider"
    SEARCH_ASSISTANT = "search.assistant"
    SUBTITLE_PROCESSOR = "subtitle.processor"
    CAST_TARGET = "cast.target"


# --------------------------------------------------------------------------- #
# Version handling
# --------------------------------------------------------------------------- #


def parse_semver(value: str) -> tuple[int, int, int]:
    """Parse a lenient ``major[.minor[.patch]]`` version into a 3-tuple."""

    text = str(value).strip()
    if text[:1] in {"v", "V"}:
        text = text[1:]
    if not text:
        raise ValueError(f"invalid version: {value!r}")
    parts = text.split(".")
    if len(parts) > 3 or any(not part or not part.isascii() or not part.isdigit() for part in parts):
        raise ValueError(f"invalid version: {value!r}")
    nums = [int(part) for part in parts]
    while len(nums) < 3:
        nums.append(0)
    return nums[0], nums[1], nums[2]


def _match_clause(version: tuple[int, int, int], clause: str) -> bool:
    clause = clause.strip()
    if not clause or clause in {"*", "x", "any"}:
        return True
    if clause.startswith("^"):
        base = parse_semver(clause[1:])
        count = len([part for part in clause[1:].strip().lstrip("v").split(".") if part != ""])
        if base[0] > 0:
            upper = (base[0] + 1, 0, 0)
        elif count <= 1:
            upper = (1, 0, 0)
        elif base[1] > 0:
            upper = (0, base[1] + 1, 0)
        elif count == 2:
            upper = (0, 1, 0)
        else:
            upper = (0, 0, base[2] + 1)
        return base <= version < upper
    if clause.startswith("~"):
        base = parse_semver(clause[1:])
        count = len([part for part in clause[1:].strip().lstrip("v").split(".") if part != ""])
        upper = (base[0] + 1, 0, 0) if count <= 1 else (base[0], base[1] + 1, 0)
        return base <= version < upper
    for op in (">=", "<=", "==", ">", "<", "="):
        if clause.startswith(op):
            target = parse_semver(clause[len(op) :])
            return {
                ">=": version >= target,
                "<=": version <= target,
                "==": version == target,
                "=": version == target,
                ">": version > target,
                "<": version < target,
            }[op]
    return version == parse_semver(clause)


def version_satisfies(version: str, spec: str) -> bool:
    """Check whether ``version`` satisfies a comma-separated constraint spec.

    Supported syntax: ``*``, ``1.0``, ``==1.0``, ``>=1.0``, ``<2.0``, ``^1.0``, ``~1.2``.
    """

    try:
        parsed = parse_semver(version)
        clauses = [c for c in str(spec).split(",") if c.strip()]
        return all(_match_clause(parsed, c) for c in clauses) if clauses else True
    except ValueError:
        return False


def is_api_compatible(manifest: dict[str, Any], api_version: str = API_VERSION) -> bool:
    """Whether ``manifest`` accepts a kernel speaking ``api_version``."""

    spec = (manifest.get("plugin") or {}).get("solune_api", "*")
    return version_satisfies(api_version, spec)


# --------------------------------------------------------------------------- #
# Manifest
# --------------------------------------------------------------------------- #


def load_manifest(path: str | Path) -> dict[str, Any]:
    """Read and validate a ``solune-plugin.toml`` file."""

    path = Path(path)
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    validate_manifest(data)
    return data


def validate_manifest(data: dict[str, Any]) -> None:
    plugin = data.get("plugin")
    if not isinstance(plugin, dict):
        raise ManifestError("manifest is missing the [plugin] table")
    for key in ("id", "name", "version", "solune_api"):
        if not plugin.get(key):
            raise ManifestError(f"manifest is missing plugin.{key}")
    if not _PLUGIN_ID_RE.match(str(plugin["id"])):
        raise ManifestError(f"invalid plugin id: {plugin['id']!r}")
    try:
        parse_semver(str(plugin["version"]))
    except ValueError as exc:
        raise ManifestError(str(exc)) from exc
    api_spec = str(plugin.get("solune_api") or "").strip()
    if not api_spec:
        raise ManifestError("manifest is missing plugin.solune_api")
    for clause in (part.strip() for part in api_spec.split(",")):
        if not clause or clause in {"*", "x", "any"}:
            continue
        cleaned = clause
        for prefix in ("^", "~", ">=", "<=", "==", ">", "<", "="):
            if cleaned.startswith(prefix):
                cleaned = cleaned[len(prefix) :]
                break
        try:
            parse_semver(cleaned)
        except ValueError as exc:
            raise ManifestError(f"invalid plugin.solune_api: {api_spec!r}") from exc
    capabilities = data.get("capabilities", [])
    if not isinstance(capabilities, list):
        raise ManifestError("capabilities must be an array of tables ([[capabilities]])")
    for cap in capabilities:
        if not isinstance(cap, dict) or not cap.get("point"):
            raise ManifestError("each capability needs a 'point'")


def manifest_permissions(manifest: dict[str, Any]) -> dict[str, Any]:
    perms = manifest.get("permissions") or {}
    return dict(perms) if isinstance(perms, dict) else {}


# --------------------------------------------------------------------------- #
# Plugin base classes
# --------------------------------------------------------------------------- #


class Plugin:
    """Base class for code plugins.

    Either set ``manifest_path`` (a packaged ``solune-plugin.toml``) or provide
    ``manifest`` directly. The kernel fills in ``manifest`` before ``setup``.
    """

    manifest_path: Path | None = None
    manifest: dict[str, Any] | None = None

    async def setup(self, ctx: PluginContext) -> None:
        """Register capabilities, events, tasks and routers. Called once on enable."""

    async def on_enable(self) -> None:
        """Called after ``setup`` succeeded."""

    async def on_disable(self) -> None:
        """Called before registrations of this plugin are torn down."""


class DeclarativePlugin(Plugin):
    """A plugin made only of a manifest (no Python code).

    All behaviour comes from ``[[capabilities]]`` entries in the manifest.
    """

    def __init__(self, manifest_path: str | Path) -> None:
        self.manifest_path = Path(manifest_path)
        self.manifest = load_manifest(self.manifest_path)


# --------------------------------------------------------------------------- #
# Runtime context handed to plugins
# --------------------------------------------------------------------------- #


@dataclass(slots=True)
class Registration:
    """One implementation registered for an extension point."""

    point: str
    name: str
    impl: Any
    meta: dict[str, Any] = field(default_factory=dict)
    plugin_id: str = ""
    priority: int = 50


class PluginContext:
    """Per-plugin handle to the kernel.

    ``registry``, ``events``, ``tasks``, ``db``, ``http`` and ``kv`` are supplied
    by the kernel and follow the duck-typed interfaces used by the docs.
    """

    def __init__(
        self,
        *,
        plugin_id: str,
        manifest: dict[str, Any],
        config: dict[str, Any],
        logger: Any,
        registry: Any,
        events: Any,
        tasks: Any,
        db: Any,
        http: Any,
        kv: Any,
    ) -> None:
        self.plugin_id = plugin_id
        self.manifest = manifest
        self.config = config
        self.logger = logger
        self.db = db
        self.http = http
        self.kv = kv
        self.routers: list[tuple[Any, str]] = []
        self._registry = registry
        self._events = events
        self._tasks = tasks

    # -- extension points ---------------------------------------------------

    def register(
        self,
        point: str,
        name: str,
        impl: Any = None,
        *,
        priority: int = 50,
        **meta: Any,
    ) -> Registration:
        """Register an implementation for an extension point."""

        record = Registration(
            point=point,
            name=name,
            impl=impl if impl is not None else meta,
            meta=dict(meta),
            plugin_id=self.plugin_id,
            priority=priority,
        )
        self._registry.add(record)
        return record

    # -- events / tasks -----------------------------------------------------

    def subscribe(self, event_type: str, handler: Any) -> None:
        """Subscribe to a domain event (e.g. ``item.imported``, ``playback.finished``)."""

        self._events.subscribe(event_type, handler, plugin_id=self.plugin_id)

    def register_task(
        self,
        type_name: str,
        handler: Any,
        *,
        queue: str = "default",
        max_concurrent: int = 1,
    ) -> None:
        """Register a background job type that the kernel scheduler can run."""

        self._tasks.register(
            type_name,
            handler,
            plugin_id=self.plugin_id,
            queue=queue,
            max_concurrent=max_concurrent,
        )

    # -- HTTP routes --------------------------------------------------------

    def include_router(self, router: Any, prefix: str = "") -> None:
        """Expose a FastAPI router under ``/api/v1/plugins/{plugin_id}{prefix}``."""

        self.routers.append((router, prefix))


__all__ = [
    "API_VERSION",
    "ENTRYPOINT_GROUP",
    "MANIFEST_FILENAME",
    "DeclarativePlugin",
    "EpisodeInfo",
    "ExtensionPoints",
    "FoundFile",
    "ManifestError",
    "MetadataCandidate",
    "MetadataProvider",
    "MetadataQuery",
    "MetadataResult",
    "Plugin",
    "PluginContext",
    "Registration",
    "RemoteCacheBackend",
    "RemoteFile",
    "is_api_compatible",
    "load_manifest",
    "manifest_permissions",
    "parse_semver",
    "validate_manifest",
    "version_satisfies",
]
