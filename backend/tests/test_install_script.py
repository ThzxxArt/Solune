"""Tests for the one-line Linux installer (``deploy/install.sh``)."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "deploy" / "install.sh"
INSTALL_URL = "https://raw.githubusercontent.com/ThzxxArt/Solune/main/deploy/install.sh"


def _run(args: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    base_env = {key: value for key, value in os.environ.items() if not key.startswith("SOLUNE_")}
    full_env = {**base_env, **(env or {})}
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        cwd=ROOT,
        env=full_env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_install_script_is_executable_valid_bash_and_has_help():
    assert os.access(SCRIPT, os.X_OK)
    assert stat.S_IMODE(SCRIPT.stat().st_mode) & 0o111
    syntax = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True)
    assert syntax.returncode == 0, syntax.stderr

    help_result = _run(["--help"])
    assert help_result.returncode == 0, help_result.stderr
    output = help_result.stdout
    assert INSTALL_URL in output
    assert "sudo bash" in output
    for option in (
        "--dir",
        "--port",
        "--version",
        "--image",
        "--data-dir",
        "--media-dir",
        "--site-name",
        "--reconfigure",
        "--uninstall",
        "--dry-run",
    ):
        assert option in output, option
    assert "SOLUNE_ADMIN_USERNAME" in output and "SOLUNE_ADMIN_PASSWORD" in output


def test_installer_dry_run_generates_complete_configuration(tmp_path: Path):
    install_dir = tmp_path / "stack"
    data_dir = tmp_path / "custom-data"
    media_dir = tmp_path / "custom-media"
    result = _run(
        [
            "--dry-run",
            "--dir",
            str(install_dir),
            "--port",
            "18080",
            "--data-dir",
            str(data_dir),
            "--media-dir",
            str(media_dir),
            "--site-name",
            "测试 站点",
            "--version",
            "0.1.13",
        ],
        env={
            "SOLUNE_ALLOW_REGISTRATION": "true",
            "SOLUNE_BASE_PATH": "/solune",
            "SOLUNE_SECRET_KEY": "test-secret",
            "SOLUNE_ADMIN_USERNAME": "admin",
            "SOLUNE_ADMIN_PASSWORD": "password-123",
            "SOLUNE_WAIT_SECONDS": "15",
        },
    )
    assert result.returncode == 0, result.stderr
    assert "dry-run" in result.stdout
    assert data_dir.is_dir() and media_dir.is_dir()

    compose = (install_dir / "compose.yaml").read_text(encoding="utf-8")
    for needle in (
        "image: ${SOLUNE_IMAGE:-ghcr.io/thzxxart/solune:latest}",
        "container_name: solune",
        "restart: unless-stopped",
        "no-new-privileges:true",
        '"${SOLUNE_PORT:-8000}:8000"',
        '"${SOLUNE_DATA_DIR:-/opt/solune/data}:/data"',
        '"${SOLUNE_MEDIA_DIR:-/opt/solune/media}:/media:ro"',
        "env_file:",
        "app.env",
        'max-size: "10m"',
        "compose.override.yaml",
    ):
        assert needle in compose, needle

    host_env = (install_dir / ".env").read_text(encoding="utf-8")
    assert "SOLUNE_IMAGE=ghcr.io/thzxxart/solune:0.1.13" in host_env
    assert "SOLUNE_PORT=18080" in host_env
    assert f"SOLUNE_DATA_DIR={data_dir}" in host_env
    assert f"SOLUNE_MEDIA_DIR={media_dir}" in host_env
    assert stat.S_IMODE((install_dir / ".env").stat().st_mode) == 0o600

    app_env = (install_dir / "app.env").read_text(encoding="utf-8")
    assert "SOLUNE_SITE_NAME=测试 站点" in app_env
    assert "SOLUNE_ALLOW_REGISTRATION=true" in app_env
    assert "SOLUNE_BASE_PATH=/solune" in app_env
    assert "SOLUNE_SECRET_KEY=test-secret" in app_env
    assert "SOLUNE_HWACCEL=auto" in app_env
    assert "SOLUNE_TRANSCODE_MAX_CONCURRENT=2" in app_env
    assert "SOLUNE_CAST_ENABLED=true" in app_env
    assert "SOLUNE_ADMIN_" not in app_env
    assert "SOLUNE_WAIT_SECONDS" not in app_env
    assert stat.S_IMODE((install_dir / "app.env").stat().st_mode) == 0o600


def test_installer_upgrade_preserves_app_env_and_reconfigure_regenerates(tmp_path: Path):
    install_dir = tmp_path / "stack"
    first = _run(["--dry-run", "--dir", str(install_dir), "--port", "18080", "--version", "0.1.12"])
    assert first.returncode == 0, first.stderr
    assert "SOLUNE_IMAGE=ghcr.io/thzxxart/solune:0.1.12" in (install_dir / ".env").read_text(encoding="utf-8")

    app_env = install_dir / "app.env"
    app_env.write_text(
        app_env.read_text(encoding="utf-8").replace("SOLUNE_SITE_NAME=拾光", "SOLUNE_SITE_NAME=手工修改"),
        encoding="utf-8",
    )

    # Re-running without --port keeps existing host settings and upgrades the image tag.
    second = _run(["--dry-run", "--dir", str(install_dir), "--version", "0.1.13"])
    assert second.returncode == 0, second.stderr
    assert "SOLUNE_IMAGE=ghcr.io/thzxxart/solune:0.1.13" in (install_dir / ".env").read_text(encoding="utf-8")
    assert "SOLUNE_PORT=18080" in (install_dir / ".env").read_text(encoding="utf-8")
    assert "SOLUNE_SITE_NAME=手工修改" in app_env.read_text(encoding="utf-8")
    assert "保留现有应用配置" in second.stdout

    # Explicit overrides update host values; --reconfigure regenerates app.env.
    third = _run(
        [
            "--dry-run",
            "--dir",
            str(install_dir),
            "--port",
            "18081",
            "--image",
            "registry.example/solune:custom",
            "--site-name",
            "新站点",
            "--reconfigure",
        ]
    )
    assert third.returncode == 0, third.stderr
    host_env = (install_dir / ".env").read_text(encoding="utf-8")
    assert "SOLUNE_IMAGE=registry.example/solune:custom" in host_env
    assert "SOLUNE_PORT=18081" in host_env
    regenerated = app_env.read_text(encoding="utf-8")
    assert "SOLUNE_SITE_NAME=新站点" in regenerated
    assert "手工修改" not in regenerated


def test_installer_validates_inputs_before_writing(tmp_path: Path):
    cases = [
        (["--dry-run", "--port", "0"], "端口必须"),
        (["--dry-run", "--port", "65536"], "端口必须"),
        (["--dry-run", "--port", "abc"], "端口必须"),
        (["--dry-run", "--port", "99999999999999999999"], "端口必须"),
        (["--dry-run", "--dir", "relative/path"], "绝对路径"),
        (["--dry-run", "--dir", "/"], "根目录"),
        (["--dry-run", "--data-dir", "relative"], "绝对路径"),
        (["--dry-run", "--media-dir", "/"], "根目录"),
        (["--dry-run", "--data-dir", "/tmp/same", "--media-dir", "/tmp/same"], "不能相同"),
        (["--dry-run", "--image", "bad image"], "镜像地址不合法"),
        (["--dry-run", "--image", "bad;image"], "镜像地址不合法"),
        (["--dry-run", "--site-name", "bad\nname"], "换行符"),
        (["--dry-run", "--unknown"], "未知参数"),
    ]
    for args, message in cases:
        result = _run(args)
        assert result.returncode != 0, args
        assert message in result.stderr, (args, result.stderr)
    assert not (tmp_path / "install").exists()

    bad_wait = _run(["--dry-run", "--dir", str(tmp_path / "wait")], env={"SOLUNE_WAIT_SECONDS": "99999"})
    assert bad_wait.returncode != 0
    assert "SOLUNE_WAIT_SECONDS" in bad_wait.stderr


def test_installer_uninstall_dry_run_keeps_configuration_and_reports_paths(tmp_path: Path):
    install_dir = tmp_path / "stack"
    generated = _run(["--dry-run", "--dir", str(install_dir), "--port", "18082"])
    assert generated.returncode == 0, generated.stderr
    assert (install_dir / "compose.yaml").is_file()
    assert (install_dir / ".env").is_file()
    assert (install_dir / "app.env").is_file()

    result = _run(["--uninstall", "--dry-run", "--dir", str(install_dir)])
    assert result.returncode == 0, result.stderr
    assert "将停止并移除容器 solune" in result.stdout
    assert str(install_dir / "data") in result.stdout
    assert str(install_dir / "media") in result.stdout
    # Dry-run uninstall never deletes files.
    assert (install_dir / "compose.yaml").is_file()
    assert (install_dir / ".env").is_file()
    assert (install_dir / "app.env").is_file()

    custom = _run(
        [
            "--uninstall",
            "--dry-run",
            "--dir",
            str(install_dir),
            "--data-dir",
            str(tmp_path / "custom-data"),
            "--media-dir",
            str(tmp_path / "custom-media"),
        ]
    )
    assert custom.returncode == 0, custom.stderr
    assert str(tmp_path / "custom-data") in custom.stdout
    assert str(tmp_path / "custom-media") in custom.stdout


def test_installer_contains_safe_bootstrap_and_lifecycle_contracts():
    text = SCRIPT.read_text(encoding="utf-8")
    for needle in (
        "set -Eeuo pipefail",
        "https://get.docker.com",
        "install_docker_from_distro",
        "install_compose_binary",
        "docker compose version",
        "docker info",
        "systemctl enable --now docker",
        "service docker start",
        "no-new-privileges:true",
        "/media:ro",
        "compose.override.yaml",
        "SOLUNE_ADMIN_USERNAME",
        "SOLUNE_ADMIN_PASSWORD",
        "/app/.venv/bin/solune create-admin",
        "wait_for_health",
        '"status"[[:space:]]*:[[:space:]]*"ok"',
        "chmod 600",
        "chmod +x",
        "curl -fsSL ${SCRIPT_URL} | sudo bash",
    ):
        assert needle in text, needle
    assert "rm -rf /opt/solune" not in text
    assert "curl -fsSL" in text
