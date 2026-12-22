"""Test helpers that do not need a running app."""

from __future__ import annotations

from importlib import metadata as importlib_metadata
from typing import Any

from solune.plugins.registry import ExtensionRegistry, Registration
from solune_plugin_sdk import Plugin, load_manifest


def make_registry(plugin_ids: list[str] | None = None) -> tuple[ExtensionRegistry, Any]:
    """Build an ExtensionRegistry from installed entry-point plugin manifests only."""

    registry = ExtensionRegistry()
    for ep in importlib_metadata.entry_points(group="solune.plugins"):
        obj = ep.load()
        if not isinstance(obj, Plugin):
            continue
        manifest = obj.manifest or load_manifest(obj.manifest_path)
        plugin_id = manifest["plugin"]["id"]
        if plugin_ids is not None and plugin_id not in plugin_ids:
            continue
        for cap in manifest.get("capabilities", []):
            meta = dict(cap.get("meta") or {})
            registry.add(
                Registration(
                    point=str(cap["point"]),
                    name=str(cap.get("name") or str(cap["point"]).rsplit(".", 1)[-1]),
                    impl=meta,
                    meta=meta,
                    plugin_id=plugin_id,
                    priority=int(cap.get("priority", 50)),
                )
            )
    return registry, None
