"""Extension point registry."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from typing import Any

from solune_plugin_sdk import Registration, load_manifest

__all__ = ["ExtensionRegistry", "Registration", "load_manifest"]


class ExtensionRegistry:
    """Holds every extension registered by the kernel and plugins.

    Records for one point are ordered by descending priority; equal priorities
    keep insertion order. Adding a record with the same ``(plugin_id, point, name)``
    replaces the previous one, which makes hot reload idempotent.
    """

    def __init__(self) -> None:
        self._records: dict[str, list[Registration]] = defaultdict(list)

    def add(self, record: Registration) -> None:
        bucket = self._records[record.point]
        bucket[:] = [r for r in bucket if not (r.plugin_id == record.plugin_id and r.name == record.name)]
        bucket.append(record)
        bucket.sort(key=lambda r: -r.priority)

    def remove_plugin(self, plugin_id: str) -> None:
        for point in list(self._records):
            remaining = [r for r in self._records[point] if r.plugin_id != plugin_id]
            if remaining:
                self._records[point] = remaining
            else:
                del self._records[point]

    def list(
        self,
        point: str,
        *,
        name: str | None = None,
        where: Callable[[Registration], bool] | None = None,
    ) -> list[Registration]:
        records = self._records.get(point, [])
        result = []
        for record in records:
            if name is not None and record.name != name:
                continue
            if where is not None and not where(record):
                continue
            result.append(record)
        return result

    def one(
        self,
        point: str,
        *,
        name: str | None = None,
        where: Callable[[Registration], bool] | None = None,
    ) -> Registration | None:
        records = self.list(point, name=name, where=where)
        return records[0] if records else None

    def points(self) -> list[str]:
        return sorted(self._records)

    def snapshot(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for point in sorted(self._records):
            for record in self._records[point]:
                out.append(
                    {
                        "point": record.point,
                        "name": record.name,
                        "pluginId": record.plugin_id,
                        "priority": record.priority,
                        "hasImpl": not isinstance(record.impl, dict),
                        "meta": _jsonable(record.meta),
                    }
                )
        return out


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)
