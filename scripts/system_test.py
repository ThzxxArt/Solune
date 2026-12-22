#!/usr/bin/env python3
"""Full live system test for Solune: every OpenAPI operation, RBAC matrix, load, backup/restore.

Usage:
    uv run python scripts/system_test.py [--report /tmp/system-report.json]

Requirements: ffmpeg (for synthetic media), Pillow, httpx (both runtime dependencies).
The script boots a disposable Solune server with a temporary data directory and synthetic
media, then exercises the real HTTP server end-to-end. It exits non-zero on any failure.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from PIL import Image

REPO = Path(__file__).resolve().parent.parent
ADMIN = {"username": "admin", "password": "solune-admin-123"}
GUEST = {"username": "guest", "password": "guest-pass-12345"}
GUEST_NEW_PASSWORD = "guest-pass-67890"


class SystemTestFailure(AssertionError):
    pass


@dataclass
class Results:
    checks: int = 0
    requests: int = 0
    covered: set[tuple[str, str]] = field(default_factory=set)
    admin_requests: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def solune_binary() -> str:
    candidate = REPO / ".venv" / "bin" / "solune"
    if candidate.is_file():
        return str(candidate)
    found = shutil.which("solune")
    if not found:
        raise SystemTestFailure("solune executable not found; run `uv sync --all-packages` first")
    return found


class SoluneServer:
    def __init__(
        self,
        *,
        data_dir: Path,
        port: int,
        base_path: str = "",
        with_frontends: bool = True,
    ) -> None:
        self.data_dir = data_dir
        self.port = port
        self.base_path = base_path
        self.with_frontends = with_frontends
        self.root = f"http://127.0.0.1:{port}"
        self.base_url = f"{self.root}{base_path}"
        self.log_path = data_dir.parent / f"server-{port}.log"
        self.proc: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        self.data_dir.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            solune_binary(),
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(self.port),
            "--data-dir",
            str(self.data_dir),
        ]
        if self.with_frontends:
            web_dist = REPO / "frontend" / "web" / "dist"
            admin_dist = REPO / "frontend" / "admin" / "dist"
            if (web_dist / "index.html").is_file():
                cmd += ["--web-dist", str(web_dist)]
            if (admin_dist / "index.html").is_file():
                cmd += ["--admin-dist", str(admin_dist)]
        env = {
            **os.environ,
            "SOLUNE_BASE_PATH": self.base_path,
            "SOLUNE_CAST_ENABLED": "false",
            "SOLUNE_TRANSCODE_IDLE_SECONDS": "20",
            "SOLUNE_MARKET_URLS": "[]",
            "SOLUNE_MARKET_MIRRORS": "[]",
        }
        log = self.log_path.open("wb")
        self._log = log
        self.proc = subprocess.Popen(
            cmd,
            cwd=str(REPO),
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        deadline = time.time() + 45
        while time.time() < deadline:
            if self.proc.poll() is not None:
                log.close()
                tail = self.log_path.read_text(encoding="utf-8", errors="replace")[-1500:]
                raise SystemTestFailure(f"solune exited early:\n{tail}")
            try:
                response = httpx.get(f"{self.root}/healthz", timeout=1.0)
                if response.status_code == 200:
                    return
            except Exception:
                pass
            time.sleep(0.15)
        self.stop()
        raise SystemTestFailure("solune did not become healthy in time")

    def stop(self) -> None:
        proc = self.proc
        self.proc = None
        if proc is not None and proc.poll() is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=5)
        with contextlib.suppress(Exception):
            self._log.close()

    def restart(self) -> None:
        self.stop()
        self.start()


class Api:
    def __init__(self, base_url: str, results: Results) -> None:
        self.base_url = base_url.rstrip("/")
        self.results = results
        self.tokens: dict[str, str] = {}
        self.client = httpx.Client(base_url=self.base_url, timeout=45.0, follow_redirects=True)
        self.openapi: dict[str, Any] = {}
        self.patterns: list[tuple[str, re.Pattern[str]]] = []

    def close(self) -> None:
        self.client.close()

    def load_openapi(self) -> None:
        response = self.client.get("/api/openapi.json")
        if response.status_code != 200:
            raise SystemTestFailure(f"openapi unavailable: {response.status_code}")
        self.openapi = response.json()
        self.patterns = []
        for template in self.openapi["paths"]:
            pattern = (
                "^"
                + "/".join(
                    "[^/]+" if segment.startswith("{") and segment.endswith("}") else re.escape(segment)
                    for segment in template.split("/")
                )
                + "$"
            )
            self.patterns.append((template, re.compile(pattern)))

    def _template_for(self, method: str, path: str) -> str | None:
        operations = set(self.openapi.get("paths", {}).keys())
        _ = operations
        for template, pattern in self.patterns:
            if pattern.match(path):
                ops = self.openapi["paths"].get(template, {})
                if method.lower() in ops:
                    return template
        return None

    def _headers(self, user: str | None, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if user:
            token = self.tokens.get(user, user)
            headers["Authorization"] = f"Bearer {token}"
        if extra:
            headers.update(extra)
        return headers

    def call(
        self,
        method: str,
        path: str,
        *,
        user: str | None = "admin",
        expect: tuple[int, ...] | int = (200,),
        headers: dict[str, str] | None = None,
        record_admin: bool = True,
        **kwargs: Any,
    ) -> httpx.Response:
        expected = (expect,) if isinstance(expect, int) else tuple(expect)
        self.results.requests += 1
        response = self.client.request(
            method,
            path,
            headers=self._headers(user, headers),
            **kwargs,
        )
        self.results.checks += 1
        actual_path = urlparse(str(response.request.url)).path
        template = self._template_for(method.upper(), actual_path)
        if template is not None:
            self.results.covered.add((method.upper(), template))
        if response.status_code not in expected:
            snippet = response.text[:800]
            raise SystemTestFailure(
                f"{method} {path} as={user or 'anonymous'} → {response.status_code}, "
                f"expected {expected}: {snippet}"
            )
        if (
            record_admin
            and user == "admin"
            and actual_path.startswith("/api/v1/admin/")
            and template is not None
        ):
            replay_kwargs: dict[str, Any] = {}
            for key in ("params", "json", "content"):
                if key in kwargs:
                    replay_kwargs[key] = kwargs[key]
            if headers:
                replay_kwargs["headers"] = dict(headers)
            self.results.admin_requests.append((method.upper(), path, replay_kwargs))
        return response

    def get(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.call("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.call("POST", path, **kwargs)

    def put(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.call("PUT", path, **kwargs)

    def patch(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.call("PATCH", path, **kwargs)

    def delete(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.call("DELETE", path, **kwargs)


# --------------------------------------------------------------------------- #
# Synthetic media + server helpers
# --------------------------------------------------------------------------- #


def make_video(path: Path, *, duration: float = 1.6) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size=320x180:rate=12:duration={duration}",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:duration={duration}",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "64k",
        "-shortest",
        str(path),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def make_mp3(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=330:duration=1.2",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "64k",
            "-metadata",
            "title=系统测试歌曲",
            "-metadata",
            "artist=系统测试歌手",
            "-metadata",
            "album=系统测试专辑",
            str(path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )


def generate_media(root: Path) -> dict[str, Path]:
    movies = root / "movies"
    movie_folder = movies / "系统测试电影 (2024)"
    make_video(movie_folder / "系统测试电影.2024.1080p.mp4")
    Image.new("RGB", (360, 540), (186, 104, 52)).save(movie_folder / "poster.jpg", quality=85)
    (movie_folder / "movie.nfo").write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<movie>
  <title>系统测试电影</title>
  <originaltitle>System Test Movie</originaltitle>
  <year>2024</year>
  <rating>8.6</rating>
  <plot>用于全量系统测试的合成电影简介。</plot>
  <runtime>92</runtime>
  <genre>科幻</genre><genre>剧情</genre>
  <country>中国大陆</country>
  <premiered>2024-06-18</premiered>
  <director>测试导演</director>
</movie>
""",
        encoding="utf-8",
    )
    remux_folder = movies / "转码测试 (2024)"
    make_video(remux_folder / "转码测试.2024.1080p.mkv")

    series = root / "series"
    season = series / "系统测试剧集" / "Season 1"
    for ep in (1, 2):
        make_video(season / f"系统测试剧集.S01E{ep:02d}.1080p.mp4")
    (season / "系统测试剧集.S01E01.1080p.zh-Hans.srt").write_text(
        "1\n00:00:00,100 --> 00:00:01,300\n系统测试字幕\n", encoding="utf-8"
    )
    (season / "系统测试剧集.S01E01.1080p.zh-Hans.ass").write_text(
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1280\nPlayResY: 720\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:00.10,0:00:01.30,Default,,0,0,0,,{\\b1}系统测试特效字幕{\\b0}\n",
        encoding="utf-8",
    )

    music = root / "music"
    make_mp3(music / "系统测试专辑" / "01.系统测试歌曲.mp3")

    photos = root / "photos"
    album = photos / "系统测试相册"
    album.mkdir(parents=True)
    for index, color in enumerate(((120, 90, 200), (60, 160, 120)), start=1):
        Image.new("RGB", (640, 480), color).save(album / f"0{index}.jpg", quality=85)

    return {"movies": movies, "series": series, "music": music, "photos": photos}


def wait_job(api: Api, job_id: str, timeout: float = 60.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    last: dict[str, Any] = {}
    while time.time() < deadline:
        response = api.get(f"/api/v1/admin/jobs/{job_id}")
        last = response.json()["job"]
        if last["status"] in {"succeeded", "failed", "cancelled"}:
            return last
        time.sleep(0.15)
    raise SystemTestFailure(f"job {job_id} timed out: {last}")


def scan_library(api: Api, library_id: str) -> dict[str, Any]:
    response = api.post(f"/api/v1/admin/libraries/{library_id}/scan", json={"full": False})
    job = wait_job(api, response.json()["jobId"])
    if job["status"] != "succeeded":
        raise SystemTestFailure(f"scan failed: {job}")
    return job["result"]


def item_detail(api: Api, item_id: str, user: str = "admin") -> dict[str, Any]:
    return api.get(f"/api/v1/items/{item_id}", user=user).json()["item"]


def find_top_item(api: Api, library_id: str, title: str) -> dict[str, Any]:
    items = api.get(f"/api/v1/libraries/{library_id}/items", params={"page_size": 100}).json()["items"]
    for entry in items:
        if entry["title"] == title:
            return entry
    # Metadata enrichment may rewrite the title (e.g. NFO title) — fall back to the first item.
    if items:
        return items[0]
    raise SystemTestFailure(f"no items in library {library_id} while looking for {title!r}")


# --------------------------------------------------------------------------- #
# Main system test flow
# --------------------------------------------------------------------------- #


def run_system_test(*, results: Results, keep_frontends: bool = True) -> Results:
    workdir = Path(tempfile.mkdtemp(prefix="solune-system-"))
    data_dir = workdir / "data"
    media = generate_media(workdir / "media")
    port = free_port()
    server = SoluneServer(data_dir=data_dir, port=port, with_frontends=keep_frontends)
    api: Api | None = None
    restored: SoluneServer | None = None
    try:
        server.start()
        api = Api(server.base_url, results)
        api.load_openapi()
        total_operations = {
            (method.upper(), path)
            for path, operations in api.openapi["paths"].items()
            for method in operations
        }
        results.metrics["openapiOperations"] = len(total_operations)

        # ---- health + auth bootstrap --------------------------------------------------------
        health = httpx.get(f"{server.root}/healthz", timeout=5)
        assert health.status_code == 200 and health.json()["status"] == "ok"
        status = api.get("/api/v1/auth/status", user=None)
        assert status.json()["setupRequired"] is True
        setup = api.post(
            "/api/v1/auth/setup",
            user=None,
            json={
                "username": ADMIN["username"],
                "password": ADMIN["password"],
                "displayName": "系统测试管理员",
            },
        )
        admin_payload = setup.json()
        api.tokens["admin"] = admin_payload["accessToken"]
        api.get("/api/v1/auth/me")
        api.patch("/api/v1/auth/me", json={"preferences": {"theme": "dark"}})

        # Separate session for refresh/logout rotation tests.
        rotating = api.post(
            "/api/v1/auth/login",
            user=None,
            json={"username": ADMIN["username"], "password": ADMIN["password"], "deviceName": "rotate"},
        ).json()
        refreshed = api.post(
            "/api/v1/auth/refresh", user=None, json={"refreshToken": rotating["refreshToken"]}
        )
        assert refreshed.json()["accessToken"]
        api.post("/api/v1/auth/logout", user=None, json={"refreshToken": refreshed.json()["refreshToken"]})
        api.post(
            "/api/v1/auth/refresh",
            user=None,
            json={"refreshToken": refreshed.json()["refreshToken"]},
            expect=401,
        )
        api.get("/api/v1/auth/me", user=None, expect=401)

        # API keys
        key_resp = api.post("/api/v1/auth/me/api-keys", json={"name": "system-test-key"})
        raw_key = key_resp.json()["key"]
        api.get("/api/v1/auth/me/api-keys")
        api.get("/api/v1/auth/me", user=raw_key)
        key_id = key_resp.json()["key"]["id"] if isinstance(key_resp.json()["key"], dict) else None
        if key_id is None:
            key_id = api.get("/api/v1/auth/me/api-keys").json()["items"][0]["id"]
        api.delete(f"/api/v1/auth/me/api-keys/{key_id}")
        api.get("/api/v1/auth/me", user=raw_key, expect=401)

        # ---- users: guest + temporary user ---------------------------------------------------
        guest_created = api.post(
            "/api/v1/admin/users",
            json={
                "username": GUEST["username"],
                "password": GUEST["password"],
                "displayName": "系统测试访客",
                "role": "user",
            },
        )
        guest_id = guest_created.json()["user"]["id"]
        temp_user = api.post(
            "/api/v1/admin/users",
            json={
                "username": "tempuser",
                "password": "temp-pass-12345",
                "displayName": "临时用户",
                "role": "user",
            },
        )
        temp_id = temp_user.json()["user"]["id"]
        api.patch(f"/api/v1/admin/users/{temp_id}", json={"displayName": "临时用户2"})
        api.delete(f"/api/v1/admin/users/{temp_id}")
        api.get("/api/v1/admin/users")
        guest_login = api.post("/api/v1/auth/login", user=None, json={**GUEST, "deviceName": "system-test"})
        api.tokens["guest"] = guest_login.json()["accessToken"]

        # Password change + restore on the guest account.
        guest_rotated = api.post(
            "/api/v1/auth/me/password",
            user="guest",
            json={"currentPassword": GUEST["password"], "newPassword": GUEST_NEW_PASSWORD},
        )
        api.tokens["guest"] = guest_rotated.json()["accessToken"]
        guest_restored = api.post(
            "/api/v1/auth/me/password",
            user="guest",
            json={"currentPassword": GUEST_NEW_PASSWORD, "newPassword": GUEST["password"]},
        )
        api.tokens["guest"] = guest_restored.json()["accessToken"]

        # ---- storage CRUD -------------------------------------------------------------------
        storages = api.get("/api/v1/admin/storages").json()
        assert {p["pluginId"] for p in storages["availablePlugins"]} >= {
            "local",
            "storage.webdav",
            "storage.smb",
            "storage.cloud",
        }
        storage = api.post(
            "/api/v1/admin/storages",
            json={
                "pluginId": "storage.webdav",
                "name": "系统测试 WebDAV",
                "config": {"url": "https://dav.example.invalid/media"},
                "enabled": False,
            },
        ).json()["storage"]
        api.patch(
            f"/api/v1/admin/storages/{storage['id']}",
            json={"name": "系统测试 WebDAV 2", "enabled": True},
        )
        api.delete(f"/api/v1/admin/storages/{storage['id']}")

        # ---- libraries + scans ---------------------------------------------------------------
        empty_root = workdir / "empty-library"
        empty_root.mkdir(parents=True, exist_ok=True)
        throwaway = api.post(
            "/api/v1/admin/libraries",
            json={"name": "临时媒体库", "kind": "movie", "paths": [{"rootPath": str(empty_root)}]},
        ).json()["library"]
        api.delete(f"/api/v1/admin/libraries/{throwaway['id']}")
        libraries: dict[str, dict[str, Any]] = {}
        for kind, name, root in (
            ("movie", "系统测试电影库", media["movies"]),
            ("series", "系统测试剧集库", media["series"]),
            ("music", "系统测试音乐库", media["music"]),
            ("photo", "系统测试图片库", media["photos"]),
        ):
            created = api.post(
                "/api/v1/admin/libraries",
                json={"name": name, "kind": kind, "paths": [{"rootPath": str(root)}]},
            ).json()["library"]
            libraries[kind] = created
        api.get("/api/v1/admin/libraries")
        api.patch(
            f"/api/v1/admin/libraries/{libraries['movie']['id']}", json={"name": "系统测试电影库（已更新）"}
        )
        api.get("/api/v1/libraries")
        for kind, library in libraries.items():
            api.get(f"/api/v1/libraries/{library['id']}")
            result = scan_library(api, library["id"])
            if result["failed"] != 0:
                raise SystemTestFailure(f"library scan {kind} failed: {result}")
        api.get("/api/v1/admin/jobs")
        api.post("/api/v1/admin/jobs/not-a-job/cancel", expect=409)
        api.post("/api/v1/admin/jobs/not-a-job/retry", expect=409)

        # ---- locate scanned items -------------------------------------------------------------
        movie_lib = libraries["movie"]["id"]
        movie_top = api.get(f"/api/v1/libraries/{movie_lib}/items", params={"page_size": 100}).json()["items"]
        if len(movie_top) < 2:
            raise SystemTestFailure(f"expected 2 movies, got {movie_top}")
        movie = next(
            (
                entry
                for entry in movie_top
                if "系统测试电影" in entry["title"] or entry.get("originalTitle") == "System Test Movie"
            ),
            movie_top[0],
        )
        remux_movie = next(entry for entry in movie_top if entry["id"] != movie["id"])
        movie_detail = item_detail(api, movie["id"])
        if not movie_detail.get("files"):
            raise SystemTestFailure(f"movie detail has no files: {movie_detail}")

        series_top = api.get(
            f"/api/v1/libraries/{libraries['series']['id']}/items", params={"page_size": 100}
        ).json()["items"][0]
        series_detail = item_detail(api, series_top["id"])
        seasons = api.get(f"/api/v1/items/{series_top['id']}/children").json()["items"]
        season_id = (seasons or series_detail.get("children") or [{"id": series_top["id"]}])[0]["id"]
        episodes = api.get(f"/api/v1/items/{season_id}/children").json()["items"]
        if len(episodes) < 2:
            raise SystemTestFailure(f"expected 2 episodes, got {episodes}")
        episode = episodes[0]

        album = api.get(
            f"/api/v1/libraries/{libraries['music']['id']}/items", params={"page_size": 100}
        ).json()["items"][0]
        item_detail(api, album["id"])

        photo_items = api.get(
            f"/api/v1/libraries/{libraries['photo']['id']}/items", params={"page_size": 100}
        ).json()["items"]
        photo_item_id = photo_items[0]["id"]
        photo_detail = item_detail(api, photo_item_id)
        photo_file_id = (photo_detail.get("files") or [{}])[0].get("id")
        if not photo_file_id:
            for child in photo_detail.get("children") or []:
                child_detail = item_detail(api, child["id"])
                if child_detail.get("files"):
                    photo_file_id = child_detail["files"][0]["id"]
                    break
                poster = child.get("poster") or ""
                if poster.startswith("file:"):
                    photo_file_id = poster.split(":", 1)[1]
                    break
        if not photo_file_id:
            raise SystemTestFailure(f"unable to locate photo file id: {photo_detail}")

        # ---- items, children, similar, favorites, history, home, search -------------------------
        api.get(f"/api/v1/items/{movie['id']}")
        api.get(f"/api/v1/items/{movie['id']}/children")
        api.get(f"/api/v1/items/{movie['id']}/similar")
        api.post(f"/api/v1/items/{movie['id']}/favorite")
        api.get("/api/v1/me/favorites")
        api.delete(f"/api/v1/items/{movie['id']}/favorite")
        api.get("/api/v1/me/home")
        api.get("/api/v1/me/history")
        api.get("/api/v1/search", params={"q": "系统测试", "limit": 20})
        api.get("/api/v1/search/suggest", params={"q": "系统"})
        assistant = api.post("/api/v1/search/assistant", json={"q": "2020 年之后的科幻电影"})
        assert assistant.json()["query"]

        # ---- skip marks + auto detection + danmaku ---------------------------------------------
        api.get(f"/api/v1/items/{episode['id']}/skip-marks")
        api.put(
            f"/api/v1/items/{episode['id']}/skip-marks/intro",
            json={"startMs": 100, "endMs": 900},
        )
        api.delete(f"/api/v1/items/{episode['id']}/skip-marks/intro")
        auto_marks = api.post(f"/api/v1/items/{episode['id']}/skip-marks/auto")
        assert "detection" in auto_marks.json()
        api.get(f"/api/v1/items/{episode['id']}/danmaku", params={"refresh": "false"})

        # ---- playback: direct, remux HLS, progress, subtitles, media ---------------------------
        api.get("/api/v1/playback/profiles")
        caps = {
            "containers": ["mp4", "webm"],
            "videoCodecs": ["h264", "vp9"],
            "audioCodecs": ["aac", "mp3", "opus"],
            "hls": True,
            "maxWidth": 1920,
            "maxHeight": 1080,
        }
        direct = api.post(
            "/api/v1/playback/decide",
            json={"itemId": movie["id"], "capabilities": caps, "preferences": {}},
        ).json()
        assert direct["mode"] == "direct"
        file_id = direct["fileId"]
        stream = api.get(
            f"/api/v1/media/files/{file_id}/stream",
            headers={"Range": "bytes=0-127"},
            expect=206,
        )
        assert len(stream.content) == 128 and stream.headers["content-range"].startswith("bytes 0-127/")

        # External subtitles attached to episode 1
        ep_decision = api.post(
            "/api/v1/playback/decide",
            json={"itemId": episode["id"], "capabilities": caps, "preferences": {}},
        ).json()
        if not ep_decision.get("subtitles"):
            raise SystemTestFailure(f"expected external subtitles on episode: {ep_decision}")
        subtitle_id = ep_decision["subtitles"][0]["id"]
        vtt = api.get(f"/api/v1/media/subtitles/{subtitle_id}")
        assert vtt.text.startswith("WEBVTT")
        ass_response = api.get(f"/api/v1/media/subtitles/{subtitle_id}", params={"format": "ass"})
        assert ass_response.status_code == 200 and "Dialogue:" in ass_response.text
        search_subs = api.get(f"/api/v1/items/{episode['id']}/subtitles/search", params={"query": "系统测试"})
        assert "items" in search_subs.json()
        api.post(
            f"/api/v1/items/{episode['id']}/subtitles/download",
            json={"provider": "missing-provider", "resultId": "none"},
            expect=404,
        )
        api.post(
            f"/api/v1/media/subtitles/{subtitle_id}/translate",
            json={"targetLanguage": "zh-Hans"},
            expect=422,
        )

        # Remux/transcode to HLS using the MKV file with MP4-only client capabilities.
        remux_caps = {**caps, "containers": ["mp4"], "videoCodecs": ["h264"], "audioCodecs": ["aac"]}
        remux = api.post(
            "/api/v1/playback/decide",
            json={"itemId": remux_movie["id"], "capabilities": remux_caps, "preferences": {}},
        ).json()
        if remux["mode"] == "direct":
            raise SystemTestFailure("expected remux/transcode for MKV source")
        hls_url = remux["url"]
        assert hls_url.endswith("index.m3u8")
        playlist = api.get(hls_url, user=None)
        assert "#EXTM3U" in playlist.text
        session_id = remux["playbackId"]
        init_path = hls_url.rsplit("/", 1)[0] + "/init.mp4"
        init = api.get(init_path, user=None)
        assert init.status_code == 200 and len(init.content) > 0
        api.post(f"/api/v1/playback/sessions/{session_id}/stop")
        api.post(
            "/api/v1/playback/progress",
            json={
                "itemId": movie["id"],
                "fileId": file_id,
                "positionMs": 650,
                "durationMs": 1600,
                "finished": False,
            },
        )
        api.get("/api/v1/me/history")

        # Images/media endpoints
        poster_key = movie_detail.get("poster")
        if poster_key and ":" not in poster_key:
            image = api.get(f"/api/v1/media/images/{poster_key}", params={"size": "sm"}, expect=200)
            assert image.headers["content-type"].startswith("image/")
        else:
            api.get("/api/v1/media/images/0000000000000000", params={"size": "md"}, expect=(200, 404))
        photo = api.get(f"/api/v1/media/photos/{photo_file_id}", params={"size": "md"}, expect=(200, 404))
        if photo.status_code == 200:
            assert photo.headers["content-type"].startswith("image/")
        api.get(f"/api/v1/media/photos/{photo_file_id}", params={"size": "orig"}, expect=(200, 404))

        # Posters
        poster = api.get(f"/api/v1/items/{movie['id']}/share-poster")
        assert poster.content.startswith(b"\xff\xd8")
        poster_tpl = api.get(
            f"/api/v1/items/{movie['id']}/share-poster", params={"template": "cinema", "accent": "#5B8CFF"}
        )
        assert poster_tpl.content.startswith(b"\xff\xd8")
        api.get("/api/v1/posters/templates")
        api.get(f"/api/v1/items/{movie['id']}/share-poster", params={"template": "nope"}, expect=422)

        # ---- collections: CRUD, items, export/import, share, collaborators ---------------------
        collection = api.post(
            "/api/v1/me/collections", json={"name": "系统测试片单", "description": "全量系统测试"}
        ).json()["collection"]
        api.get("/api/v1/me/collections")
        api.get(f"/api/v1/me/collections/{collection['id']}")
        api.patch(f"/api/v1/me/collections/{collection['id']}", json={"name": "系统测试片单 2"})
        api.post(f"/api/v1/me/collections/{collection['id']}/items", json={"itemId": movie["id"]})
        api.get(f"/api/v1/me/collections/{collection['id']}")
        api.delete(f"/api/v1/me/collections/{collection['id']}/items/{movie['id']}")
        api.post(f"/api/v1/me/collections/{collection['id']}/items", json={"itemId": movie["id"]})
        export = api.get(f"/api/v1/me/collections/{collection['id']}/export")
        assert export.json()["format"] == "solune.collection"
        imported = api.post(
            "/api/v1/me/collections/import",
            json={
                "name": "导入的系统测试片单",
                "items": [{"itemId": movie["id"], "title": movie["title"], "kind": movie["kind"]}],
            },
        ).json()["collection"]
        api.delete(f"/api/v1/me/collections/{imported['id']}")

        share = api.post(f"/api/v1/me/collections/{collection['id']}/share").json()
        token = share["shareToken"]
        shared = api.get(f"/api/v1/shared/collections/{token}", user=None)
        assert shared.json()["collection"]["name"] == "系统测试片单 2"
        api.delete(f"/api/v1/me/collections/{collection['id']}/share")
        api.get(f"/api/v1/shared/collections/{token}", user=None, expect=404)

        api.post(
            f"/api/v1/me/collections/{collection['id']}/collaborators",
            json={"username": GUEST["username"]},
        )
        api.get(f"/api/v1/me/collections/{collection['id']}/collaborators")
        api.delete(f"/api/v1/me/collections/{collection['id']}/collaborators/{guest_id}")

        # ---- subscriptions ---------------------------------------------------------------------
        api.post("/api/v1/me/subscriptions", json={"seriesId": series_top["id"]})
        api.get("/api/v1/me/subscriptions")
        api.get(f"/api/v1/me/subscriptions/{series_top['id']}")
        api.delete(f"/api/v1/me/subscriptions/{series_top['id']}")

        # ---- party + WS ticket + casting -------------------------------------------------------
        room = api.post("/api/v1/party", json={"itemId": movie["id"]}).json()["room"]
        api.get(f"/api/v1/party/{room['roomId']}")
        api.post("/api/v1/ws/ticket")
        api.get("/api/v1/cast/devices")
        api.post(
            "/api/v1/cast/play",
            json={
                "itemId": movie["id"],
                "deviceId": "missing-device",
                "url": "http://127.0.0.1:1/video.mp4",
                "title": movie["title"],
            },
            expect=(404, 502),
        )
        api.post(
            "/api/v1/cast/control", json={"deviceId": "missing-device", "action": "play"}, expect=(404, 502)
        )

        # ---- admin items / review / plugins / market / system -----------------------------------
        api.get("/api/v1/admin/items", params={"q": "系统测试", "page_size": 20})
        api.patch(f"/api/v1/admin/items/{movie['id']}", json={"tags": ["系统测试"]})
        api.get("/api/v1/admin/review")
        api.post(f"/api/v1/admin/items/{movie['id']}/match", json={"candidateId": "missing"}, expect=404)
        api.post(f"/api/v1/admin/items/{movie['id']}/ignore")
        api.post(f"/api/v1/admin/items/{movie['id']}/enrich")
        api.get("/api/v1/admin/overview")
        api.get("/api/v1/admin/system")
        api.get("/api/v1/admin/audit-logs", params={"page": 1, "page_size": 20})
        api.get("/api/v1/admin/plugins")
        ui_plugins = api.get("/api/v1/plugins/ui")
        assert "plugins" in ui_plugins.json() and "themes" in ui_plugins.json()
        api.post("/api/v1/admin/plugins/reload")
        api.put("/api/v1/admin/plugins/metadata.douban/config", json={"config": {"enabled": False}})
        api.post("/api/v1/admin/plugins/example.hello-ui/restart")
        api.post("/api/v1/admin/plugins/example.hello-ui/disable")
        api.post("/api/v1/admin/plugins/example.hello-ui/enable")
        api.post("/api/v1/admin/plugins/example.hello-ui/restart")

        api.get("/api/v1/admin/market", expect=(502, 200))
        api.post("/api/v1/admin/market/install", json={"pluginId": "example.missing"}, expect=(422, 404, 502))
        api.post("/api/v1/admin/market/update", json={"pluginId": "example.missing"}, expect=(422, 404, 502))
        api.post("/api/v1/admin/market/uninstall", json={"pluginId": "kinds.core"}, expect=422)

        # ---- RBAC: restricted library + parental max age ---------------------------------------
        photo_lib_id = libraries["photo"]["id"]
        api.patch(
            f"/api/v1/admin/libraries/{photo_lib_id}",
            json={"visibility": "restricted", "allowedUserIds": []},
        )
        guest_libs = api.get("/api/v1/libraries", user="guest").json()["items"]
        assert all(entry["id"] != photo_lib_id for entry in guest_libs)
        api.get(f"/api/v1/libraries/{photo_lib_id}/items", user="guest", expect=(403, 404))
        api.patch(
            f"/api/v1/admin/libraries/{photo_lib_id}",
            json={"visibility": "restricted", "allowedUserIds": [guest_id]},
        )
        guest_libs = api.get("/api/v1/libraries", user="guest").json()["items"]
        assert any(entry["id"] == photo_lib_id for entry in guest_libs)
        api.patch(
            f"/api/v1/admin/libraries/{photo_lib_id}",
            json={"visibility": "public", "allowedUserIds": []},
        )

        api.patch(f"/api/v1/admin/items/{movie['id']}", json={"ageRating": 18})
        api.patch("/api/v1/auth/me", user="guest", json={"preferences": {"parentalMaxAge": 12}})
        api.get(f"/api/v1/items/{movie['id']}", user="guest", expect=404)
        guest_search = api.get("/api/v1/search", params={"q": "系统测试", "limit": 50}, user="guest").json()[
            "items"
        ]
        assert all(entry["id"] != movie["id"] for entry in guest_search)
        api.patch("/api/v1/auth/me", user="guest", json={"preferences": {"parentalMaxAge": 0}})
        api.patch(f"/api/v1/admin/items/{movie['id']}", json={"ageRating": 0})

        # Path traversal attempts must not leak files
        for bad_path in (
            "/api/v1/media/images/..%2F..%2Fetc%2Fpasswd",
            "/api/v1/media/files/../../etc/passwd/stream",
            "/..%2F..%2Fetc/passwd",
        ):
            # API paths must 4xx; unknown SPA-looking paths may return index HTML but never file contents.
            expected = (400, 404, 422) if bad_path.startswith("/api/") else (200, 400, 404, 422)
            response = api.get(bad_path, expect=expected)
            assert "root:" not in response.text
            if response.status_code == 200 and bad_path.startswith("/api/"):
                raise SystemTestFailure(f"traversal path unexpectedly succeeded: {bad_path}")

        # ---- RBAC replay: every admin request without auth / with guest token ------------------
        admin_ops = {
            (method.upper(), template)
            for template, ops in api.openapi["paths"].items()
            if template.startswith("/api/v1/admin/")
            for method in ops
        }
        results.metrics["adminOperations"] = len(admin_ops)
        admin_covered = {op for op in results.covered if op[1].startswith("/api/v1/admin/")}
        missing_admin = sorted(admin_ops - admin_covered)
        if missing_admin:
            raise SystemTestFailure(f"admin operations not covered in live run: {missing_admin}")
        # Deduplicate equivalent admin calls before replaying the permission matrix.
        replay_keys: set[tuple[str, str]] = set()
        replay: list[tuple[str, str, dict[str, Any]]] = []
        for method, path, kwargs in results.admin_requests:
            key = (method, path)
            if key in replay_keys:
                continue
            replay_keys.add(key)
            replay.append((method, path, kwargs))
        for method, path, kwargs in replay:
            api.call(method, path, user=None, expect=401, record_admin=False, **kwargs)
            api.call(method, path, user="guest", expect=403, record_admin=False, **kwargs)
        results.metrics["rbacAdminChecks"] = len(replay) * 2

        # Protected user endpoints without auth
        for path in (
            "/api/v1/me/home",
            "/api/v1/me/favorites",
            "/api/v1/me/history",
            "/api/v1/me/collections",
            "/api/v1/me/subscriptions",
            "/api/v1/libraries",
            f"/api/v1/items/{movie['id']}",
            "/api/v1/playback/profiles",
        ):
            api.get(path, user=None, expect=401, record_admin=False)

        # ---- load / concurrency test -----------------------------------------------------------
        results.metrics["load"] = run_load_test(api, movie, movie_lib, file_id)

        # ---- full OpenAPI coverage check --------------------------------------------------------
        uncovered = sorted(total_operations - results.covered)
        results.metrics["coveredOperations"] = len(results.covered & total_operations)
        results.metrics["uncoveredOperations"] = [f"{m} {p}" for m, p in uncovered]
        if uncovered:
            raise SystemTestFailure(f"uncovered OpenAPI operations: {results.metrics['uncoveredOperations']}")

        # ---- backup / restore / restart --------------------------------------------------------
        results.metrics["backupRestore"] = test_backup_restore(api, server, workdir)

        results.metrics["serverLogTail"] = server.log_path.read_text(encoding="utf-8", errors="replace")[
            -500:
        ]
        return results
    finally:
        if api is not None:
            api.close()
        if restored is not None:
            restored.stop()
        server.stop()
        if os.environ.get("SYSTEM_TEST_KEEP") != "1":
            shutil.rmtree(workdir, ignore_errors=True)


def run_load_test(api: Api, movie: dict[str, Any], library_id: str, file_id: str) -> dict[str, Any]:
    import threading
    from concurrent.futures import ThreadPoolExecutor

    headers = {"Authorization": f"Bearer {api.tokens['admin']}"}
    base = api.base_url
    local = threading.local()

    def client() -> httpx.Client:
        if not hasattr(local, "client"):
            local.client = httpx.Client(base_url=base, headers=headers, timeout=30.0)
        return local.client

    def fetch(spec: tuple[str, str, Any]) -> tuple[str, int, float]:
        kind, path, body = spec
        started = time.perf_counter()
        response = client().get(path) if kind == "GET" else client().post(path, json=body)
        elapsed = (time.perf_counter() - started) * 1000
        return path, response.status_code, elapsed

    paths = [
        "/api/v1/me/home",
        "/api/v1/search?q=%E7%B3%BB%E7%BB%9F%E6%B5%8B%E8%AF%95",
        f"/api/v1/libraries/{library_id}/items?page_size=20",
        f"/api/v1/items/{movie['id']}",
    ]
    specs: list[tuple[str, str, Any]] = [("GET", paths[index % len(paths)], None) for index in range(120)]
    specs += [
        (
            "POST",
            "/api/v1/playback/progress",
            {
                "itemId": movie["id"],
                "fileId": file_id,
                "positionMs": 100 + index * 10,
                "durationMs": 1600,
                "finished": False,
            },
        )
        for index in range(20)
    ]
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=20) as pool:
        responses = list(pool.map(fetch, specs))
    elapsed = time.perf_counter() - started
    bad = [f"{path} → {status}" for path, status, _ in responses if status >= 400]
    if bad:
        raise SystemTestFailure(f"load test failures: {bad[:10]}")
    latencies = sorted(elapsed_ms for _, _, elapsed_ms in responses)
    p95_index = min(len(latencies) - 1, int(len(latencies) * 0.95))
    metrics = {
        "requests": len(specs),
        "concurrency": 20,
        "totalSeconds": round(elapsed, 3),
        "requestsPerSecond": round(len(specs) / max(elapsed, 1e-6), 1),
        "p50Ms": round(statistics.median(latencies), 1),
        "p95Ms": round(latencies[p95_index], 1),
        "maxMs": round(max(latencies), 1),
    }
    if metrics["p95Ms"] > 2000 or metrics["maxMs"] > 6000:
        raise SystemTestFailure(f"load latency too high: {metrics}")
    # The final write is deterministic and must be visible through the item detail endpoint.
    api.post(
        "/api/v1/playback/progress",
        json={"itemId": movie["id"], "fileId": file_id, "positionMs": 1234, "durationMs": 1600},
    )
    detail = api.get(f"/api/v1/items/{movie['id']}").json()["item"]
    if detail["progress"]["positionMs"] != 1234:
        raise SystemTestFailure(f"progress not persisted after concurrent load: {detail.get('progress')}")
    # Concurrent scan + reads (SQLite WAL mixed read/write)
    scan_job = api.post(f"/api/v1/admin/libraries/{library_id}/scan", json={"full": False}).json()["jobId"]
    for _ in range(15):
        api.get("/api/v1/me/home")
        api.get("/api/v1/search", params={"q": "系统"})
    job = wait_job(api, scan_job)
    if job["status"] != "succeeded":
        raise SystemTestFailure(f"rescan during load failed: {job}")
    metrics["concurrentScan"] = "succeeded"
    return metrics


def test_backup_restore(api: Api, server: SoluneServer, workdir: Path) -> dict[str, Any]:
    server.stop()
    backup_dir = workdir / "restored-data"
    backup_dir.mkdir(parents=True, exist_ok=True)
    source_db = server.data_dir / "solune.db"
    target_db = backup_dir / "solune.db"
    # Use SQLite's online backup API so WAL contents are included consistently.
    with (
        contextlib.closing(sqlite3.connect(source_db)) as src,
        contextlib.closing(sqlite3.connect(target_db)) as dst,
    ):
        src.backup(dst)
    secret = server.data_dir / "secrets.key"
    if secret.is_file():
        shutil.copy2(secret, backup_dir / "secrets.key")
    restored_port = free_port()
    restored = SoluneServer(data_dir=backup_dir, port=restored_port, with_frontends=False)
    restored.start()
    try:
        client = httpx.Client(base_url=restored.base_url, timeout=15.0)
        try:
            login = client.post(
                "/api/v1/auth/login",
                json={"username": ADMIN["username"], "password": ADMIN["password"]},
            )
            if login.status_code != 200:
                raise SystemTestFailure(f"login on restored backup failed: {login.text}")
            headers = {"Authorization": f"Bearer {login.json()['accessToken']}"}
            libs = client.get("/api/v1/libraries", headers=headers)
            if libs.status_code != 200:
                raise SystemTestFailure(f"libraries after restore failed: {libs.text}")
            names = {entry["name"] for entry in libs.json()["items"]}
            if "系统测试电影库（已更新）" not in names:
                raise SystemTestFailure(f"restored data missing libraries: {names}")
            audits = client.get("/api/v1/admin/audit-logs", headers=headers)
            if audits.status_code != 200 or audits.json()["total"] == 0:
                raise SystemTestFailure("audit logs missing after restore")
        finally:
            client.close()
    finally:
        restored.stop()
    # Bring the primary server back for any cleanup/log consistency checks.
    server.start()
    return {"restored": True, "libraries": "preserved", "auditLogs": "preserved"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Solune full live system test")
    parser.add_argument("--report", type=Path, default=None, help="write JSON report to this path")
    parser.add_argument("--no-frontends", action="store_true", help="skip frontend dist paths")
    args = parser.parse_args()
    started = time.time()
    results = Results()
    try:
        run_system_test(results=results, keep_frontends=not args.no_frontends)
        outcome = "passed"
        error = ""
    except Exception as exc:  # report every failure clearly
        outcome = "failed"
        error = f"{type(exc).__name__}: {exc}"
        print(f"\nSYSTEM TEST FAILED: {error}", file=sys.stderr)
    duration = round(time.time() - started, 2)
    report = {
        "outcome": outcome,
        "durationSeconds": duration,
        "checks": results.checks,
        "requests": results.requests,
        "metrics": results.metrics,
        "error": error,
    }
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if outcome == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
