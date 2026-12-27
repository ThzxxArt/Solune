#!/usr/bin/env python3
"""Validate the single ``solune`` sdist/wheel set produced for PyPI.

The release ships as one distribution: the ``solune`` wheel bundles both compiled frontends,
the plugin SDK, all 21 official plugins and their entry points. This script verifies the archive
contents and metadata before upload, including the absence of external ``solune-plugin-*``
dependencies.
"""

from __future__ import annotations

import argparse
import re
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
NAME_PATTERN = re.compile(r"^Name: (.+)$", re.MULTILINE)
VERSION_PATTERN = re.compile(r"^Version: (.+)$", re.MULTILINE)
LICENSE_PATTERN = re.compile(r"^License-Expression: (.+)$", re.MULTILINE)
PYTHON_PATTERN = re.compile(r"^Requires-Python: (.+)$", re.MULTILINE)
EXTERNAL_PLUGIN_DEP = re.compile(r"^Requires-Dist: solune-plugin", re.MULTILINE)

MIGRATION_ASSETS = [
    path.relative_to(REPO / "backend" / "src").as_posix()
    for path in sorted((REPO / "backend" / "src" / "solune" / "migrations" / "versions").glob("*.py"))
]
REQUIRED_SOLUNE_ASSETS = [
    "solune/_static/web/index.html",
    "solune/_static/web/manifest.webmanifest",
    "solune/_static/admin/index.html",
    "solune/migrations/env.py",
    *MIGRATION_ASSETS,
    "solune_plugin_sdk/__init__.py",
    "solune_plugin_sdk/py.typed",
]


def _dist_stem(name: str) -> str:
    return re.sub(r"[-_.]+", "_", name)


def _official_plugins(repo: Path) -> list[tuple[str, str, str]]:
    """Return ``(entry_point_name, module_name, entry_point_value)`` for official plugins."""

    plugins: list[tuple[str, str, str]] = []
    for pyproject in sorted((repo / "plugins").glob("*/pyproject.toml")):
        with pyproject.open("rb") as handle:
            data = tomllib.load(handle)
        modules = sorted(
            path.name
            for path in (pyproject.parent / "src").iterdir()
            if path.is_dir() and path.name != "__pycache__"
        )
        if len(modules) != 1:
            raise ValueError(f"{pyproject}: expected one source module, found {modules}")
        entries = (data.get("project", {}).get("entry-points", {}) or {}).get("solune.plugins", {}) or {}
        if len(entries) != 1:
            raise ValueError(f"{pyproject}: expected one solune.plugins entry point, found {entries}")
        entry_name, entry_value = next(iter(entries.items()))
        plugins.append((str(entry_name), modules[0], str(entry_value)))
    if len(plugins) != 21:
        raise ValueError(f"expected 21 official plugins, found {len(plugins)}")
    return plugins


def verify(dist: Path, repo: Path, version: str) -> list[str]:
    errors: list[str] = []
    if not dist.is_dir():
        return [f"distribution directory not found: {dist}"]

    try:
        plugins = _official_plugins(repo)
    except Exception as exc:
        return [f"invalid official plugin workspace: {exc}"]

    wheels = {path.name: path for path in dist.glob("*.whl")}
    sdists = {path.name: path for path in dist.glob("*.tar.gz")}
    expected_wheel = f"solune-{version}-py3-none-any.whl"
    expected_sdist = f"solune-{version}.tar.gz"

    extra_wheels = sorted(set(wheels) - {expected_wheel})
    extra_sdists = sorted(set(sdists) - {expected_sdist})
    for item in extra_wheels:
        errors.append(f"unexpected wheel: {item}")
    for item in extra_sdists:
        errors.append(f"unexpected sdist: {item}")

    wheel_path = wheels.get(expected_wheel)
    if wheel_path is None:
        errors.append(f"missing wheel: {expected_wheel}")
    else:
        try:
            with zipfile.ZipFile(wheel_path) as archive:
                names = archive.namelist()
                name_set = set(names)
                metadata_name = next((n for n in names if n.endswith(".dist-info/METADATA")), None)
                if metadata_name is None:
                    errors.append(f"{expected_wheel}: METADATA missing")
                else:
                    metadata = archive.read(metadata_name).decode("utf-8")
                    if (
                        NAME_PATTERN.search(metadata) is None
                        or NAME_PATTERN.search(metadata).group(1) != "solune"
                    ):
                        errors.append(f"{expected_wheel}: unexpected Name")
                    if (
                        VERSION_PATTERN.search(metadata) is None
                        or VERSION_PATTERN.search(metadata).group(1) != version
                    ):
                        errors.append(f"{expected_wheel}: metadata version mismatch")
                    if (
                        LICENSE_PATTERN.search(metadata) is None
                        or LICENSE_PATTERN.search(metadata).group(1) != "MIT"
                    ):
                        errors.append(f"{expected_wheel}: License-Expression must be MIT")
                    if (
                        PYTHON_PATTERN.search(metadata) is None
                        or PYTHON_PATTERN.search(metadata).group(1) != ">=3.13"
                    ):
                        errors.append(f"{expected_wheel}: Requires-Python must be >=3.13")
                    external = EXTERNAL_PLUGIN_DEP.findall(metadata)
                    if external:
                        errors.append(
                            f"{expected_wheel}: must not depend on separate plugin packages: {external}"
                        )

                for item in REQUIRED_SOLUNE_ASSETS:
                    if item not in name_set:
                        errors.append(f"{expected_wheel}: missing bundled asset {item}")

                for entry_name, module, entry_value in plugins:
                    if f"{module}/__init__.py" not in name_set:
                        errors.append(f"{expected_wheel}: missing official plugin module {module}")
                    if f"{module}/solune-plugin.toml" not in name_set:
                        errors.append(f"{expected_wheel}: missing manifest for {module}")
                    if module == "solune_example_hello_ui" and f"{module}/ui/entry.js" not in name_set:
                        errors.append(f"{expected_wheel}: missing bundled ui/entry.js")
                    _ = entry_name, entry_value

                entry_points_name = next(
                    (n for n in names if n.endswith(".dist-info/entry_points.txt")), None
                )
                if entry_points_name is None:
                    errors.append(f"{expected_wheel}: entry_points.txt missing")
                else:
                    entry_points = archive.read(entry_points_name).decode("utf-8")
                    if "[solune.plugins]" not in entry_points:
                        errors.append(f"{expected_wheel}: [solune.plugins] entry point group missing")
                    for entry_name, _module, entry_value in plugins:
                        line = f"{entry_name} = {entry_value}"
                        if line not in entry_points.splitlines():
                            errors.append(f"{expected_wheel}: missing entry point {line!r}")

                if any("__pycache__" in name or name.endswith((".pyc", ".pyo")) for name in names):
                    errors.append(f"{expected_wheel}: contains bytecode cache files")
        except zipfile.BadZipFile:
            errors.append(f"{expected_wheel}: invalid zip archive")

    sdist_path = sdists.get(expected_sdist)
    if sdist_path is None:
        errors.append(f"missing sdist: {expected_sdist}")
    else:
        try:
            with tarfile.open(sdist_path, "r:gz") as archive:
                names = archive.getnames()
                if not any(n.endswith("/pyproject.toml") for n in names):
                    errors.append(f"{expected_sdist}: pyproject.toml missing")
                pkg_info_name = next(
                    (n for n in names if n.endswith("/PKG-INFO") and n.count("/") == 1), None
                )
                if pkg_info_name is None:
                    errors.append(f"{expected_sdist}: PKG-INFO missing")
                else:
                    info_member = archive.extractfile(pkg_info_name)
                    metadata = (
                        info_member.read().decode("utf-8", errors="replace")
                        if info_member is not None
                        else ""
                    )
                    if (
                        NAME_PATTERN.search(metadata) is None
                        or NAME_PATTERN.search(metadata).group(1) != "solune"
                    ):
                        errors.append(f"{expected_sdist}: unexpected Name")
                    if (
                        VERSION_PATTERN.search(metadata) is None
                        or VERSION_PATTERN.search(metadata).group(1) != version
                    ):
                        errors.append(f"{expected_sdist}: metadata version mismatch")
                    if (
                        LICENSE_PATTERN.search(metadata) is None
                        or LICENSE_PATTERN.search(metadata).group(1) != "MIT"
                    ):
                        errors.append(f"{expected_sdist}: License-Expression must be MIT")
                    if (
                        PYTHON_PATTERN.search(metadata) is None
                        or PYTHON_PATTERN.search(metadata).group(1) != ">=3.13"
                    ):
                        errors.append(f"{expected_sdist}: Requires-Python must be >=3.13")
                    external = EXTERNAL_PLUGIN_DEP.findall(metadata)
                    if external:
                        errors.append(
                            f"{expected_sdist}: must not depend on separate plugin packages: {external}"
                        )
                for item in REQUIRED_SOLUNE_ASSETS:
                    if not any(n.endswith("/src/" + item) for n in names):
                        errors.append(f"{expected_sdist}: missing {item}")
                for _entry_name, module, _entry_value in plugins:
                    if not any(n.endswith(f"/src/{module}/solune-plugin.toml") for n in names):
                        errors.append(f"{expected_sdist}: missing manifest for {module}")
                    if not any(n.endswith(f"/src/{module}/__init__.py") for n in names):
                        errors.append(f"{expected_sdist}: missing plugin module {module}")
                    if module == "solune_example_hello_ui" and not any(
                        n.endswith(f"/src/{module}/ui/entry.js") for n in names
                    ):
                        errors.append(f"{expected_sdist}: missing bundled ui/entry.js")
        except tarfile.TarError:
            errors.append(f"{expected_sdist}: invalid tar archive")

    print(
        f"checked 1 wheel + 1 sdist for solune (version {version}) "
        f"with {len(plugins)} bundled official plugins"
    )
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--repo", type=Path, default=REPO)
    args = parser.parse_args(argv)
    errors = verify(args.dist, args.repo, args.version)
    if errors:
        for error in errors:
            print(f"python dist check failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
