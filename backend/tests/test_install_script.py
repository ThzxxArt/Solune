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
            "0.1.22",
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
    assert "SOLUNE_IMAGE=ghcr.io/thzxxart/solune:0.1.22" in host_env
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
    second = _run(["--dry-run", "--dir", str(install_dir), "--version", "0.1.22"])
    assert second.returncode == 0, second.stderr
    assert "SOLUNE_IMAGE=ghcr.io/thzxxart/solune:0.1.22" in (install_dir / ".env").read_text(encoding="utf-8")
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
            "0.1.22",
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
        "SOLUNE_VERSION=0.1.22",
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
            "0.1.22",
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
            "0.1.22",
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
        "--password-stdin",
        "--proto '=https'",
        "pacman -Syu",
        "reset-failed",
        "runuser -u",
        "SOLUNE_DB_URL",
        "SOLUNE_INSTALL_DIR",
        "SOLUNE_DRY_RUN",
        "SOLUNE_INSTALL_SCRIPT_URL",
        "file_is_managed",
        "mktemp",
        "chmod 644",
    ):
        assert needle in text, needle
    assert "rm -rf /opt/solune" not in text
    assert 'rm -rf "$INSTALL_DIR"' not in text
    assert "curl -fsSL" in text


def _write_exec(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


def _clean_env(extra: dict[str, str]) -> dict[str, str]:
    base_env = {key: value for key, value in os.environ.items() if not key.startswith("SOLUNE_")}
    return {**base_env, **extra}


def _install_functions(tmp_path: Path) -> Path:
    text = SCRIPT.read_text(encoding="utf-8")
    marker = '\nmain "$@"'
    index = text.rfind(marker)
    assert index != -1
    target = tmp_path / "install-functions.sh"
    target.write_text(text[:index] + "\n", encoding="utf-8")
    return target


def test_installer_path_validation_systemd_chars_and_env_injection(tmp_path: Path):
    cases: list[tuple[list[str], str]] = [
        (["--dry-run", "--dir", f"{tmp_path}/a/../b"], "路径段"),
        (["--dry-run", "--dir", f"{tmp_path}/a/./b"], "路径段"),
        (["--dry-run", "--dir", f"{tmp_path}/a//b"], "路径段"),
        (["--dry-run", "--dir", "/opt"], "安装目录不能是系统目录"),
        (["--dry-run", "--data-dir", "/etc"], "数据目录不能是系统目录"),
        (["--dry-run", "--media-dir", "/var"], "媒体目录不能是系统目录"),
        (
            ["--dry-run", "--dir", str(tmp_path / "stack"), "--data-dir", str(tmp_path / "stack")],
            "数据目录不能是安装目录",
        ),
        (
            [
                "--dry-run",
                "--dir",
                str(tmp_path / "nest" / "stack"),
                "--data-dir",
                str(tmp_path / "nest"),
            ],
            "数据目录不能是安装目录",
        ),
        (
            [
                "--dry-run",
                "--data-dir",
                str(tmp_path / "shared"),
                "--media-dir",
                str(tmp_path / "shared" / "sub"),
            ],
            "数据目录与媒体目录不能相同或互相包含",
        ),
        (
            [
                "--mode",
                "systemd",
                "--dry-run",
                "--dir",
                str(tmp_path / "sys-chars"),
                "--data-dir",
                str(tmp_path / "bad$chars"),
            ],
            "systemd 单元不支持的字符",
        ),
        (
            [
                "--mode",
                "systemd",
                "--dry-run",
                "--dir",
                str(tmp_path / "sys-space"),
                "--data-dir",
                str(tmp_path / "bad dir"),
            ],
            "空白字符",
        ),
    ]
    for args, message in cases:
        result = _run(args)
        assert result.returncode != 0, args
        assert message in result.stderr, (args, result.stderr)
    assert not (tmp_path / "stack").exists()
    assert not (tmp_path / "sys-chars").exists()

    trailing = tmp_path / "trailing"
    result = _run(["--dry-run", "--dir", f"{trailing}/", "--port", "18085"])
    assert result.returncode == 0, result.stderr
    assert (trailing / ".env").is_file()
    assert (trailing / "compose.yaml").is_file()

    env_cases = [
        ({"SOLUNE_BASE_PATH": "/bad path"}, "SOLUNE_BASE_PATH 不能包含空白字符"),
        ({"SOLUNE_CUSTOM_NOTE": "line1\nline2"}, "不能包含换行符"),
        ({"SOLUNE_CUSTOM_NOTE": "bad\\"}, "不能以反斜杠结尾"),
    ]
    for index, (extra, message) in enumerate(env_cases):
        result = _run(["--dry-run", "--dir", str(tmp_path / f"env-bad-{index}")], env=extra)
        assert result.returncode != 0, extra
        assert message in result.stderr, (extra, result.stderr)


def test_installer_managed_markers_legacy_upgrade_and_uninstall_guards(tmp_path: Path):
    stack = tmp_path / "stack"
    stack.mkdir()
    (stack / ".env").write_text("CUSTOM=1\n", encoding="utf-8")
    result = _run(["--dry-run", "--dir", str(stack)])
    assert result.returncode != 0
    assert "未被 Solune 安装器管理" in result.stderr
    assert (stack / ".env").read_text(encoding="utf-8") == "CUSTOM=1\n"

    symlink_stack = tmp_path / "symlink-stack"
    symlink_stack.mkdir()
    outside = tmp_path / "outside.env"
    outside.write_text("outside=1\n", encoding="utf-8")
    (symlink_stack / ".env").symlink_to(outside)
    linked = _run(["--dry-run", "--dir", str(symlink_stack)])
    assert linked.returncode != 0
    assert "符号链接或目录" in linked.stderr
    assert outside.read_text(encoding="utf-8") == "outside=1\n"

    dir_stack = tmp_path / "dir-stack"
    dir_stack.mkdir()
    (dir_stack / "app.env").mkdir()
    directory = _run(["--dry-run", "--dir", str(dir_stack)])
    assert directory.returncode != 0
    assert "符号链接或目录" in directory.stderr

    compose_stack = tmp_path / "compose-stack"
    compose_stack.mkdir()
    (compose_stack / "compose.yaml").write_text("services: {}\n", encoding="utf-8")
    compose_unmanaged = _run(["--dry-run", "--dir", str(compose_stack)])
    assert compose_unmanaged.returncode != 0
    assert "未被 Solune 安装器管理" in compose_unmanaged.stderr
    assert (compose_stack / "compose.yaml").read_text(encoding="utf-8") == "services: {}\n"

    preview_stack = tmp_path / "preview-stack"
    preview_stack.mkdir()
    (preview_stack / "solune.service").write_text("[Unit]\nDescription=custom\n", encoding="utf-8")
    preview_unmanaged = _run(["--mode", "systemd", "--dry-run", "--dir", str(preview_stack)])
    assert preview_unmanaged.returncode != 0
    assert "systemd 单元预览" in preview_unmanaged.stderr

    unmanaged_uninstall = _run(["--uninstall", "--dry-run", "--dir", str(stack)])
    assert unmanaged_uninstall.returncode != 0
    assert "拒绝卸载" in unmanaged_uninstall.stderr
    assert (stack / ".env").is_file()

    empty = tmp_path / "empty-stack"
    empty.mkdir()
    empty_uninstall = _run(["--uninstall", "--dry-run", "--dir", str(empty)])
    assert empty_uninstall.returncode == 0, empty_uninstall.stderr
    assert "未发现由安装器管理的 Solune 安装" in empty_uninstall.stdout

    legacy = tmp_path / "legacy-stack"
    legacy.mkdir()
    (legacy / ".env").write_text(
        "\n".join(
            [
                "# Solune host configuration (managed by install.sh)",
                "SOLUNE_MODE=docker",
                "SOLUNE_IMAGE=registry.example/legacy:1.2",
                "SOLUNE_PORT=18095",
                f"SOLUNE_DATA_DIR={legacy / 'data'}",
                f"SOLUNE_MEDIA_DIR={legacy / 'media'}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    legacy_app_env = legacy / "app.env"
    legacy_app_env.write_text("# Solune application environment\nSOLUNE_SITE_NAME=旧站点\n", encoding="utf-8")
    (legacy / "compose.yaml").write_text("# Managed by Solune install.sh\nservices: {}\n", encoding="utf-8")

    upgrade = _run(["--dry-run", "--dir", str(legacy)])
    assert upgrade.returncode == 0, upgrade.stderr
    host_env = (legacy / ".env").read_text(encoding="utf-8")
    assert "# Solune installer managed file (do not remove this marker)" in host_env
    assert "SOLUNE_IMAGE=registry.example/legacy:1.2" in host_env
    assert "SOLUNE_PORT=18095" in host_env
    assert legacy_app_env.read_text(encoding="utf-8") == (
        "# Solune application environment\nSOLUNE_SITE_NAME=旧站点\n"
    )
    assert "保留现有应用配置" in upgrade.stdout
    assert stat.S_IMODE((legacy / ".env").stat().st_mode) == 0o600
    assert stat.S_IMODE((legacy / "compose.yaml").stat().st_mode) == 0o644
    assert "image: ${SOLUNE_IMAGE:-ghcr.io/thzxxart/solune:latest}" in (legacy / "compose.yaml").read_text(
        encoding="utf-8"
    )

    mismatch = _run(["--mode", "systemd", "--uninstall", "--dry-run", "--dir", str(legacy)])
    assert mismatch.returncode == 0, mismatch.stderr
    assert "卸载时忽略 --mode systemd" in mismatch.stderr
    assert "将停止并移除容器 solune" in mismatch.stdout


def test_installer_env_driven_install_permissions_and_env_filtering(tmp_path: Path):
    install_dir = tmp_path / "env-driven"
    result = _run(
        [],
        env={
            "SOLUNE_INSTALL_DIR": str(install_dir),
            "SOLUNE_DRY_RUN": "1",
            "SOLUNE_PORT": "18097",
            "SOLUNE_SITE_NAME": "环境站点",
            "SOLUNE_CUSTOM_FLAG": "enabled",
            "SOLUNE_ADMIN_USERNAME": "admin",
            "SOLUNE_ADMIN_PASSWORD": "password-123",
            "SOLUNE_INSTALL_SCRIPT_URL": "https://example.test/install.sh",
        },
    )
    assert result.returncode == 0, result.stderr
    assert "dry-run" in result.stdout
    host_env = (install_dir / ".env").read_text(encoding="utf-8")
    app_env = (install_dir / "app.env").read_text(encoding="utf-8")
    compose = (install_dir / "compose.yaml").read_text(encoding="utf-8")
    assert "SOLUNE_PORT=18097" in host_env and "SOLUNE_MODE=docker" in host_env
    assert "SOLUNE_CUSTOM_FLAG=enabled" in app_env
    assert "SOLUNE_SITE_NAME=环境站点" in app_env
    for forbidden in (
        "SOLUNE_ADMIN_USERNAME",
        "SOLUNE_ADMIN_PASSWORD",
        "SOLUNE_DRY_RUN",
        "SOLUNE_INSTALL_SCRIPT_URL",
        "SOLUNE_INSTALL_DIR",
        "SOLUNE_PORT",
        "SOLUNE_MODE",
    ):
        assert forbidden not in app_env, forbidden
    assert stat.S_IMODE((install_dir / ".env").stat().st_mode) == 0o600
    assert stat.S_IMODE((install_dir / "app.env").stat().st_mode) == 0o600
    assert stat.S_IMODE((install_dir / "compose.yaml").stat().st_mode) == 0o644
    assert "# Solune installer managed file (do not remove this marker)" in host_env
    assert "app.env" in compose
    assert not list(install_dir.glob("*.tmp.*"))
    assert not list(install_dir.glob(".env.tmp.*"))


def test_installer_docker_image_upgrade_rules(tmp_path: Path):
    stack = tmp_path / "image-stack"
    first = _run(["--dry-run", "--dir", str(stack), "--version", "0.1.22"])
    assert first.returncode == 0, first.stderr
    assert "SOLUNE_IMAGE=ghcr.io/thzxxart/solune:0.1.22" in (stack / ".env").read_text(encoding="utf-8")

    upgraded = _run(["--dry-run", "--dir", str(stack)])
    assert upgraded.returncode == 0, upgraded.stderr
    assert "SOLUNE_IMAGE=ghcr.io/thzxxart/solune:latest" in (stack / ".env").read_text(encoding="utf-8")

    custom = _run(["--dry-run", "--dir", str(stack), "--image", "registry.example/solune:custom"])
    assert custom.returncode == 0, custom.stderr
    assert "SOLUNE_IMAGE=registry.example/solune:custom" in (stack / ".env").read_text(encoding="utf-8")

    preserved = _run(["--dry-run", "--dir", str(stack)])
    assert preserved.returncode == 0, preserved.stderr
    assert "SOLUNE_IMAGE=registry.example/solune:custom" in (stack / ".env").read_text(encoding="utf-8")

    explicit = _run(["--dry-run", "--dir", str(stack), "--version", "0.1.22"])
    assert explicit.returncode == 0, explicit.stderr
    assert "SOLUNE_IMAGE=ghcr.io/thzxxart/solune:0.1.22" in (stack / ".env").read_text(encoding="utf-8")

    empty_image = _run(["--dry-run", "--dir", str(stack), "--image", ""])
    assert empty_image.returncode != 0
    assert "--image 不能为空" in empty_image.stderr


def test_installer_docker_runtime_passes_override_and_admin_password_via_stdin(tmp_path: Path):
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    docker_stdin = tmp_path / "docker-admin-stdin.txt"
    curl_log = tmp_path / "curl.log"
    _write_exec(
        fake_bin / "id",
        "#!/usr/bin/env bash\necho 0\n",
    )
    _write_exec(
        fake_bin / "chown",
        "#!/usr/bin/env bash\nexit 0\n",
    )
    _write_exec(
        fake_bin / "docker",
        f"""#!/usr/bin/env bash
printf '%s\\n' "$*" >> "{docker_log}"
case " $* " in
  *" run "*) cat > "{docker_stdin}" ;;
esac
exit 0
""",
    )
    _write_exec(
        fake_bin / "curl",
        f"""#!/usr/bin/env bash
printf '%s\\n' "$*" >> "{curl_log}"
if [ -n "${{FAKE_HEALTH_JSON:-}}" ]; then
  printf '%s\\n' "$FAKE_HEALTH_JSON"
else
  printf '%s\\n' '{{"status":"ok","version":"0.1.22"}}'
fi
""",
    )

    stack = tmp_path / "docker-stack"
    stack.mkdir()
    override = stack / "compose.override.yaml"
    override.write_text("services: {}\n", encoding="utf-8")
    data_dir = tmp_path / "docker-data"
    media_dir = tmp_path / "docker-media"
    env = _clean_env(
        {
            "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
            "SOLUNE_ADMIN_USERNAME": "admin",
            "SOLUNE_ADMIN_PASSWORD": "S3cr3t-pass-123",
            "SOLUNE_WAIT_SECONDS": "5",
            "SOLUNE_INSTALL_SCRIPT_URL": "https://example.test/install.sh",
        }
    )
    result = _run(
        [
            "--dir",
            str(stack),
            "--port",
            "18100",
            "--version",
            "0.1.22",
            "--data-dir",
            str(data_dir),
            "--media-dir",
            str(media_dir),
        ],
        env=env,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert "Solune 已安装并启动" in result.stdout
    assert "https://example.test/install.sh" in result.stdout
    assert override.read_text(encoding="utf-8") == "services: {}\n"
    assert "SOLUNE_ADMIN_PASSWORD" not in (stack / "app.env").read_text(encoding="utf-8")
    assert "S3cr3t-pass-123" not in (stack / "app.env").read_text(encoding="utf-8")

    lines = docker_log.read_text(encoding="utf-8").splitlines()
    pull_line = next(line for line in lines if line.endswith(" pull"))
    assert f"--env-file {stack / '.env'}" in pull_line
    assert f"--project-directory {stack}" in pull_line
    assert f"-f {stack / 'compose.yaml'}" in pull_line
    assert f"-f {stack / 'compose.override.yaml'}" in pull_line
    up_line = next(line for line in lines if " up -d --remove-orphans" in line)
    assert f"-f {stack / 'compose.override.yaml'}" in up_line
    admin_line = next(line for line in lines if "create-admin" in line)
    assert (
        "/app/.venv/bin/solune create-admin --username admin --password-stdin --data-dir /data" in admin_line
    )
    assert f"-f {stack / 'compose.override.yaml'}" in admin_line
    assert "S3cr3t-pass-123" not in docker_log.read_text(encoding="utf-8")
    assert docker_stdin.read_text(encoding="utf-8") == "S3cr3t-pass-123"

    mismatch_env = _clean_env(
        {
            **{key: value for key, value in env.items() if not key.startswith("SOLUNE_")},
            "PATH": f"{fake_bin}:{os.environ.get('PATH', '')}",
            "SOLUNE_ADMIN_USERNAME": "admin",
            "SOLUNE_ADMIN_PASSWORD": "S3cr3t-pass-123",
            "SOLUNE_WAIT_SECONDS": "1",
            "FAKE_HEALTH_JSON": '{"status":"ok","version":"9.9.9"}',
        }
    )
    mismatch_stack = tmp_path / "mismatch-stack"
    mismatch = _run(
        [
            "--dir",
            str(mismatch_stack),
            "--port",
            "18101",
            "--version",
            "0.1.22",
            "--data-dir",
            str(tmp_path / "mismatch-data"),
            "--media-dir",
            str(tmp_path / "mismatch-media"),
        ],
        env=mismatch_env,
    )
    assert mismatch.returncode != 0
    assert "未能在预期时间内就绪" in mismatch.stderr
    assert "compose" in docker_log.read_text(encoding="utf-8")


def test_installer_systemd_admin_stdin_and_runuser_db_url_fallback(tmp_path: Path):
    funcs = _install_functions(tmp_path)
    password = "S3cr3t-admin-pass-456"
    app_env = tmp_path / "app.env"
    app_env.write_text(
        "SOLUNE_SITE_NAME=测试\nSOLUNE_DB_URL=sqlite+aiosqlite:////tmp/solune-installer-fallback.db\n",
        encoding="utf-8",
    )

    direct_bin = tmp_path / "direct-bin"
    direct_bin.mkdir()
    direct_log = tmp_path / "systemd-run.args"
    direct_stdin = tmp_path / "systemd-run.stdin"
    runuser_marker = tmp_path / "runuser.called"
    _write_exec(
        direct_bin / "systemd-run",
        """#!/usr/bin/env bash
printf '%s\n' "$*" > "$TEST_HELPER_LOG"
cat > "$TEST_HELPER_STDIN"
exit 0
""",
    )
    _write_exec(
        direct_bin / "runuser",
        """#!/usr/bin/env bash
printf 'called' > "$TEST_RUNUSER_MARKER"
exit 0
""",
    )
    result_file = tmp_path / "direct-result"
    harness = f"""
set -Eeuo pipefail
source "{funcs}"
APP_ENV="$TEST_APP_ENV"
VENV_DIR="$TEST_VENV_DIR"
DATA_DIR="$TEST_DATA_DIR"
SERVICE_USER=solune
SERVICE_GROUP=solune
SOLUNE_ADMIN_USERNAME=admin
SOLUNE_ADMIN_PASSWORD="$TEST_ADMIN_PASSWORD"
ADMIN_CREATED=0
create_systemd_admin
printf '%s' "$ADMIN_CREATED" > "$TEST_RESULT"
"""
    env = _clean_env(
        {
            "PATH": f"{direct_bin}:{os.environ.get('PATH', '')}",
            "TEST_APP_ENV": str(app_env),
            "TEST_VENV_DIR": str(tmp_path / "venv"),
            "TEST_DATA_DIR": str(tmp_path / "data"),
            "TEST_ADMIN_PASSWORD": password,
            "TEST_RESULT": str(result_file),
            "TEST_HELPER_LOG": str(direct_log),
            "TEST_HELPER_STDIN": str(direct_stdin),
            "TEST_RUNUSER_MARKER": str(runuser_marker),
        }
    )
    ran = subprocess.run(["bash", "-c", harness], env=env, capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, (ran.stdout, ran.stderr)
    assert result_file.read_text(encoding="utf-8") == "1"
    assert direct_stdin.read_text(encoding="utf-8") == password
    args = direct_log.read_text(encoding="utf-8")
    assert "--uid=solune" in args and "--gid=solune" in args
    assert f"WorkingDirectory={tmp_path / 'data'}" in args
    assert f"EnvironmentFile={app_env}" in args
    assert f"{tmp_path / 'venv' / 'bin' / 'solune'} create-admin --username admin" in args
    assert "--password-stdin" in args
    assert password not in args
    assert not runuser_marker.exists()

    fallback_bin = tmp_path / "fallback-bin"
    fallback_bin.mkdir()
    runuser_args = tmp_path / "runuser.args"
    runuser_db_url = tmp_path / "runuser.db-url"
    runuser_stdin = tmp_path / "runuser.stdin"
    _write_exec(
        fallback_bin / "systemd-run",
        "#!/usr/bin/env bash\nexit 1\n",
    )
    _write_exec(
        fallback_bin / "runuser",
        """#!/usr/bin/env bash
printf '%s\n' "$*" > "$TEST_RUNUSER_ARGS"
printf '%s' "${SOLUNE_DB_URL:-}" > "$TEST_RUNUSER_DB_URL"
cat > "$TEST_RUNUSER_STDIN"
exit 0
""",
    )
    fallback_result = tmp_path / "fallback-result"
    fallback_env = _clean_env(
        {
            "PATH": f"{fallback_bin}:{os.environ.get('PATH', '')}",
            "TEST_APP_ENV": str(app_env),
            "TEST_VENV_DIR": str(tmp_path / "venv"),
            "TEST_DATA_DIR": str(tmp_path / "data"),
            "TEST_ADMIN_PASSWORD": password,
            "TEST_RESULT": str(fallback_result),
            "TEST_RUNUSER_ARGS": str(runuser_args),
            "TEST_RUNUSER_DB_URL": str(runuser_db_url),
            "TEST_RUNUSER_STDIN": str(runuser_stdin),
        }
    )
    fallback = subprocess.run(
        ["bash", "-c", harness], env=fallback_env, capture_output=True, text=True, timeout=60
    )
    assert fallback.returncode == 0, (fallback.stdout, fallback.stderr)
    assert "回退 runuser" in fallback.stderr
    assert "SOLUNE_DB_URL" in fallback.stderr
    assert fallback_result.read_text(encoding="utf-8") == "1"
    assert (
        runuser_db_url.read_text(encoding="utf-8") == "sqlite+aiosqlite:////tmp/solune-installer-fallback.db"
    )
    assert runuser_stdin.read_text(encoding="utf-8") == password
    args = runuser_args.read_text(encoding="utf-8")
    assert "-u solune --" in args
    assert f"{tmp_path / 'venv' / 'bin' / 'solune'} create-admin --username admin" in args
    assert "--password-stdin" in args
    assert password not in args


def test_installer_v0116_input_validation_systemd_hardening_and_lan_ip(tmp_path: Path):
    env_cases = [
        ({"SOLUNE_BASE_PATH": "relative"}, "SOLUNE_BASE_PATH 语法不合法"),
        ({"SOLUNE_BASE_PATH": "/a/../b"}, "不能包含 .、.. 路径段"),
        ({"SOLUNE_BASE_PATH": "/a/./b"}, "不能包含 .、.. 路径段"),
        ({"SOLUNE_ALLOW_REGISTRATION": "maybe"}, "必须是布尔值"),
        ({"SOLUNE_CAST_ENABLED": "nope"}, "必须是布尔值"),
        ({"SOLUNE_HWACCEL": "bogus"}, "SOLUNE_HWACCEL 取值不合法"),
        ({"SOLUNE_TRANSCODE_MAX_CONCURRENT": "0"}, "SOLUNE_TRANSCODE_MAX_CONCURRENT"),
        ({"SOLUNE_TRANSCODE_MAX_CONCURRENT": "abc"}, "SOLUNE_TRANSCODE_MAX_CONCURRENT"),
    ]
    for index, (extra, message) in enumerate(env_cases):
        result = _run(["--dry-run", "--dir", str(tmp_path / f"bad-env-{index}")], env=extra)
        assert result.returncode != 0, extra
        assert message in result.stderr, (extra, result.stderr)

    for target in ("/etc/solune", "/usr/local/solune", "/proc/solune"):
        result = _run(["--dry-run", "--dir", target])
        assert result.returncode != 0, target
        assert "系统目录" in result.stderr, (target, result.stderr)

    install_dir = tmp_path / "hardened"
    generated = _run(["--mode", "systemd", "--dry-run", "--dir", str(install_dir), "--port", "18080"])
    assert generated.returncode == 0, generated.stderr
    unit = (install_dir / "solune.service").read_text(encoding="utf-8")
    for needle in (
        "ProtectKernelLogs=true",
        "ProtectClock=true",
        "ProtectHostname=true",
        "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6",
        "CapabilityBoundingSet=",
        "AmbientCapabilities=",
        "RestrictNamespaces=true",
        "RestrictRealtime=true",
        "UMask=0077",
    ):
        assert needle in unit, needle
    script = SCRIPT.read_text(encoding="utf-8")
    assert "ensure_bubblewrap" in script and "bubblewrap" in script
    assert script.count("--proto-redir '=https'") >= 4

    funcs = _install_functions(tmp_path)
    fake_bin = tmp_path / "lan-bin"
    fake_bin.mkdir()
    _write_exec(fake_bin / "ip", "#!/usr/bin/env bash\nexit 1\n")
    _write_exec(fake_bin / "hostname", "#!/usr/bin/env bash\necho '172.16.5.9 169.254.1.2'\n")
    env = _clean_env({"PATH": f"{fake_bin}:{os.environ.get('PATH', '')}"})
    harness = f'set -Eeuo pipefail\nsource "{funcs}"\ndetect_lan_ip\n'
    detected = subprocess.run(["bash", "-c", harness], env=env, capture_output=True, text=True, timeout=60)
    assert detected.returncode == 0, detected.stderr
    assert detected.stdout.strip() == "172.16.5.9"


def test_installer_v0116_uninstall_tolerates_bad_config_and_unmanaged_preview(tmp_path: Path):
    stack = tmp_path / "broken-stack"
    stack.mkdir()
    (stack / ".env").write_text(
        "\n".join(
            [
                "# Solune installer managed file (do not remove this marker)",
                "# Solune host configuration (managed by install.sh)",
                "SOLUNE_MODE=systemd",
                "SOLUNE_PORT=not-a-port",
                "SOLUNE_DATA_DIR=/tmp/solune-data",
                "SOLUNE_MEDIA_DIR=/tmp/solune-media",
                "",
            ]
        ),
        encoding="utf-8",
    )
    (stack / "app.env").write_text(
        "# Solune installer managed file (do not remove this marker)\nSOLUNE_SITE_NAME=测试\n",
        encoding="utf-8",
    )
    preview = stack / "solune.service"
    preview.write_text("[Unit]\nDescription=custom preview\n", encoding="utf-8")

    result = _run(["--uninstall", "--dry-run", "--dir", str(stack)])
    assert result.returncode == 0, result.stderr
    assert "将保留该文件" in result.stderr
    assert "端口无效" in result.stderr
    assert "将停止并禁用" in result.stdout
    assert preview.is_file() and "custom preview" in preview.read_text(encoding="utf-8")


def test_installer_v0120_uninstall_rejects_data_inside_runtime_dirs(tmp_path: Path):
    for case, data_rel, media_rel, message in (
        ("venv-data", "venv/data", "media", "数据目录不能位于虚拟环境目录内"),
        ("python-media", "data", "python/media", "媒体目录不能位于安装器运行时目录内"),
    ):
        stack = tmp_path / case
        stack.mkdir()
        data_dir = stack / data_rel
        media_dir = stack / media_rel
        data_dir.mkdir(parents=True, exist_ok=True)
        media_dir.mkdir(parents=True, exist_ok=True)
        (stack / ".env").write_text(
            "\n".join(
                [
                    "# Solune installer managed file (do not remove this marker)",
                    "SOLUNE_MODE=systemd",
                    "SOLUNE_PORT=18080",
                    f"SOLUNE_DATA_DIR={data_dir}",
                    f"SOLUNE_MEDIA_DIR={media_dir}",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        result = _run(["--uninstall", "--dry-run", "--dir", str(stack)])
        assert result.returncode != 0, (case, result.stdout, result.stderr)
        assert message in result.stderr, (case, result.stderr)
        assert (stack / ".env").is_file()


def test_installer_v0120_preview_only_uninstall_preserves_runtime_dirs(tmp_path: Path):
    stack = tmp_path / "preview-only"
    generated = _run(["--mode", "systemd", "--dry-run", "--dir", str(stack), "--port", "18080"])
    assert generated.returncode == 0, generated.stderr
    venv_keep = stack / "venv" / "keep.txt"
    python_keep = stack / "python" / "keep.txt"
    venv_keep.parent.mkdir(parents=True, exist_ok=True)
    venv_keep.write_text("user venv", encoding="utf-8")
    python_keep.parent.mkdir(parents=True, exist_ok=True)
    python_keep.write_text("user python", encoding="utf-8")

    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    _write_exec(fake_bin / "id", "#!/usr/bin/env bash\necho 0\n")
    env = _clean_env({"PATH": f"{fake_bin}:{os.environ.get('PATH', '')}"})
    result = _run(["--mode", "systemd", "--uninstall", "--dir", str(stack)], env=env)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert "已保留运行时目录" in result.stdout
    assert venv_keep.read_text(encoding="utf-8") == "user venv"
    assert python_keep.read_text(encoding="utf-8") == "user python"
    assert not (stack / ".env").exists()
    assert not (stack / "app.env").exists()
    assert not (stack / "solune.service").exists()


def test_installer_v0116_docker_uninstall_removes_container_without_compose(tmp_path: Path):
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    docker_log = tmp_path / "docker.log"
    _write_exec(fake_bin / "id", "#!/usr/bin/env bash\necho 0\n")
    _write_exec(
        fake_bin / "docker",
        f"""#!/usr/bin/env bash
printf '%s\\n' "$*" >> "{docker_log}"
exit 0
""",
    )
    stack = tmp_path / "orphan-stack"
    stack.mkdir()
    data_dir = stack / "data"
    media_dir = stack / "media"
    (stack / ".env").write_text(
        "\n".join(
            [
                "# Solune installer managed file (do not remove this marker)",
                "SOLUNE_MODE=docker",
                "SOLUNE_IMAGE=ghcr.io/thzxxart/solune:0.1.22",
                "SOLUNE_PORT=18180",
                f"SOLUNE_DATA_DIR={data_dir}",
                f"SOLUNE_MEDIA_DIR={media_dir}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    (stack / "app.env").write_text(
        "# Solune installer managed file (do not remove this marker)\nSOLUNE_SITE_NAME=测试\n",
        encoding="utf-8",
    )
    env = _clean_env({"PATH": f"{fake_bin}:{os.environ.get('PATH', '')}"})
    result = _run(["--uninstall", "--dir", str(stack)], env=env)
    assert result.returncode == 0, (result.stdout, result.stderr)
    log = docker_log.read_text(encoding="utf-8")
    assert "inspect solune" in log
    assert "rm -f solune" in log
    assert not (stack / ".env").exists()
    assert not (stack / "app.env").exists()
