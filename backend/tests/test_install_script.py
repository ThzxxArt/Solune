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
            "0.1.14",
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
    assert "SOLUNE_MODE=docker" in host_env
    assert "SOLUNE_IMAGE=ghcr.io/thzxxart/solune:0.1.14" in host_env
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
    second = _run(["--dry-run", "--dir", str(install_dir), "--version", "0.1.14"])
    assert second.returncode == 0, second.stderr
    assert "SOLUNE_IMAGE=ghcr.io/thzxxart/solune:0.1.14" in (install_dir / ".env").read_text(encoding="utf-8")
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


def test_installer_systemd_dry_run_generates_unit_and_host_config(tmp_path: Path):
    install_dir = tmp_path / "stack"
    data_dir = tmp_path / "custom-data"
    media_dir = tmp_path / "custom-media"
    result = _run(
        [
            "--mode",
            "systemd",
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
            "0.1.14",
            "--source",
            "release",
            "--index-url",
            "https://pypi.tuna.tsinghua.edu.cn/simple",
        ]
    )
    assert result.returncode == 0, result.stderr
    assert "systemd" in result.stdout and "dry-run" in result.stdout
    assert str(install_dir / "solune.service") in result.stdout
    assert not (install_dir / "compose.yaml").exists()

    host_env = (install_dir / ".env").read_text(encoding="utf-8")
    for line in (
        "SOLUNE_MODE=systemd",
        "SOLUNE_SOURCE=release",
        "SOLUNE_VERSION=0.1.14",
        "SOLUNE_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple",
        "SOLUNE_PORT=18080",
        f"SOLUNE_DATA_DIR={data_dir}",
        f"SOLUNE_MEDIA_DIR={media_dir}",
    ):
        assert line in host_env, line
    assert stat.S_IMODE((install_dir / ".env").stat().st_mode) == 0o600

    app_env = (install_dir / "app.env").read_text(encoding="utf-8")
    assert "SOLUNE_SITE_NAME=测试 站点" in app_env
    assert "systemctl restart solune" in app_env
    assert "SOLUNE_MODE" not in app_env
    assert "SOLUNE_SOURCE" not in app_env
    assert "SOLUNE_INDEX_URL" not in app_env
    assert "SOLUNE_ADMIN_" not in app_env
    assert stat.S_IMODE((install_dir / "app.env").stat().st_mode) == 0o600

    unit_path = install_dir / "solune.service"
    unit = unit_path.read_text(encoding="utf-8")
    for needle in (
        "[Unit]",
        "After=network-online.target",
        "User=solune",
        "Group=solune",
        f"WorkingDirectory={data_dir}",
        f"EnvironmentFile={install_dir}/app.env",
        f"Environment=SOLUNE_DATA_DIR={data_dir}",
        f"ExecStart={install_dir}/venv/bin/solune serve --host 0.0.0.0 --port 18080 --data-dir {data_dir}",
        "Restart=on-failure",
        "NoNewPrivileges=true",
        "PrivateTmp=true",
        "ProtectSystem=strict",
        f"ReadWritePaths={data_dir}",
        "WantedBy=multi-user.target",
    ):
        assert needle in unit, needle
    assert stat.S_IMODE(unit_path.stat().st_mode) == 0o644


def test_installer_systemd_validates_inputs_and_mode_conflicts(tmp_path: Path):
    base = tmp_path / "stack"
    cases = [
        (["--mode", "systemd", "--dry-run", "--port", "80"], "1024-65535"),
        (["--mode", "systemd", "--dry-run", "--image", "ghcr.io/x/y:1"], "--image 仅适用于 Docker"),
        (["--mode", "docker", "--dry-run", "--source", "release"], "--source 仅适用于 systemd"),
        (
            ["--mode", "docker", "--dry-run", "--index-url", "https://pypi.example/simple"],
            "--index-url 仅适用于 systemd",
        ),
        (["--mode", "bad", "--dry-run"], "不支持的安装模式"),
        (["--mode", "systemd", "--dry-run", "--source", "bad"], "不支持的安装来源"),
        (["--mode", "systemd", "--dry-run", "--version", "latest-bad"], "版本号不合法"),
        (["--mode", "systemd", "--dry-run", "--index-url", "ftp://mirror"], "索引地址不合法"),
        (["--mode", "systemd", "--dry-run", "--data-dir", "/tmp/bad data"], "空白字符"),
    ]
    for args, message in cases:
        result = _run([*args, "--dir", str(base)])
        assert result.returncode != 0, args
        assert message in result.stderr, (args, result.stderr)

    # Existing installations keep their mode unless uninstalled first.
    docker_dir = tmp_path / "docker-stack"
    assert _run(["--dry-run", "--dir", str(docker_dir), "--port", "18080"]).returncode == 0
    conflict = _run(["--mode", "systemd", "--dry-run", "--dir", str(docker_dir), "--port", "18080"])
    assert conflict.returncode != 0
    assert "不能直接切换为 systemd" in conflict.stderr

    systemd_dir = tmp_path / "systemd-stack"
    generated = _run(
        [
            "--mode",
            "systemd",
            "--dry-run",
            "--dir",
            str(systemd_dir),
            "--port",
            "18080",
            "--version",
            "0.1.14",
        ]
    )
    assert generated.returncode == 0, generated.stderr
    assert "SOLUNE_MODE=systemd" in (systemd_dir / ".env").read_text(encoding="utf-8")
    assert (systemd_dir / "solune.service").is_file()

    # Re-running without --mode detects the existing systemd install.
    rerun = _run(["--dry-run", "--dir", str(systemd_dir), "--port", "18080"])
    assert rerun.returncode == 0, rerun.stderr
    assert "SOLUNE_MODE=systemd" in (systemd_dir / ".env").read_text(encoding="utf-8")
    assert (systemd_dir / "solune.service").is_file()

    reverse = _run(["--mode", "docker", "--dry-run", "--dir", str(systemd_dir), "--port", "18080"])
    assert reverse.returncode != 0
    assert "不能直接切换为 docker" in reverse.stderr


def test_installer_systemd_uninstall_dry_run_reports_service_and_runtime_paths(tmp_path: Path):
    install_dir = tmp_path / "stack"
    generated = _run(
        [
            "--mode",
            "systemd",
            "--dry-run",
            "--dir",
            str(install_dir),
            "--port",
            "18080",
            "--version",
            "0.1.14",
        ]
    )
    assert generated.returncode == 0, generated.stderr

    result = _run(["--mode", "systemd", "--uninstall", "--dry-run", "--dir", str(install_dir)])
    assert result.returncode == 0, result.stderr
    assert "solune.service" in result.stdout
    assert "/etc/systemd/system/solune.service" in result.stdout
    assert str(install_dir / "venv") in result.stdout
    assert str(install_dir / "python") in result.stdout
    assert str(install_dir / "data") in result.stdout
    assert str(install_dir / "media") in result.stdout
    assert (install_dir / "solune.service").is_file()
    assert (install_dir / "app.env").is_file()

    # Without --mode the existing systemd installation is detected.
    detected = _run(["--uninstall", "--dry-run", "--dir", str(install_dir)])
    assert detected.returncode == 0, detected.stderr
    assert "/etc/systemd/system/solune.service" in detected.stdout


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
        "--mode",
        "--source",
        "--index-url",
        "https://astral.sh/uv/install.sh",
        'UV_PYTHON_INSTALL_DIR="$PYTHON_DIR"',
        "python install --no-bin 3.13",
        "venv --clear --python 3.13 --python-preference only-managed",
        "solune==${VERSION}",
        "releases/download/v${VERSION}",
        "SHA256SUMS.txt",
        "systemctl daemon-reload",
        'systemctl enable "${SERVICE_NAME}.service"',
        "ProtectSystem=strict",
        "ReadWritePaths=${DATA_DIR}",
        "EnvironmentFile=${APP_ENV}",
    ):
        assert needle in text, needle
    assert "rm -rf /opt/solune" not in text
    assert 'rm -rf "$INSTALL_DIR"' not in text
    assert "curl -fsSL" in text
