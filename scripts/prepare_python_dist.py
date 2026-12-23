#!/usr/bin/env python3
"""Stage built Web/Admin frontends inside the Python package for PyPI wheels.

The repository build serves ``frontend/*/dist`` directly. Published wheels need to be
self-contained, so this script copies both production builds into
``backend/src/solune/_static/{web,admin}`` before ``uv build`` and can clean them later.
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STATIC = REPO / "backend" / "src" / "solune" / "_static"


def clean() -> None:
    if STATIC.exists():
        shutil.rmtree(STATIC)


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clean", action="store_true", help="remove staged frontend assets")
    args = parser.parse_args(argv)
    if args.clean:
        clean()
        print("removed staged frontend assets")
    else:
        stage()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
