#!/usr/bin/env python3
"""Install the built ``solune`` wheel in a clean virtualenv and smoke-test the running server.

This catches packaging mistakes that archive-level checks cannot: missing package data,
broken dependency metadata, missing bundled plugins/entry points and frontend assets not
served by the installed wheel.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _get(url: str, *, headers: dict[str, str] | None = None, timeout: float = 5.0) -> tuple[int, str, str]:
    request = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
            return response.status, body, response.headers.get("content-type", "")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace"), ""


def _post_json(url: str, payload: dict, *, token: str | None = None) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10.0) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw or "{}")
        except ValueError:
            payload = {"message": raw[:500]}
        return exc.code, payload if isinstance(payload, dict) else {"message": str(payload)}


def _wait_health(base: str, process: subprocess.Popen[str], log_path: Path, timeout: float = 90.0) -> dict:
    deadline = time.monotonic() + timeout
    last_error = ""
    while time.monotonic() < deadline:
        if process.poll() is not None:
            break
        try:
            status, body, _ = _get(f"{base}/healthz", timeout=2.0)
            if status == 200:
                return json.loads(body)
            last_error = f"HTTP {status}"
        except Exception as exc:
            last_error = str(exc)
        time.sleep(0.5)
    log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    raise SystemExit(
        f"solune server did not become healthy ({last_error})\n--- server log ---\n{log[-4000:]}"
    )


def smoke(dist: Path, version: str) -> None:
    wheel = dist / f"solune-{version}-py3-none-any.whl"
    if not wheel.is_file():
        raise SystemExit(f"missing solune wheel: {wheel}")

    with tempfile.TemporaryDirectory(prefix="solune-wheel-smoke-") as tmp:
        tmp_path = Path(tmp)
        venv = tmp_path / "venv"
        data_dir = tmp_path / "data"
        log_path = tmp_path / "server.log"
        subprocess.run(["uv", "venv", str(venv), "--python", "3.13"], check=True)
        subprocess.run(
            [
                "uv",
                "pip",
                "install",
                "--python",
                str(venv / "bin" / "python"),
                "--find-links",
                str(dist),
                str(wheel),
            ],
            check=True,
        )
        entry_check_code = (
            "from importlib.metadata import distribution, version as dist_version; "
            "import json, solune_plugin_sdk; "
            f"expected = {version!r}; "
            f"assert dist_version('solune') == expected, dist_version('solune'); "
            "assert solune_plugin_sdk.__version__ == expected, solune_plugin_sdk.__version__; "
            "eps = [e for e in distribution('solune').entry_points if e.group == 'solune.plugins']; "
            "assert len(eps) == 21, [e.name for e in eps]; "
            "print(json.dumps({'sdk': solune_plugin_sdk.__version__, 'plugins': len(eps)}))"
        )
        entry_check = subprocess.run(
            [str(venv / "bin" / "python"), "-c", entry_check_code],
            capture_output=True,
            text=True,
        )
        if entry_check.returncode != 0:
            raise SystemExit(
                "solune wheel must expose matching version, SDK and 21 plugin entry points:\n"
                + entry_check.stderr
            )

        port = _free_port()
        base = f"http://127.0.0.1:{port}"
        env = {key: value for key, value in os.environ.items() if not key.startswith("SOLUNE_")}
        env["SOLUNE_CAST_ENABLED"] = "false"
        env["SOLUNE_HWACCEL"] = "none"
        with log_path.open("w", encoding="utf-8") as log_handle:
            process = subprocess.Popen(
                [
                    str(venv / "bin" / "solune"),
                    "serve",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--data-dir",
                    str(data_dir),
                ],
                cwd=tmp_path,
                env=env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                text=True,
            )
            try:
                health = _wait_health(base, process, log_path)
                if health != {"status": "ok", "version": version}:
                    raise SystemExit(f"unexpected /healthz payload: {health!r}")

                status, body, _ = _get(f"{base}/")
                if status != 200 or "拾光 · Solune" not in body or '<div id="app">' not in body:
                    raise SystemExit(f"bundled web UI not served from wheel (HTTP {status})")

                status, body, _ = _get(f"{base}/manifest.webmanifest")
                if status != 200 or "Solune" not in body:
                    raise SystemExit(f"bundled web manifest not served from wheel (HTTP {status})")

                status, body, _ = _get(f"{base}/admin/")
                if status != 200 or "Solune 管理后台" not in body:
                    raise SystemExit(f"bundled admin UI not served from wheel (HTTP {status})")

                setup_status, setup_body = _post_json(
                    f"{base}/api/v1/auth/setup",
                    {"username": "admin", "password": "wheel-smoke-pass-12345"},
                )
                token = str(setup_body.get("accessToken", ""))
                if setup_status != 200 or not token:
                    raise SystemExit(f"wheel setup failed (HTTP {setup_status}): {setup_body}")
                plugins_status, plugins_raw, _ = _get(
                    f"{base}/api/v1/admin/plugins",
                    headers={"Authorization": f"Bearer {token}"},
                )
                if plugins_status == 200:
                    plugin_items = json.loads(plugins_raw).get("items", [])
                    plugin_ids = {item.get("id") for item in plugin_items}
                    plugin_versions = sorted({str(item.get("version")) for item in plugin_items})
                else:
                    plugin_items, plugin_ids, plugin_versions = [], set(), []
                if (
                    len(plugin_ids) != 21
                    or plugin_versions != [version]
                    or not {
                        "example.hello-ui",
                        "kinds.core",
                        "metadata.tmdb",
                        "subtitle.opensubtitles",
                        "theme.aurora",
                    }.issubset(plugin_ids)
                ):
                    raise SystemExit(
                        f"installed plugin entry points not discovered (expected 21 at {version}): "
                        f"HTTP {plugins_status} count={len(plugin_ids)} versions={plugin_versions} "
                        f"ids={sorted(i for i in plugin_ids if i)}"
                    )

                broken_plugins = [
                    f"{item.get('id')}: {item.get('status')} {item.get('error') or ''}".strip()
                    for item in plugin_items
                    if item.get("status") != "running" or item.get("error")
                ]
                if broken_plugins:
                    raise SystemExit(
                        "official plugins failed to start in clean wheel environment: "
                        + "; ".join(broken_plugins)
                    )

                version_out = subprocess.run(
                    [str(venv / "bin" / "solune"), "version"],
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout.strip()
                if version_out != f"solune {version}":
                    raise SystemExit(f"unexpected `solune version` output: {version_out!r}")
            finally:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
    print(f"wheel smoke test passed for solune {version}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args(argv)
    smoke(args.dist, args.version)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
