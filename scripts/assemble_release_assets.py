#!/usr/bin/env python3
"""Collect release artifacts from downloaded CI artifacts, verify completeness and write checksums."""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path

REQUIRED_PATTERNS: dict[str, str] = {
    "Python wheels": "*.whl",
    "Python sdists": "*.tar.gz",
    "Linux .deb": "*.deb",
    "Linux .rpm": "*.rpm",
    "Linux AppImage": "*.AppImage",
    "Windows NSIS": "*.exe",
    "Windows MSI": "*.msi",
    "macOS DMG": "*.dmg",
    "Android APK": "*-android.apk",
    "Android AAB": "*-android.aab",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def assemble(input_dir: Path, output_dir: Path, version: str, *, require_ios: bool) -> list[str]:
    errors: list[str] = []
    files = sorted(path for path in input_dir.rglob("*") if path.is_file())
    if not files:
        return [f"no files found under {input_dir}"]

    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True)

    seen: dict[str, Path] = {}
    for source in files:
        name = source.name
        if name.startswith(".") or name == "SHA256SUMS.txt":
            continue
        if name in seen:
            errors.append(f"duplicate artifact filename {name!r}: {seen[name]} and {source}")
            continue
        seen[name] = source
        shutil.copy2(source, output_dir / name)

    for label, pattern in REQUIRED_PATTERNS.items():
        matches = sorted(output_dir.glob(pattern))
        if not matches:
            errors.append(f"missing {label} matching {pattern}")
            continue
        if pattern.startswith("*.") and not pattern.endswith((".whl", ".tar.gz")):
            for item in matches:
                if version not in item.name:
                    errors.append(f"{item.name} does not contain release version {version}")
        if label == "Python wheels":
            for item in matches:
                if version not in item.name:
                    errors.append(f"{item.name} does not contain release version {version}")
            if len(matches) != 23:
                errors.append(f"expected 23 Python wheels, found {len(matches)}")
        if label == "Python sdists":
            for item in matches:
                if version not in item.name:
                    errors.append(f"{item.name} does not contain release version {version}")
            if len(matches) != 23:
                errors.append(f"expected 23 Python sdists, found {len(matches)}")

    ios_matches = sorted(output_dir.glob("*-ios.ipa"))
    if not ios_matches:
        message = "missing iOS IPA matching *-ios.ipa"
        if require_ios:
            errors.append(message)
        else:
            print(f"info: {message} (allowed in signed dry-run without Apple credentials)")
    elif not any(version in item.name for item in ios_matches):
        errors.append(f"iOS IPA does not contain release version {version}")

    checksums = output_dir / "SHA256SUMS.txt"
    lines = [f"{_sha256(path)}  {path.name}" for path in sorted(output_dir.iterdir()) if path.is_file()]
    checksums.write_text("\n".join(lines) + "\n", encoding="utf-8")

    total = sum(path.stat().st_size for path in output_dir.iterdir() if path.is_file())
    print(f"assembled {len(seen)} artifacts ({total / (1024 * 1024):.1f} MiB) + SHA256SUMS.txt")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--require-ios", action="store_true")
    args = parser.parse_args(argv)
    errors = assemble(args.input, args.output, args.version, require_ios=args.require_ios)
    if errors:
        for error in errors:
            print(f"release asset check failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
