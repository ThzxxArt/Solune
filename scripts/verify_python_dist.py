#!/usr/bin/env python3
"""Validate the Python sdist/wheel set produced for PyPI."""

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


def _workspace_projects(repo: Path) -> dict[str, Path]:
    projects: dict[str, Path] = {}
    candidates = [
        repo / "backend" / "pyproject.toml",
        *sorted((repo / "packages").glob("*/pyproject.toml")),
        *sorted((repo / "plugins").glob("*/pyproject.toml")),
    ]
    for path in candidates:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
        projects[str(data["project"]["name"])] = path
    return projects


def _dist_stem(name: str) -> str:
    return re.sub(r"[-_.]+", "_", name)


def verify(dist: Path, repo: Path, version: str) -> list[str]:
    errors: list[str] = []
    if not dist.is_dir():
        return [f"distribution directory not found: {dist}"]

    projects = _workspace_projects(repo)
    wheels = {path.name: path for path in dist.glob("*.whl")}
    sdists = {path.name: path for path in dist.glob("*.tar.gz")}
    expected_wheels: set[str] = set()
    expected_sdists: set[str] = set()

    for name in sorted(projects):
        stem = _dist_stem(name)
        wheel_name = f"{stem}-{version}-py3-none-any.whl"
        sdist_name = f"{stem}-{version}.tar.gz"
        expected_wheels.add(wheel_name)
        expected_sdists.add(sdist_name)

        wheel_path = wheels.get(wheel_name)
        sdist_path = sdists.get(sdist_name)
        if wheel_path is None:
            errors.append(f"missing wheel: {wheel_name}")
            continue
        if sdist_path is None:
            errors.append(f"missing sdist: {sdist_name}")

        try:
            with zipfile.ZipFile(wheel_path) as archive:
                names = archive.namelist()
                metadata_name = next((n for n in names if n.endswith(".dist-info/METADATA")), None)
                if metadata_name is None:
                    errors.append(f"{wheel_name}: METADATA missing")
                    continue
                metadata = archive.read(metadata_name).decode("utf-8")
                if NAME_PATTERN.search(metadata) is None:
                    errors.append(f"{wheel_name}: Name missing from metadata")
                elif NAME_PATTERN.search(metadata).group(1) != name:
                    errors.append(f"{wheel_name}: unexpected Name {NAME_PATTERN.search(metadata).group(1)!r}")
                if (
                    VERSION_PATTERN.search(metadata) is None
                    or VERSION_PATTERN.search(metadata).group(1) != version
                ):
                    errors.append(f"{wheel_name}: metadata version mismatch")
                if (
                    LICENSE_PATTERN.search(metadata) is None
                    or LICENSE_PATTERN.search(metadata).group(1) != "MIT"
                ):
                    errors.append(f"{wheel_name}: License-Expression must be MIT")
                if (
                    PYTHON_PATTERN.search(metadata) is None
                    or PYTHON_PATTERN.search(metadata).group(1) != ">=3.13"
                ):
                    errors.append(f"{wheel_name}: Requires-Python must be >=3.13")
                if name == "solune":
                    required = [
                        "solune/_static/web/index.html",
                        "solune/_static/admin/index.html",
                        "solune/migrations/env.py",
                        "solune/migrations/versions/0001_initial_schema.py",
                        "solune/migrations/versions/0002_intro_marks.py",
                        "solune/migrations/versions/0003_m3_ecosystem.py",
                    ]
                    for item in required:
                        if item not in names:
                            errors.append(f"{wheel_name}: missing bundled asset {item}")
                elif name == "solune-plugin-sdk":
                    if "solune_plugin_sdk/py.typed" not in names:
                        errors.append(f"{wheel_name}: missing py.typed")
                else:
                    if not any(n.endswith("/solune-plugin.toml") for n in names):
                        errors.append(f"{wheel_name}: missing solune-plugin.toml")
                    if name == "solune-plugin-example-hello-ui" and not any(
                        n.endswith("/ui/entry.js") for n in names
                    ):
                        errors.append(f"{wheel_name}: missing bundled ui/entry.js")
        except zipfile.BadZipFile:
            errors.append(f"{wheel_name}: invalid zip archive")

        if sdist_path is not None:
            try:
                with tarfile.open(sdist_path, "r:gz") as archive:
                    names = archive.getnames()
                    if not any(n.endswith("/pyproject.toml") for n in names):
                        errors.append(f"{sdist_name}: pyproject.toml missing")
                    if name == "solune":
                        for item in (
                            "/src/solune/_static/web/index.html",
                            "/src/solune/_static/admin/index.html",
                            "/src/solune/migrations/env.py",
                        ):
                            if not any(n.endswith(item) for n in names):
                                errors.append(f"{sdist_name}: missing {item}")
            except tarfile.TarError:
                errors.append(f"{sdist_name}: invalid tar archive")

    extra_wheels = sorted(set(wheels) - expected_wheels)
    extra_sdists = sorted(set(sdists) - expected_sdists)
    for item in extra_wheels:
        errors.append(f"unexpected wheel: {item}")
    for item in extra_sdists:
        errors.append(f"unexpected sdist: {item}")

    print(
        f"checked {len(wheels)} wheels + {len(sdists)} sdists for "
        f"{len(projects)} workspace packages (version {version})"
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
