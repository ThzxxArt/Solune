#!/usr/bin/env python3
"""Stage runtime assets and bundled official plugins inside the ``solune`` package.

Solune ships as a single Python distribution: the kernel wheel contains both built frontends,
the plugin SDK and all official plugins so ``pip install solune`` is immediately functional and
only one PyPI project needs to be maintained. The workspace packages under ``plugins/`` and
``packages/sdk-python`` remain the source of truth for development and are copied into
``backend/src`` only while building the release artifacts.
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STATIC = REPO / "backend" / "src" / "solune" / "_static"
BACKEND_SRC = REPO / "backend" / "src"
SDK_SOURCE = REPO / "packages" / "sdk-python" / "src" / "solune_plugin_sdk"
PLUGINS_ROOT = REPO / "plugins"


def bundled_sources() -> list[tuple[Path, str]]:
    """Return ``(source_dir, destination_name)`` for the SDK and every official plugin."""

    sources: list[tuple[Path, str]] = []
    if not SDK_SOURCE.is_dir():
        raise SystemExit(f"missing plugin SDK source: {SDK_SOURCE}")
    sources.append((SDK_SOURCE, SDK_SOURCE.name))
    for source in sorted(PLUGINS_ROOT.glob("*/src/*")):
        if not source.is_dir():
            continue
        if not (source / "__init__.py").is_file() or not (source / "solune-plugin.toml").is_file():
            raise SystemExit(f"invalid official plugin source directory: {source}")
        sources.append((source, source.name))
    if len(sources) != 22:
        raise SystemExit(f"expected plugin SDK + 21 official plugins, found {len(sources) - 1} plugins")
    return sources


def clean() -> None:
    if STATIC.exists():
        shutil.rmtree(STATIC)
    # Remove every previously staged SDK/plugin copy even if a plugin was renamed or removed.
    if BACKEND_SRC.is_dir():
        for target in list(BACKEND_SRC.iterdir()):
            if target.is_dir() and target.name.startswith("solune_") and target.name != "solune":
                shutil.rmtree(target)
            elif target.is_file() and target.name.startswith("solune_") and target.suffix in {".py", ".pyc"}:
                target.unlink()


def stage() -> None:
    clean()
    for name in ("web", "admin"):
        source = REPO / "frontend" / name / "dist"
        if not (source / "index.html").is_file():
            raise SystemExit(
                f"missing frontend build: {source / 'index.html'} (run `pnpm --dir frontend build` first)"
            )
        target = STATIC / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, target)
        files = sum(1 for path in target.rglob("*") if path.is_file())
        print(f"staged {name}: {files} files -> {target.relative_to(REPO)}")

    sources = bundled_sources()
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo")
    plugin_count = 0
    for source, name in sources:
        target = BACKEND_SRC / name
        shutil.copytree(source, target, ignore=ignore)
        if name != SDK_SOURCE.name:
            plugin_count += 1
    print(f"staged plugin sdk + {plugin_count} official plugins -> {BACKEND_SRC.relative_to(REPO)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clean", action="store_true", help="remove staged release assets and plugins")
    args = parser.parse_args(argv)
    if args.clean:
        clean()
        print("removed staged release assets and bundled plugins")
    else:
        stage()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
