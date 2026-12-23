"""Release metadata, launch workflow and asset packaging invariants."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _run_script(script: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(REPO / "scripts" / script), *args],
        cwd=REPO,
        capture_output=True,
        text=True,
    )


def test_release_versions_are_consistent():
    result = _run_script("verify_release.py")
    assert result.returncode == 0, result.stderr
    assert "verified across" in result.stdout
    assert result.stdout.strip().splitlines()[-1].startswith("release version 0.1.0 verified")

    tag_result = _run_script("verify_release.py", "--tag", "v0.1.0")
    assert tag_result.returncode == 0, tag_result.stderr
    print_result = _run_script("verify_release.py", "--print-version")
    assert print_result.returncode == 0 and print_result.stdout.strip() == "0.1.0"


def test_release_version_mismatch_and_bad_tag_are_rejected():
    mismatch = _run_script("verify_release.py", "--version", "9.9.9")
    assert mismatch.returncode != 0
    assert "does not match source version" in mismatch.stderr

    bad_tag = _run_script("verify_release.py", "--tag", "v9.9.9")
    assert bad_tag.returncode != 0
    assert "does not match release version" in bad_tag.stderr

    malformed_tag = _run_script("verify_release.py", "--tag", "release-0.1.0")
    assert malformed_tag.returncode != 0
    assert "not a valid" in malformed_tag.stderr


def test_release_workflow_and_installer_inputs_are_present():
    release_workflow = (REPO / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    for required in (
        "tags:",
        "pypa/gh-action-pypi-publish",
        "docker/build-push-action",
        "ghcr.io/thzxxart/solune",
        "desktop/tauri/src-tauri/target/release/bundle/deb/*.deb",
        "desktop/tauri/src-tauri/target/release/bundle/nsis/*.exe",
        "desktop/tauri/src-tauri/target/universal-apple-darwin/release/bundle/dmg/*.dmg",
        "app-release.apk",
        "app-release.aab",
        "apksigner",
        "jarsigner",
        "jar verified.",
        "ios.ipa",
        "gh release create",
        "release-notes.md",
        "--require-ios",
        "scripts/assemble_release_assets.py",
    ):
        assert required in release_workflow, required

    android_gradle = (REPO / "mobile" / "capacitor" / "android" / "app" / "build.gradle").read_text(
        encoding="utf-8"
    )
    assert "signingConfigs" in android_gradle and "ANDROID_KEYSTORE_FILE" in android_gradle
    assert "preReleaseBuild" in android_gradle and "GradleException" in android_gradle
    dockerfile = (REPO / "deploy" / "Dockerfile").read_text(encoding="utf-8")
    assert "USER solune" in dockerfile and "org.opencontainers.image.source" in dockerfile
    backend_pyproject = (REPO / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    assert (
        "official = [" in backend_pyproject and 'artifacts = ["src/solune/_static/**"]' in backend_pyproject
    )


def _write_fake_assets(input_dir: Path, version: str) -> list[str]:
    names = [
        *(f"solune_pkg_{index}-{version}-py3-none-any.whl" for index in range(23)),
        *(f"solune_pkg_{index}-{version}.tar.gz" for index in range(23)),
        f"Solune_{version}_amd64.deb",
        f"Solune-{version}-1.x86_64.rpm",
        f"Solune_{version}_amd64.AppImage",
        f"Solune_{version}_x64-setup.exe",
        f"Solune_{version}_x64_en-US.msi",
        f"Solune_{version}_universal.dmg",
        f"Solune-{version}-android.apk",
        f"Solune-{version}-android.aab",
        f"Solune-{version}-ios.ipa",
    ]
    for index, name in enumerate(names):
        target = input_dir / ("sub" if index % 2 else "other") / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(f"asset-{index}".encode())
    return names


def test_release_asset_assembly_validates_and_checksums(tmp_path: Path):
    input_dir = tmp_path / "dist"
    output_dir = tmp_path / "release"
    names = _write_fake_assets(input_dir, "0.1.0")

    result = _run_script(
        "assemble_release_assets.py",
        "--input",
        str(input_dir),
        "--output",
        str(output_dir),
        "--version",
        "0.1.0",
        "--require-ios",
    )
    assert result.returncode == 0, result.stderr
    checksums = (output_dir / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
    assert len(checksums) == len(names)
    assert any(line.endswith("  Solune-0.1.0-ios.ipa") for line in checksums)

    missing_ios = tmp_path / "missing-ios"
    for path in input_dir.rglob("*"):
        if path.is_file() and not path.name.endswith("-ios.ipa"):
            target = missing_ios / path.parent.name / path.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(path.read_bytes())
    strict = _run_script(
        "assemble_release_assets.py",
        "--input",
        str(missing_ios),
        "--output",
        str(tmp_path / "strict-out"),
        "--version",
        "0.1.0",
        "--require-ios",
    )
    assert strict.returncode != 0 and "iOS IPA" in strict.stderr
    relaxed = _run_script(
        "assemble_release_assets.py",
        "--input",
        str(missing_ios),
        "--output",
        str(tmp_path / "relaxed-out"),
        "--version",
        "0.1.0",
    )
    assert relaxed.returncode == 0, relaxed.stderr
