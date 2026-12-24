#!/usr/bin/env python3
"""Verify that every Solune package and artifact manifest agrees on one version.

Usage:
    python3 scripts/verify_release.py
    python3 scripts/verify_release.py --version 0.1.5
    python3 scripts/verify_release.py --tag v0.1.5
    python3 scripts/verify_release.py --print-version
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TAG_PATTERN = re.compile(r"^v(?P<version>\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)$")


def _read_toml(path: Path) -> dict:
    with path.open("rb") as handle:
        return tomllib.load(handle)


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _single_match(path: Path, pattern: str, *, flags: int = 0) -> str:
    matches = re.findall(pattern, path.read_text(encoding="utf-8"), flags)
    unique = sorted({str(item) for item in matches})
    if len(unique) != 1:
        raise ValueError(f"{path}: expected exactly one match for {pattern!r}, found {unique!r}")
    return unique[0]


def repo_version(repo: Path = REPO) -> str:
    init = repo / "backend" / "src" / "solune" / "__init__.py"
    return _single_match(init, r'__version__\s*=\s*"([^"]+)"')


def collect_versions(repo: Path = REPO) -> dict[str, str]:
    """Return every release-managed version marker as a ``label -> version`` map."""

    versions: dict[str, str] = {}
    versions["backend/src/solune/__init__.py"] = repo_version(repo)

    pyprojects = [
        repo / "pyproject.toml",
        repo / "backend" / "pyproject.toml",
        *sorted((repo / "packages").glob("*/pyproject.toml")),
        *sorted((repo / "plugins").glob("*/pyproject.toml")),
    ]
    for path in pyprojects:
        data = _read_toml(path)
        label = str(path.relative_to(repo))
        versions[label] = str(data["project"]["version"])

    for path in sorted((repo / "plugins").glob("*/src/*/solune-plugin.toml")):
        label = str(path.relative_to(repo))
        versions[label] = str(_read_toml(path)["plugin"]["version"])

    json_files = [
        repo / "frontend" / "package.json",
        repo / "frontend" / "web" / "package.json",
        repo / "frontend" / "admin" / "package.json",
        repo / "e2e" / "package.json",
        repo / "desktop" / "tauri" / "package.json",
        repo / "desktop" / "tauri" / "src-tauri" / "tauri.conf.json",
        repo / "mobile" / "capacitor" / "package.json",
    ]
    for path in json_files:
        label = str(path.relative_to(repo))
        versions[label] = str(_read_json(path)["version"])

    cargo = repo / "desktop" / "tauri" / "src-tauri" / "Cargo.toml"
    versions[str(cargo.relative_to(repo))] = str(_read_toml(cargo)["package"]["version"])

    gradle = repo / "mobile" / "capacitor" / "android" / "app" / "build.gradle"
    versions[str(gradle.relative_to(repo))] = _single_match(gradle, r'versionName\s+"([^"]+)"')

    pbxproj = repo / "mobile" / "capacitor" / "ios" / "App" / "App.xcodeproj" / "project.pbxproj"
    versions[str(pbxproj.relative_to(repo))] = _single_match(
        pbxproj, r"MARKETING_VERSION\s*=\s*\"?([^;\"]+)\"?;"
    )

    capacitor = repo / "mobile" / "capacitor" / "capacitor.config.ts"
    for index, match in enumerate(
        sorted(
            set(re.findall(r"SoluneMobile/([0-9]+\.[0-9]+\.[0-9]+)", capacitor.read_text(encoding="utf-8")))
        )
    ):
        versions[f"{capacitor.relative_to(repo)} (UA #{index + 1})"] = match

    simple_patterns = {
        "deploy/Dockerfile": r"ARG VERSION=([0-9]+\.[0-9]+\.[0-9]+)",
        "deploy/compose.build.yaml": r"image:\s*solune:([0-9]+\.[0-9]+\.[0-9]+)",
        "native/shell/shell.js": r"const VERSION = '([0-9]+\.[0-9]+\.[0-9]+)'",
        "native/shell/index.html": r"Solune 客户端 · v([0-9]+\.[0-9]+\.[0-9]+)",
        "frontend/web/public/sw.js": r"const CACHE = 'solune-shell-v([0-9]+\.[0-9]+\.[0-9]+)'",
        "frontend/web/src/lib/runtime.ts": r"runtimeConfig\(\)\.version \|\| '([0-9]+\.[0-9]+\.[0-9]+)'",
        "frontend/admin/src/lib/runtime.ts": r"runtimeConfig\(\)\.version \|\| '([0-9]+\.[0-9]+\.[0-9]+)'",
        "mobile/capacitor/android/app/src/main/java/com/thzxxart/solune/MainActivity.java": r"SoluneMobile/([0-9]+\.[0-9]+\.[0-9]+) Android",
        "packages/sdk-python/src/solune_plugin_sdk/__init__.py": r'__version__\s*=\s*"([0-9]+\.[0-9]+\.[0-9]+)"',
    }
    for label, pattern in simple_patterns.items():
        versions[label] = _single_match(repo / label, pattern)

    for source in sorted((repo / "backend" / "src").rglob("*.py")) + sorted(
        (repo / "plugins").glob("*/src/*/*.py")
    ):
        text = source.read_text(encoding="utf-8")
        for match in sorted(set(re.findall(r"Solune/([0-9]+\.[0-9]+\.[0-9]+)", text))):
            versions[f"{source.relative_to(repo)} (UA)"] = match
        for match in sorted(set(re.findall(r"Solune v([0-9]+\.[0-9]+\.[0-9]+)", text))):
            versions[f"{source.relative_to(repo)} (UA v)"] = match

    return versions


def check_release(
    repo: Path = REPO, *, expected: str | None = None, tag: str | None = None
) -> tuple[str, list[str]]:
    current = repo_version(repo)
    version = expected or current
    errors: list[str] = []

    if version != current:
        errors.append(f"requested version {version!r} does not match source version {current!r}")
    if tag is not None:
        match = TAG_PATTERN.match(tag)
        if not match:
            errors.append(f"tag {tag!r} is not a valid vMAJOR.MINOR.PATCH[-PRERELEASE] tag")
        elif match.group("version") != version:
            errors.append(f"tag {tag!r} does not match release version {version!r}")

    versions = collect_versions(repo)
    for label, found in versions.items():
        if found != version:
            errors.append(f"{label}: expected {version}, found {found}")

    changelog = repo / "CHANGELOG.md"
    if not changelog.is_file():
        errors.append("CHANGELOG.md is missing")
    elif f"## [{version}]" not in changelog.read_text(encoding="utf-8"):
        errors.append(f"CHANGELOG.md has no '## [{version}]' section")

    compose = repo / "deploy" / "compose.yaml"
    if compose.is_file():
        text = compose.read_text(encoding="utf-8")
        if f"ghcr.io/thzxxart/solune:{version}" not in text:
            errors.append(f"deploy/compose.yaml does not reference ghcr.io/thzxxart/solune:{version}")

    try:
        android_code = int(
            _single_match(
                repo / "mobile" / "capacitor" / "android" / "app" / "build.gradle",
                r"versionCode\s+(\d+)",
            )
        )
        ios_codes = set(
            re.findall(
                r"CURRENT_PROJECT_VERSION\s*=\s*\"?(\d+)\"?;",
                (
                    repo / "mobile" / "capacitor" / "ios" / "App" / "App.xcodeproj" / "project.pbxproj"
                ).read_text(encoding="utf-8"),
            )
        )
        if len(ios_codes) != 1:
            errors.append(f"iOS CURRENT_PROJECT_VERSION should have one value, found {sorted(ios_codes)}")
        elif int(next(iter(ios_codes))) != android_code:
            errors.append(
                f"Android versionCode {android_code} does not match iOS CURRENT_PROJECT_VERSION {next(iter(ios_codes))}"
            )
    except ValueError as error:
        errors.append(str(error))

    return version, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", help="expected release version (without leading v)")
    parser.add_argument("--tag", help="release tag, e.g. v0.1.5")
    parser.add_argument("--print-version", action="store_true", help="print the repository version and exit")
    parser.add_argument("--repo", type=Path, default=REPO)
    args = parser.parse_args(argv)

    if args.print_version:
        print(repo_version(args.repo))
        return 0

    version, errors = check_release(args.repo, expected=args.version, tag=args.tag)
    if errors:
        for error in errors:
            print(f"release check failed: {error}", file=sys.stderr)
        return 1
    count = len(collect_versions(args.repo))
    print(f"release version {version} verified across {count} version markers")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
