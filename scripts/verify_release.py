#!/usr/bin/env python3
"""Verify that every Solune package and artifact manifest agrees on one version.

Usage:
    python3 scripts/verify_release.py
    python3 scripts/verify_release.py --version 0.1.20
    python3 scripts/verify_release.py --tag v0.1.20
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
        for label, pattern in (
            ("UA", r"Solune/([0-9]+\.[0-9]+\.[0-9]+)"),
            ("UA v", r"Solune v([0-9]+\.[0-9]+\.[0-9]+)"),
        ):
            matches = sorted(set(re.findall(pattern, text)))
            if matches:
                # Multiple distinct versions in one file must fail (never silently keep only the last).
                versions[f"{source.relative_to(repo)} ({label})"] = (
                    matches[0] if len(matches) == 1 else ",".join(matches)
                )

    return versions


def _auxiliary_release_errors(repo: Path, version: str) -> list[str]:
    """Check release metadata not counted among the 73 source markers.

    Covers brand logos, npm/Cargo workspace locks and uv.lock workspace members so a
    release cannot pass with stale lock metadata or a logo badge still showing the old
    version.
    """

    errors: list[str] = []
    for relative in (
        "assets/branding/logo.svg",
        "frontend/web/public/branding/logo.svg",
        "frontend/admin/public/logo.svg",
    ):
        path = repo / relative
        if not path.is_file():
            errors.append(f"{relative} is missing")
            continue
        matches = sorted(
            set(re.findall(r"VERSION\s+([0-9]+\.[0-9]+\.[0-9]+)", path.read_text(encoding="utf-8")))
        )
        if matches != [version]:
            errors.append(f"{relative} version badge: expected {version}, found {matches}")

    for relative in (
        "desktop/tauri/package-lock.json",
        "e2e/package-lock.json",
        "mobile/capacitor/package-lock.json",
    ):
        path = repo / relative
        if not path.is_file():
            errors.append(f"{relative} is missing")
            continue
        data = _read_json(path)
        top = data.get("version")
        if str(top) != version:
            errors.append(f"{relative}: expected {version}, found {top}")
        packages = data.get("packages")
        root = packages.get("") if isinstance(packages, dict) else None
        if isinstance(root, dict) and str(root.get("version")) != version:
            errors.append(f"{relative} packages[''].version: expected {version}, found {root.get('version')}")

    cargo_lock = repo / "desktop" / "tauri" / "src-tauri" / "Cargo.lock"
    if not cargo_lock.is_file():
        errors.append("desktop/tauri/src-tauri/Cargo.lock is missing")
    else:
        packages = tomllib.loads(cargo_lock.read_text(encoding="utf-8")).get("package", [])
        matches = [pkg for pkg in packages if isinstance(pkg, dict) and pkg.get("name") == "solune-desktop"]
        if len(matches) != 1:
            errors.append(f"Cargo.lock solune-desktop package count: expected 1, found {len(matches)}")
        elif str(matches[0].get("version")) != version:
            errors.append(
                f"Cargo.lock solune-desktop version: expected {version}, found {matches[0].get('version')}"
            )

    uv_lock = repo / "uv.lock"
    if not uv_lock.is_file():
        errors.append("uv.lock is missing")
    else:
        data = tomllib.loads(uv_lock.read_text(encoding="utf-8"))
        members = (data.get("manifest") or {}).get("members") or []
        versions = {
            str(pkg.get("name")): str(pkg.get("version"))
            for pkg in data.get("package", [])
            if isinstance(pkg, dict)
        }
        if not members:
            errors.append("uv.lock manifest.members is empty")
        for member in members:
            if versions.get(str(member)) != version:
                errors.append(
                    f"uv.lock workspace member {member}: expected {version}, found {versions.get(str(member))}"
                )
    errors.extend(_native_client_errors(repo))
    errors.extend(_installer_errors(repo))
    return errors


def _installer_errors(repo: Path) -> list[str]:
    """Guard the one-line Linux installer's presence, permissions and lifecycle contracts."""

    errors: list[str] = []
    installer = repo / "deploy" / "install.sh"
    if not installer.is_file():
        errors.append("deploy/install.sh is missing")
        return errors
    if not installer.stat().st_mode & 0o111:
        errors.append("deploy/install.sh must be executable")
    text = installer.read_text(encoding="utf-8")
    for expected in (
        "set -Eeuo pipefail",
        "https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh | sudo bash",
        "https://get.docker.com",
        "install_docker_from_distro",
        "install_compose_binary",
        "docker compose version",
        "docker info",
        "systemctl enable --now docker",
        "no-new-privileges:true",
        "/media:ro",
        "compose.override.yaml",
        "SOLUNE_ADMIN_USERNAME",
        "SOLUNE_ADMIN_PASSWORD",
        "/app/.venv/bin/solune create-admin",
        "wait_for_health",
        "chmod 600",
        "curl -fsSL ${SCRIPT_URL} | sudo bash",
        "--mode",
        "--source",
        "--index-url",
        "https://astral.sh/uv/install.sh",
        "python install --no-bin 3.13",
        "solune==${VERSION}",
        "releases/download/v${VERSION}",
        "SHA256SUMS.txt",
        "systemctl daemon-reload",
        "ProtectSystem=strict",
        "ReadWritePaths=${DATA_DIR}",
        "EnvironmentFile=${APP_ENV}",
    ):
        if expected not in text:
            errors.append(f"deploy/install.sh is missing installer contract: {expected}")
    if "rm -rf /opt/solune" in text or 'rm -rf "$INSTALL_DIR"' in text:
        errors.append("deploy/install.sh must never recursively delete the install directory")
    return errors


def _native_client_errors(repo: Path) -> list[str]:
    """Guard desktop/mobile shell packaging and security invariants that regress silently."""

    errors: list[str] = []
    index_html = repo / "frontend" / "web" / "index.html"
    if not index_html.is_file():
        errors.append("frontend/web/index.html is missing")
    else:
        text = index_html.read_text(encoding="utf-8")
        for expected in (
            'href="%BASE_URL%manifest.webmanifest"',
            'href="%BASE_URL%branding/favicon.svg"',
            'href="%BASE_URL%branding/icon-192.png"',
        ):
            if expected not in text:
                errors.append(f"frontend/web/index.html must reference assets via BASE_URL ({expected})")

    capability = repo / "desktop" / "tauri" / "src-tauri" / "capabilities" / "default.json"
    if not capability.is_file():
        errors.append("desktop Tauri default capability is missing")
    else:
        try:
            data = _read_json(capability)
            permissions = data.get("permissions")
            if permissions != ["core:default"]:
                errors.append(
                    f"desktop Tauri capability permissions: expected ['core:default'], found {permissions}"
                )
            if data.get("remote"):
                errors.append("desktop Tauri capability must not grant IPC access to remote origins")
        except ValueError as error:
            errors.append(f"desktop Tauri capability is invalid JSON: {error}")

    tauri_conf = repo / "desktop" / "tauri" / "src-tauri" / "tauri.conf.json"
    if not tauri_conf.is_file():
        errors.append("desktop/tauri/src-tauri/tauri.conf.json is missing")
    else:
        try:
            data = _read_json(tauri_conf)
            csp = str((data.get("app") or {}).get("security", {}).get("csp") or "")
            directives: dict[str, list[str]] = {}
            for part in csp.split(";"):
                tokens = part.strip().split()
                if tokens:
                    directives[tokens[0].lower()] = tokens[1:]
            if directives.get("default-src") != ["'self'"] or directives.get("script-src") != ["'self'"]:
                errors.append("desktop Tauri CSP must keep default-src and script-src restricted to 'self'")
        except ValueError as error:
            errors.append(f"desktop/tauri/src-tauri/tauri.conf.json is invalid JSON: {error}")

    plist = repo / "mobile" / "capacitor" / "ios" / "App" / "App" / "Info.plist"
    if not plist.is_file():
        errors.append("iOS Info.plist is missing")
    else:
        text = plist.read_text(encoding="utf-8")
        if not re.search(
            r"<key>UIBackgroundModes</key>\s*<array>(?:(?!</array>).)*<string>audio</string>",
            text,
            re.S,
        ):
            errors.append("iOS Info.plist must keep the background audio declaration")
        if not re.search(r"<key>ITSAppUsesNonExemptEncryption</key>\s*<false\s*/>", text):
            errors.append("iOS Info.plist must declare ITSAppUsesNonExemptEncryption as false")

    manifest = repo / "frontend" / "web" / "public" / "manifest.webmanifest"
    if not manifest.is_file():
        errors.append("frontend/web/public/manifest.webmanifest is missing")
    else:
        try:
            data = _read_json(manifest)
            if data.get("display") != "standalone":
                errors.append("web manifest display must stay standalone")
            if not data.get("icons"):
                errors.append("web manifest icons must not be empty")
        except ValueError as error:
            errors.append(f"web manifest is invalid JSON: {error}")
    return errors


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
    if not compose.is_file():
        errors.append("deploy/compose.yaml is missing")
    else:
        text = compose.read_text(encoding="utf-8")
        if re.search(rf"ghcr\.io/thzxxart/solune:{re.escape(version)}(?![0-9A-Za-z._-])", text) is None:
            errors.append(f"deploy/compose.yaml does not reference ghcr.io/thzxxart/solune:{version}")

    capacitor_config = repo / "mobile" / "capacitor" / "capacitor.config.ts"
    if capacitor_config.is_file():
        capacitor_text = capacitor_config.read_text(encoding="utf-8")
        for platform in ("Android", "iOS"):
            found = sorted(
                set(re.findall(rf"SoluneMobile/([0-9]+\.[0-9]+\.[0-9]+) {platform}", capacitor_text))
            )
            if found != [version]:
                errors.append(
                    f"mobile/capacitor/capacitor.config.ts {platform} UA: expected {version}, found {found}"
                )

    errors.extend(_auxiliary_release_errors(repo, version))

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
    parser.add_argument("--tag", help="release tag, e.g. v0.1.9")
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
