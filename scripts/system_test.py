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
import base64
import contextlib
import hashlib
import io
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
import threading
import time
import zipfile
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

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
        extra_env: dict[str, str] | None = None,
        server_impl: str = "uvicorn",
    ) -> None:
        self.data_dir = data_dir
        self.port = port
        self.base_path = base_path
        self.with_frontends = with_frontends
        self.extra_env = dict(extra_env or {})
        self.server_impl = server_impl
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
        if self.server_impl != "uvicorn":
            cmd += ["--server", self.server_impl]
        if self.with_frontends:
            web_dist = REPO / "frontend" / "web" / "dist"
            admin_dist = REPO / "frontend" / "admin" / "dist"
            if (web_dist / "index.html").is_file():
                cmd += ["--web-dist", str(web_dist)]
            if (admin_dist / "index.html").is_file():
                cmd += ["--admin-dist", str(admin_dist)]
        env = {
            **{key: value for key, value in os.environ.items() if not key.startswith("SOLUNE_")},
            "SOLUNE_BASE_PATH": self.base_path,
            "SOLUNE_CAST_ENABLED": "false",
            "SOLUNE_TRANSCODE_IDLE_SECONDS": "20",
            "SOLUNE_ALLOW_PRIVATE_METADATA_IMAGES": "true",
            "SOLUNE_MARKET_URLS": "[]",
            "SOLUNE_MARKET_MIRRORS": "[]",
            **self.extra_env,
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


class FakeServices:
    """Local HTTP server implementing WebDAV + third-party plugin endpoints for live tests."""

    def __init__(self, media: dict[str, Path]) -> None:
        self.port = free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.files: dict[str, bytes] = {}
        self.hooks: list[dict[str, Any]] = []
        self.lock = threading.Lock()
        movie_dir = media["movies"] / "系统测试电影 (2024)"
        movie_file = next(movie_dir.glob("*.mp4"))
        movie_bytes = movie_file.read_bytes()
        poster_bytes = (movie_dir / "poster.jpg").read_bytes()
        photo_bytes = (media["photos"] / "系统测试相册" / "01.jpg").read_bytes()
        self.image_bytes = poster_bytes
        self.avatar_bytes = photo_bytes
        remote_root = "/dav/Movies/远程测试电影 (2024)"
        self.files[f"{remote_root}/远程测试电影.2024.mp4"] = movie_bytes
        self.files[f"{remote_root}/movie.nfo"] = (
            '<?xml version="1.0" encoding="UTF-8"?>\n<movie>'
            "<title>远程 NFO 电影</title><year>2024</year><rating>7.9</rating>"
            "<plot>来自 WebDAV 远程存储的电影。</plot><genre>科幻</genre>"
            "</movie>\n"
        ).encode()
        self.files[f"{remote_root}/poster.jpg"] = poster_bytes
        self.files["/files/test.zh.srt"] = ("1\n00:00:00,100 --> 00:00:01,300\n在线下载字幕\n").encode()
        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), self._make_handler())
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def proxy_url(self) -> str:
        return self.base_url

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self.server.shutdown()
        with contextlib.suppress(Exception):
            self.server.server_close()
        with contextlib.suppress(Exception):
            self.thread.join(timeout=3)

    def _make_handler(self):
        service = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args: Any) -> None:
                pass

            def _read_body(self) -> bytes:
                length = int(self.headers.get("Content-Length") or 0)
                return self.rfile.read(length) if length > 0 else b""

            def _send(
                self,
                status: int,
                body: bytes,
                content_type: str = "application/json; charset=utf-8",
                extra_headers: dict[str, str] | None = None,
            ) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                for key, value in (extra_headers or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def _json(self, payload: Any, status: int = 200) -> None:
                self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"))

            def do_GET(self) -> None:
                service._dispatch(self, "GET", b"")

            def do_POST(self) -> None:
                service._dispatch(self, "POST", self._read_body())

            def do_PROPFIND(self) -> None:
                service._dispatch(self, "PROPFIND", self._read_body())

        return Handler

    def _xml_response(self, entries: list[str]) -> bytes:
        xml = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<d:multistatus xmlns:d="DAV:">' + "".join(entries) + "</d:multistatus>"
        )
        return xml.encode("utf-8")

    def _webdav_propfind(self, path: str, depth: str) -> tuple[int, bytes]:
        decoded = unquote(path)
        is_file = decoded in self.files
        rel = decoded[len("/dav") :].strip("/")
        prefix = f"/dav/{rel}/" if rel else "/dav/"
        children = [key for key in self.files if key.startswith(prefix)]
        is_dir = bool(prefix) and (not rel or any(key.startswith(prefix) for key in self.files))
        if not is_file and not is_dir:
            return 404, b""
        modified = "Wed, 21 Oct 2025 07:28:00 GMT"
        entries: list[str] = []
        if is_file:
            entries.append(
                "<d:response><d:href>"
                + quote(decoded)
                + "</d:href><d:propstat><d:prop><d:resourcetype/>"
                + f"<d:getcontentlength>{len(self.files[decoded])}</d:getcontentlength>"
                + f"<d:getlastmodified>{modified}</d:getlastmodified>"
                + "</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
            )
            return 207, self._xml_response(entries)
        dir_href = quote(prefix)
        entries.append(
            "<d:response><d:href>"
            + dir_href
            + "</d:href><d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype>"
            + f"<d:getlastmodified>{modified}</d:getlastmodified>"
            + "</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
        )
        if depth != "0":
            seen_dirs: set[str] = set()
            for key in children:
                remainder = key[len(prefix) :]
                if "/" in remainder:
                    name = remainder.split("/", 1)[0]
                    if name in seen_dirs:
                        continue
                    seen_dirs.add(name)
                    entries.append(
                        "<d:response><d:href>"
                        + quote(prefix + name + "/")
                        + "</d:href><d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype>"
                        + f"<d:getlastmodified>{modified}</d:getlastmodified>"
                        + "</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
                    )
                else:
                    entries.append(
                        "<d:response><d:href>"
                        + quote(key)
                        + "</d:href><d:propstat><d:prop><d:resourcetype/>"
                        + f"<d:getcontentlength>{len(self.files[key])}</d:getcontentlength>"
                        + f"<d:getlastmodified>{modified}</d:getlastmodified>"
                        + "</d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
                    )
        return 207, self._xml_response(entries)

    def _dispatch(self, handler: Any, method: str, body: bytes) -> None:
        parsed = urlparse(handler.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        if method == "GET" and path in self.files and not path.endswith(".json"):
            data = self.files[path]
            ctype = "image/jpeg" if path.lower().endswith((".jpg", ".jpeg")) else "application/octet-stream"
            if path.endswith((".srt", ".vtt", ".txt")):
                ctype = "text/plain; charset=utf-8"
            handler._send(200, data, ctype)
            return
        if path.startswith("/dav"):
            if method == "PROPFIND":
                depth = handler.headers.get("Depth") or "0"
                status, payload = self._webdav_propfind(path, depth)
                handler._send(status, payload, "application/xml; charset=utf-8")
                return
            if method == "GET":
                data = self.files.get(path)
                if data is None:
                    handler._send(404, b"not found", "text/plain")
                    return
                ctype = (
                    "image/jpeg" if path.lower().endswith((".jpg", ".jpeg")) else "application/octet-stream"
                )
                handler._send(200, data, ctype)
                return
        if path == "/hook" and method == "POST":
            try:
                payload = json.loads(body.decode("utf-8") or "{}")
            except ValueError:
                payload = {}
            with self.lock:
                self.hooks.append(payload)
            handler._json({"ok": True})
            return
        if path.startswith("/images/") or path.startswith("/tmdb-images/"):
            if "avatar" in path:
                handler._send(200, self.avatar_bytes, "image/jpeg")
            else:
                handler._send(200, self.image_bytes, "image/jpeg")
            return
        if path.startswith("/market/") and method == "GET":
            data = self.files.get(path)
            if data is None:
                handler._send(404, b"not found", "text/plain")
                return
            ctype = "application/json" if path.endswith(".json") else "application/zip"
            handler._send(200, data, ctype)
            return
        if path == "/bangumi/v0/search/subjects" and method == "POST":
            try:
                keyword = str(json.loads(body.decode("utf-8") or "{}").get("keyword") or "")
            except ValueError:
                keyword = ""
            rows: list[dict[str, Any]] = []
            if "待确认匹配" in keyword:
                rows = [
                    {
                        "id": 502,
                        "name": "Unrelated Candidate A",
                        "name_cn": "完全不相关的候选甲",
                        "date": "1900-01-01",
                        "summary": "低置信度候选",
                        "images": {},
                    }
                ]
            elif "待确认忽略" in keyword:
                rows = [
                    {
                        "id": 503,
                        "name": "Unrelated Candidate B",
                        "name_cn": "完全不相关的候选乙",
                        "date": "1900-01-01",
                        "summary": "低置信度候选",
                        "images": {},
                    }
                ]
            elif "插件测试电影" in keyword:
                rows = [
                    {
                        "id": 501,
                        "name": "Plugin Test Movie",
                        "name_cn": "插件测试电影",
                        "date": "2024-05-01",
                        "summary": "Bangumi 候选",
                        "images": {"large": f"{self.base_url}/images/bangumi.jpg"},
                    }
                ]
            handler._json({"data": rows})
            return
        if path.startswith("/bangumi/v0/subjects/") and method == "GET":
            subject_id = path.rsplit("/", 1)[-1]
            names = {
                "501": ("Bangumi 更新电影", "Plugin Test Movie", "2024-05-01", "Bangumi 插件测试简介", 8.7),
                "502": ("匹配成功电影", "Matched Movie", "2024-07-01", "通过待确认队列匹配。", 7.5),
                "503": ("忽略候选也不应应用", "Ignored Movie", "2024-08-01", "不应被应用。", 6.0),
            }
            if subject_id not in names:
                handler._send(404, b"")
                return
            title_cn, title_orig, date, summary, score = names[subject_id]
            handler._json(
                {
                    "id": int(subject_id),
                    "name": title_orig,
                    "name_cn": title_cn,
                    "date": date,
                    "summary": summary,
                    "rating": {"score": score},
                    "tags": [{"name": "科幻"}, {"name": "测试"}],
                    "images": {"large": f"{self.base_url}/images/bangumi-{subject_id}.jpg"},
                }
            )
            return
        if path == "/bangumi/v0/episodes" and method == "GET":
            handler._json({"data": []})
            return
        if path == "/ai/v1/chat/completions" and method == "POST":
            try:
                messages = json.loads(body.decode("utf-8") or "{}").get("messages") or []
            except ValueError:
                messages = []
            system = str(messages[0].get("content") if messages else "")
            if "搜索助手" in system:
                content = json.dumps(
                    {
                        "keywords": ["插件测试电影"],
                        "kinds": ["movie"],
                        "genres": [],
                        "yearFrom": 2020,
                        "yearTo": None,
                        "explanation": "AI 理解：找到插件测试电影",
                    },
                    ensure_ascii=False,
                )
            elif "字幕翻译" in system:
                content = "WEBVTT\n\n00:00:00.100 --> 00:00:01.300\nAI translated subtitle\n"
            else:
                content = "{}"
            handler._json({"choices": [{"message": {"content": content}}]})
            return
        if path == "/dandanplay/api/v2/search/episodes" and method == "GET":
            if not handler.headers.get("X-AppId") or not handler.headers.get("X-Signature"):
                handler._json({"error": "missing auth"}, status=403)
                return
            handler._json({"animes": [{"episodes": [{"episodeId": 777, "episodeTitle": "第1集"}]}]})
            return
        if path.startswith("/dandanplay/api/v2/comment/") and method == "GET":
            handler._json(
                {
                    "comments": [
                        {"cid": 1, "p": "0.1,1,16777215,1", "m": "弹幕一"},
                        {"cid": 2, "p": "0.1,1,16777215,2", "m": "弹幕一"},
                        {"cid": 3, "p": "1.2,1,16711680,3", "m": "弹幕二"},
                    ]
                }
            )
            return
        if path == "/opensubtitles/api/v1/subtitles" and method == "GET":
            handler._json(
                {
                    "data": [
                        {
                            "attributes": {
                                "language": "zh-cn",
                                "release": "系统测试剧集.S01E01",
                                "download_count": 42,
                                "feature_details": {"title": "系统测试剧集"},
                                "files": [
                                    {
                                        "file_id": 9001,
                                        "file_name": "test.zh.srt",
                                    }
                                ],
                            }
                        }
                    ]
                }
            )
            return
        if path == "/opensubtitles/api/v1/download" and method == "POST":
            handler._json(
                {
                    "link": f"{self.base_url}/files/test.zh.srt",
                    "file_name": "test.zh.srt",
                }
            )
            return
        if path == "/tmdb/3/search/movie" and method == "GET":
            q = str((query.get("query") or [""])[0])
            if "TMDB" not in q:
                handler._json({"results": []})
                return
            handler._json(
                {
                    "results": [
                        {
                            "id": 601,
                            "title": "TMDB 插件电影",
                            "original_title": "TMDB Plugin Movie",
                            "release_date": "2024-06-01",
                            "overview": "TMDB 简介",
                            "poster_path": "/poster.jpg",
                            "backdrop_path": "/backdrop.jpg",
                            "popularity": 80,
                        }
                    ]
                }
            )
            return
        if path == "/tmdb/3/search/tv" and method == "GET":
            handler._json({"results": []})
            return
        if path == "/tmdb/3/movie/601" and method == "GET":
            handler._json(
                {
                    "id": 601,
                    "title": "TMDB 插件电影",
                    "original_title": "TMDB Plugin Movie",
                    "release_date": "2024-06-01",
                    "overview": "TMDB 完整简介",
                    "poster_path": "/poster.jpg",
                    "backdrop_path": "/backdrop.jpg",
                    "genres": [{"name": "科幻"}, {"name": "冒险"}],
                    "production_countries": [{"name": "中国大陆"}],
                    "credits": {
                        "cast": [
                            {
                                "name": "TMDB 演员",
                                "character": "主角",
                                "profile_path": "/avatar.jpg",
                            }
                        ],
                        "crew": [{"name": "TMDB 导演", "job": "Director"}],
                    },
                    "external_ids": {"imdb_id": "tt601"},
                    "images": {
                        "logos": [
                            {
                                "file_path": "/logo.png",
                                "iso_639_1": "zh",
                                "vote_average": 9.0,
                            }
                        ]
                    },
                    "keywords": {"keywords": [{"name": "太空"}]},
                    "networks": [],
                    "production_companies": [{"name": "测试影业"}],
                    "spoken_languages": [{"english_name": "Mandarin"}],
                    "tagline": "测试标语",
                    "homepage": "https://example.invalid/tmdb",
                    "status": "Released",
                    "budget": 1000,
                    "revenue": 2000,
                    "runtime": 100,
                    "vote_average": 8.4,
                    "content_ratings": {"results": [{"iso_3166_1": "US", "rating": "R"}]},
                    "seasons": [],
                }
            )
            return
        if path == "/douban/j/subject_suggest" and method == "GET":
            q = str((query.get("q") or [""])[0])
            rows = []
            if "豆瓣插件电影" in q:
                rows = [
                    {
                        "id": "701",
                        "title": "豆瓣插件电影",
                        "sub_title": "Douban Plugin Movie",
                        "year": "2024",
                        "img": f"{self.base_url}/images/douban.jpg",
                        "type": "movie",
                    }
                ]
            handler._json(rows)
            return
        if path.startswith("/douban/subject/") and method == "GET":
            if path.rstrip("/").endswith("/701"):
                html = (
                    "<html><head>"
                    f'<meta property="og:image" content="{self.base_url}/images/douban.jpg" />'
                    "</head><body>"
                    '<span property="v:itemreviewed"> 豆瓣插件电影 </span>'
                    '<span class="year">(2024)</span>'
                    '<strong property="v:average"> 8.8 </strong>'
                    '<span property="v:summary"> 豆瓣插件测试简介。 </span>'
                    '<span property="v:genre">剧情</span>'
                    '<span class="pl">制片国家/地区:</span> 中国大陆<br/>'
                    '<span property="v:initialReleaseDate" content="2024-03-01">2024-03-01</span>'
                    '<span property="v:runtime" content="110">110分钟</span>'
                    '<a rel="v:directedBy">豆瓣导演</a>'
                    '<a rel="v:starring">豆瓣演员</a>'
                    '<span class="pl">IMDb:</span> tt701<br/>'
                    "</body></html>"
                )
                handler._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
                return
            handler._send(404, b"")
            return
        handler._send(404, b"not found", "text/plain")

    def configure_market(self) -> str:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        private_key = Ed25519PrivateKey.generate()
        public_b64 = base64.b64encode(
            private_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        ).decode("ascii")
        entries: list[dict[str, Any]] = []
        for version, comment in (("1.0.0", "进程插件弹幕"), ("2.0.0", "进程插件弹幕 v2")):
            manifest = "\n".join(
                [
                    "[plugin]",
                    'id = "acme.process-danmaku"',
                    'name = "进程弹幕插件"',
                    f'version = "{version}"',
                    'solune_api = ">=1.0,<2.0"',
                    'type = ["code"]',
                    'runtime = "process"',
                    'description = "测试用进程外弹幕插件"',
                    "",
                    "[process]",
                    f'command = [{json.dumps(sys.executable)}, "worker.py"]',
                    'sandbox = "auto"',
                    "memory_mb = 256",
                    "max_processes = 16",
                    "max_files = 128",
                    "",
                    "[[capabilities]]",
                    'point = "danmaku.provider"',
                    'name = "process-danmaku"',
                    "priority = 90",
                    "",
                ]
            )
            worker = (
                "import json, sys\n"
                f"VERSION = {json.dumps(version)}\n"
                f"COMMENT = {json.dumps(comment, ensure_ascii=False)}\n"
                "for line in sys.stdin:\n"
                "    line = line.strip()\n"
                "    if not line:\n"
                "        continue\n"
                "    try:\n"
                "        request = json.loads(line)\n"
                "    except Exception:\n"
                "        continue\n"
                "    method = request.get('method')\n"
                "    if method == 'ping':\n"
                "        result = {'ok': True, 'version': VERSION}\n"
                "    elif method == 'fetch_comments':\n"
                "        result = [{'time': 0.5, 'mode': 1, 'color': 16711680, 'text': COMMENT}]\n"
                "    elif method == 'on_event':\n"
                "        result = True\n"
                "    elif method == 'search_subtitles':\n"
                "        result = []\n"
                "    else:\n"
                "        result = None\n"
                "    print(json.dumps({'id': request.get('id'), 'result': result}, ensure_ascii=False), flush=True)\n"
            )
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("solune-plugin.toml", manifest)
                archive.writestr("worker.py", worker)
            data = buffer.getvalue()
            sha = hashlib.sha256(data).hexdigest()
            filename = f"acme-process-danmaku-{version}.zip"
            self.files[f"/market/packages/{filename}"] = data
            entry: dict[str, Any] = {
                "id": "acme.process-danmaku",
                "version": version,
                "name": "进程弹幕插件",
                "description": "测试用进程外弹幕插件",
                "type": ["code"],
                "authors": ["System Test"],
                "license": "MIT",
                "download_url": f"{self.base_url}/market/packages/{filename}",
                "filename": filename,
                "sha256": sha,
            }
            message = f"{entry['id']}:{entry['version']}:{sha}".encode()
            entry["signature"] = base64.b64encode(private_key.sign(message)).decode("ascii")
            entries.append(entry)
        index = {"name": "系统测试插件市场", "version": 1, "plugins": entries}
        self.files["/market/index.json"] = json.dumps(index, ensure_ascii=False).encode("utf-8")
        return public_b64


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


def plugin_config(api: Api, plugin_id: str, config: dict[str, Any]) -> None:
    api.put(f"/api/v1/admin/plugins/{plugin_id}/config", json={"config": config})


def wait_until(predicate: Any, *, timeout: float = 10.0, interval: float = 0.1, description: str = "") -> Any:
    deadline = time.time() + timeout
    last: Any = None
    while time.time() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(interval)
    raise SystemTestFailure(f"timed out waiting for {description or 'condition'}: {last!r}")


def scan_new_library(
    api: Api, name: str, kind: str, paths: list[dict[str, Any]], *, expect_failed: int = 0
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    created = api.post(
        "/api/v1/admin/libraries",
        json={"name": name, "kind": kind, "paths": paths},
    ).json()["library"]
    result = scan_library(api, created["id"])
    if result["failed"] != expect_failed:
        raise SystemTestFailure(f"library scan {name} failed: {result}")
    items = api.get(f"/api/v1/libraries/{created['id']}/items", params={"page_size": 100}).json()["items"]
    return created, items


def recv_party_message(socket: Any, wanted: str, timeout: float = 6.0) -> dict[str, Any]:
    return recv_party_until(socket, wanted, lambda _message: True, timeout=timeout)


def recv_party_until(socket: Any, wanted: str, predicate: Any, timeout: float = 6.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    seen: list[str] = []
    while time.time() < deadline:
        try:
            raw = socket.recv(timeout=max(0.1, deadline - time.time()))
        except TimeoutError:
            continue
        message = json.loads(raw)
        seen.append(str(message.get("type")))
        if message.get("type") == wanted and predicate(message):
            return message
    raise SystemTestFailure(f"no matching {wanted!r} party message; saw {seen}")


def run_party_websocket_test(api: Api, room_id: str, host_id: str, guest_name: str) -> None:
    from websockets.sync.client import connect

    ws_base = api.base_url.replace("http://", "ws://", 1)
    host_ticket = api.post("/api/v1/ws/ticket").json()["ticket"]
    guest_ticket = api.post("/api/v1/ws/ticket", user="guest").json()["ticket"]
    with (
        connect(
            f"{ws_base}/api/v1/party/{room_id}/ws?ticket={quote(host_ticket)}", open_timeout=5, proxy=None
        ) as host_ws,
        connect(
            f"{ws_base}/api/v1/party/{room_id}/ws?ticket={quote(guest_ticket)}", open_timeout=5, proxy=None
        ) as guest_ws,
    ):
        host_state = recv_party_message(host_ws, "state")
        assert host_state["roomId"] == room_id and host_state["hostId"] == host_id
        guest_state = recv_party_message(guest_ws, "state")
        assert guest_state["roomId"] == room_id and len(guest_state["members"]) >= 2
        members_msg = recv_party_until(
            host_ws, "members", lambda message: len(message.get("members") or []) >= 2
        )
        assert len(members_msg["members"]) >= 2
        # Guest controls are rejected with a structured error.
        guest_ws.send(json.dumps({"type": "control", "action": "play", "positionMs": 100}))
        error = recv_party_message(guest_ws, "error")
        assert error["code"] == "not_host"
        # Host playback control broadcasts sync to everyone.
        host_ws.send(json.dumps({"type": "control", "action": "play", "positionMs": 1234}))
        host_sync = recv_party_message(host_ws, "sync")
        guest_sync = recv_party_message(guest_ws, "sync")
        assert host_sync["paused"] is False and guest_sync["paused"] is False
        assert abs(int(guest_sync["positionMs"]) - 1234) < 3000
        assert guest_sync["hostId"] == host_id
        # Chat is broadcast to all members and persisted in the snapshot.
        guest_ws.send(json.dumps({"type": "chat", "text": "  大家好  一起看  "}))
        chat_host = recv_party_message(host_ws, "chat")
        chat_guest = recv_party_message(guest_ws, "chat")
        assert chat_host["text"] == "大家好 一起看" and chat_host["name"] == guest_name
        assert chat_guest["text"] == "大家好 一起看"
        # Ping/pong keeps long-lived rooms alive.
        guest_ws.send(json.dumps({"type": "ping"}))
        assert recv_party_message(guest_ws, "pong")["type"] == "pong"
        snapshot = api.get(f"/api/v1/party/{room_id}", user="guest").json()["room"]
        assert any(entry["text"] == "大家好 一起看" for entry in snapshot["chats"])
        assert len(snapshot["members"]) >= 2


# --------------------------------------------------------------------------- #
# Main system test flow
# --------------------------------------------------------------------------- #


def run_system_test(*, results: Results, keep_frontends: bool = True) -> Results:
    workdir = Path(tempfile.mkdtemp(prefix="solune-system-"))
    data_dir = workdir / "data"
    media = generate_media(workdir / "media")
    fake = FakeServices(media)
    market_public_key = fake.configure_market()
    port = free_port()
    server = SoluneServer(
        data_dir=data_dir,
        port=port,
        with_frontends=keep_frontends,
        extra_env={
            "SOLUNE_MARKET_URLS": json.dumps([f"{fake.base_url}/market/index.json"]),
            "SOLUNE_MARKET_MIRRORS": "[]",
            "SOLUNE_MARKET_PUBLIC_KEY": market_public_key,
        },
    )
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
        assert status.json()["allowRegistration"] is False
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
        # Keep the run deterministic/offline: the experimental Douban provider must not hit the network.
        plugin_config(api, "metadata.douban", {"enabled": False})
        api.get("/api/v1/auth/me")
        api.patch("/api/v1/auth/me", json={"preferences": {"theme": "dark"}})
        # Self-registration is disabled by default and can not bypass the initial admin setup.
        register_disabled = api.post(
            "/api/v1/auth/register",
            user=None,
            json={"username": "self-register", "password": "self-register-pass"},
            expect=403,
        )
        assert register_disabled.json()["error"]["code"] == "registration_disabled"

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
        assistant = api.post("/api/v1/search/assistant", json={"q": "2020 年之后的科幻电影"}).json()
        assert assistant["query"] and assistant["interpretation"]["provider"] == "local"

        # ---- skip marks + auto detection + danmaku ---------------------------------------------
        api.get(f"/api/v1/items/{episode['id']}/skip-marks")
        saved_mark = api.put(
            f"/api/v1/items/{episode['id']}/skip-marks/intro",
            json={"startMs": 100, "endMs": 900},
        ).json()
        assert saved_mark["intro"] == {"startMs": 100, "endMs": 900}
        # Episodes inherit marks stored on the series target.
        sibling_marks = api.get(f"/api/v1/items/{episodes[1]['id']}/skip-marks").json()
        assert sibling_marks["targetId"] == saved_mark["targetId"]
        assert sibling_marks["intro"] == {"startMs": 100, "endMs": 900}
        api.delete(f"/api/v1/items/{episode['id']}/skip-marks/intro")
        auto_marks = api.post(f"/api/v1/items/{episode['id']}/skip-marks/auto")
        detection = auto_marks.json()["detection"]
        assert {"intro", "outro", "episodes", "notes"} <= set(detection)
        danmaku_empty = api.get(f"/api/v1/items/{episode['id']}/danmaku", params={"refresh": "false"})
        assert danmaku_empty.json()["count"] == 0

        # ---- playback: direct, remux HLS, progress, subtitles, media ---------------------------
        profiles = api.get("/api/v1/playback/profiles").json()["items"]
        assert {"auto", "1080p", "720p", "480p"} <= {entry["id"] for entry in profiles}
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
        segment_names = [name for name in re.findall(r"[^\s#]+\.m4s", playlist.text)]
        if segment_names:
            segment = api.get(hls_url.rsplit("/", 1)[0] + "/" + segment_names[0], user=None)
            assert segment.status_code == 200 and len(segment.content) > 0
        # Active transcode sessions surface in admin overview/system stats.
        system_live = api.get("/api/v1/admin/system").json()
        assert system_live["transcode"]["maxConcurrent"] >= 1
        overview_live = api.get("/api/v1/admin/overview").json()
        assert "activeSessions" in overview_live
        api.post(f"/api/v1/playback/sessions/{session_id}/stop")
        api.get(hls_url, user=None, expect=404)
        # Explicit quality preference selects the requested transcode profile.
        profiled = api.post(
            "/api/v1/playback/decide",
            json={
                "itemId": remux_movie["id"],
                "capabilities": {**remux_caps, "videoCodecs": ["vp9"]},
                "preferences": {"quality": "480p"},
            },
        ).json()
        assert profiled["mode"] == "transcode"
        assert profiled["profile"] and profiled["profile"]["id"] == "480p"
        assert profiled["profile"]["maxrateKbps"] == 1400
        if profiled.get("playbackId"):
            api.post(f"/api/v1/playback/sessions/{profiled['playbackId']}/stop")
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
        editor_view = api.get(f"/api/v1/me/collections/{collection['id']}", user="guest").json()["collection"]
        assert editor_view["role"] == "editor"
        editor_patch = api.patch(
            f"/api/v1/me/collections/{collection['id']}",
            user="guest",
            json={"name": "协作者改名片单", "description": "协作者可以编辑描述"},
        ).json()["collection"]
        assert editor_patch["name"] == "协作者改名片单" and editor_patch["role"] == "editor"
        editor_removed = api.delete(
            f"/api/v1/me/collections/{collection['id']}/items/{movie['id']}", user="guest"
        ).json()["collection"]
        assert all(entry["id"] != movie["id"] for entry in editor_removed["items"])
        restored_collection = api.post(
            f"/api/v1/me/collections/{collection['id']}/items",
            user="guest",
            json={"itemId": movie["id"]},
        ).json()["collection"]
        assert any(entry["id"] == movie["id"] for entry in restored_collection["items"])
        api.post(f"/api/v1/me/collections/{collection['id']}/share", user="guest", expect=403)
        api.delete(f"/api/v1/me/collections/{collection['id']}", user="guest", expect=403)
        api.post(
            f"/api/v1/me/collections/{collection['id']}/collaborators",
            user="guest",
            json={"username": ADMIN["username"]},
            expect=403,
        )
        api.delete(f"/api/v1/me/collections/{collection['id']}/collaborators/{guest_id}")
        api.get(f"/api/v1/me/collections/{collection['id']}", user="guest", expect=404)

        # ---- subscriptions ---------------------------------------------------------------------
        api.post("/api/v1/me/subscriptions", json={"seriesId": series_top["id"]})
        api.get("/api/v1/me/subscriptions")
        api.get(f"/api/v1/me/subscriptions/{series_top['id']}")
        api.delete(f"/api/v1/me/subscriptions/{series_top['id']}")

        # ---- party + WS ticket + casting -------------------------------------------------------
        room = api.post("/api/v1/party", json={"itemId": movie["id"]}).json()["room"]
        api.get(f"/api/v1/party/{room['roomId']}")
        run_party_websocket_test(api, room["roomId"], admin_payload["user"]["id"], "系统测试访客")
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

        # ---- live third-party plugin chains against local fake services -------------------------
        plugin_root = workdir / "plugin-media" / "movies"
        for folder_name, filename in (
            ("插件测试电影 (2024)", "插件测试电影.2024.1080p.mp4"),
            ("TMDB插件电影 (2024)", "TMDB插件电影.2024.1080p.mp4"),
            ("豆瓣插件电影 (2024)", "豆瓣插件电影.2024.1080p.mp4"),
            ("待确认匹配电影 (2024)", "待确认匹配电影.2024.1080p.mp4"),
            ("待确认忽略电影 (2024)", "待确认忽略电影.2024.1080p.mp4"),
        ):
            make_video(plugin_root / folder_name / filename, duration=1.0)

        plugin_config(
            api,
            "metadata.bangumi",
            {
                "enabled": True,
                "base_url": f"{fake.base_url}/bangumi",
                "access_token": "",
            },
        )
        _, plugin_movies = scan_new_library(
            api, "插件元数据电影库", "movie", [{"rootPath": str(plugin_root)}]
        )
        if len(plugin_movies) != 5:
            raise SystemTestFailure(f"expected 5 plugin test movies, got {len(plugin_movies)}")
        bangumi_item = next(
            (entry for entry in plugin_movies if entry["title"] == "Bangumi 更新电影"),
            None,
        )
        if bangumi_item is None:
            raise SystemTestFailure(f"Bangumi metadata not applied: {[i['title'] for i in plugin_movies]}")
        bangumi_detail = item_detail(api, bangumi_item["id"])
        assert bangumi_detail["ratings"].get("bangumi") == 8.7
        assert "Bangumi 插件测试简介" in bangumi_detail["overview"]
        assert "科幻" in bangumi_detail["tags"]
        assert bangumi_detail["externalIds"].get("bangumi") == "501"
        assert bangumi_detail["poster"]

        review_entries = api.get("/api/v1/admin/review").json()["items"]
        match_entry = next((e for e in review_entries if "待确认匹配电影" in e["item"]["title"]), None)
        ignore_entry = next((e for e in review_entries if "待确认忽略电影" in e["item"]["title"]), None)
        if match_entry is None or ignore_entry is None:
            raise SystemTestFailure(f"expected low-confidence review entries, got {review_entries}")
        assert match_entry["candidates"] and match_entry["candidates"][0]["score"] < 0.45
        matched = api.post(
            f"/api/v1/admin/items/{match_entry['item']['id']}/match",
            json={"candidateId": match_entry["candidates"][0]["id"]},
        ).json()
        assert matched["outcome"] == "applied" and matched["item"]["title"] == "匹配成功电影"
        api.post(f"/api/v1/admin/items/{ignore_entry['item']['id']}/ignore")
        ignored_detail = item_detail(api, ignore_entry["item"]["id"])
        assert ignored_detail["title"] == "待确认忽略电影" and ignored_detail["status"] == "ready"
        remaining_review = api.get("/api/v1/admin/review").json()["items"]
        assert not any(
            entry["item"]["id"] in {match_entry["item"]["id"], ignore_entry["item"]["id"]}
            for entry in remaining_review
        )

        plugin_config(
            api,
            "metadata.tmdb",
            {
                "language": "zh-CN",
                "api_key": "test-key",
                "access_token": "",
                "base_url": f"{fake.base_url}/tmdb/3",
                "image_base_url": f"{fake.base_url}/tmdb-images",
            },
        )
        tmdb_item = next((entry for entry in plugin_movies if "TMDB" in entry["title"]), None)
        if tmdb_item is None:
            raise SystemTestFailure("TMDB item missing")
        tmdb_result = api.post(f"/api/v1/admin/items/{tmdb_item['id']}/enrich").json()
        assert tmdb_result["outcome"] == "applied"
        tmdb_detail = item_detail(api, tmdb_item["id"])
        assert tmdb_detail["title"] == "TMDB 插件电影" and tmdb_detail["ratings"].get("tmdb") == 8.4
        assert tmdb_detail["extra"].get("tagline") == "测试标语"
        assert "太空" in (tmdb_detail["extra"].get("keywords") or [])
        assert tmdb_detail["ageRating"] == 18
        assert (
            tmdb_detail["externalIds"].get("imdb_id") or tmdb_detail["externalIds"].get("imdb")
        ) == "tt601"
        assert tmdb_detail["poster"] and tmdb_detail["backdrop"]
        actor = next((member for member in tmdb_detail["cast"] if member["name"] == "TMDB 演员"), None)
        if actor is None or not actor["avatar"]:
            raise SystemTestFailure(f"TMDB cast/avatar missing: {tmdb_detail['cast']}")

        plugin_config(
            api,
            "metadata.douban",
            {"enabled": True, "base_url": f"{fake.base_url}/douban"},
        )
        douban_item = next((entry for entry in plugin_movies if "豆瓣" in entry["title"]), None)
        if douban_item is None:
            raise SystemTestFailure("Douban item missing")
        douban_result = api.post(f"/api/v1/admin/items/{douban_item['id']}/enrich").json()
        assert douban_result["outcome"] == "applied"
        douban_detail = item_detail(api, douban_item["id"])
        assert douban_detail["ratings"].get("douban") == 8.8
        assert "豆瓣插件测试简介" in douban_detail["overview"]
        assert (
            douban_detail["externalIds"].get("imdb_id") or douban_detail["externalIds"].get("imdb")
        ) == "tt701"
        assert any(member["name"] == "豆瓣导演" for member in douban_detail["cast"])
        # Disable network metadata providers again for the remaining scans.
        plugin_config(api, "metadata.bangumi", {"enabled": False})
        plugin_config(api, "metadata.tmdb", {"api_key": "", "access_token": ""})
        plugin_config(api, "metadata.douban", {"enabled": False})

        # AI plugin: OpenAI-compatible local endpoint used for search + subtitle translation.
        plugin_config(
            api,
            "ai.openai",
            {
                "enabled": True,
                "base_url": f"{fake.base_url}/ai/v1",
                "api_key": "test-key",
                "model": "fake-model",
                "timeout_seconds": 10,
            },
        )
        ai_search = api.post("/api/v1/search/assistant", json={"q": "帮我找一下插件测试电影"}).json()
        assert ai_search["interpretation"]["provider"] == "openai"
        assert "插件测试电影" in ai_search["interpretation"]["keywords"]
        assert "AI 理解" in ai_search["interpretation"]["explanation"]
        translated = api.post(
            f"/api/v1/media/subtitles/{subtitle_id}/translate",
            json={"targetLanguage": "en"},
        ).json()
        assert translated["provider"] == "openai" and translated["cached"] is False
        assert "AI translated subtitle" in translated["vtt"]
        cached_translation = api.post(
            f"/api/v1/media/subtitles/{subtitle_id}/translate",
            json={"targetLanguage": "en"},
        ).json()
        assert cached_translation["provider"] == "cache" and cached_translation["cached"] is True
        forced_translation = api.post(
            f"/api/v1/media/subtitles/{subtitle_id}/translate",
            json={"targetLanguage": "en", "force": True},
        ).json()
        assert forced_translation["provider"] == "openai" and forced_translation["cached"] is False

        # Online subtitle provider: search -> download -> new playable subtitle track.
        plugin_config(
            api,
            "subtitle.opensubtitles",
            {
                "enabled": True,
                "api_key": "test-key",
                "base_url": f"{fake.base_url}/opensubtitles/api/v1",
                "languages": "zh-cn,en",
            },
        )
        online_search = api.get(
            f"/api/v1/items/{episode['id']}/subtitles/search", params={"query": "系统测试"}
        ).json()
        assert "opensubtitles" in online_search["providers"]
        provider_result = next(
            (item for item in online_search["items"] if item["provider"] == "opensubtitles"), None
        )
        if provider_result is None:
            raise SystemTestFailure(f"OpenSubtitles fake result missing: {online_search}")
        downloaded = api.post(
            f"/api/v1/items/{episode['id']}/subtitles/download",
            json={
                "provider": provider_result["provider"],
                "resultId": provider_result["id"],
                "payload": provider_result["payload"],
            },
        ).json()["subtitle"]
        assert downloaded["format"] == "srt" and downloaded["provider"] == "opensubtitles"
        online_vtt = api.get(downloaded["url"], user=None)
        assert online_vtt.text.startswith("WEBVTT") and "在线下载字幕" in online_vtt.text
        ep_decision_after = api.post(
            "/api/v1/playback/decide",
            json={"itemId": episode["id"], "capabilities": caps, "preferences": {}},
        ).json()
        assert len(ep_decision_after["subtitles"]) > len(ep_decision["subtitles"])

        # Danmaku provider: enable dandanplay against the fake endpoint, verify merge/dedupe/cache.
        plugin_config(
            api,
            "danmaku.dandanplay",
            {
                "enabled": True,
                "base_url": f"{fake.base_url}/dandanplay",
                "app_id": "test-app",
                "app_secret": "test-secret",
            },
        )
        danmaku_live = api.get(f"/api/v1/items/{episode['id']}/danmaku", params={"refresh": "true"}).json()
        assert danmaku_live["providers"] == ["dandanplay"] and danmaku_live["count"] == 2
        assert {entry["text"] for entry in danmaku_live["comments"]} == {"弹幕一", "弹幕二"}
        danmaku_cached = api.get(f"/api/v1/items/{episode['id']}/danmaku").json()
        assert danmaku_cached["cached"] is True and danmaku_cached["providers"] == ["cache"]

        # WebDAV remote storage plugin: real HTTP PROPFIND/GET, scan, NFO metadata and playback.
        remote_storage = api.post(
            "/api/v1/admin/storages",
            json={
                "pluginId": "storage.webdav",
                "name": "系统测试远程存储",
                "config": {
                    "url": f"{fake.base_url}/dav",
                    "username": "tester",
                    "password": "secret",
                    "verify_tls": True,
                },
                "enabled": True,
            },
        ).json()["storage"]
        remote_lib, remote_items = scan_new_library(
            api,
            "远程存储电影库",
            "movie",
            [{"rootPath": "/Movies", "storageId": remote_storage["id"]}],
        )
        assert remote_lib["paths"][0]["storageId"] == remote_storage["id"]
        assert len(remote_items) == 1 and remote_items[0]["title"] == "远程 NFO 电影"
        remote_detail = item_detail(api, remote_items[0]["id"])
        assert remote_detail["poster"] and remote_detail["files"]
        remote_play = api.post(
            "/api/v1/playback/decide",
            json={"itemId": remote_items[0]["id"], "capabilities": caps, "preferences": {}},
        ).json()
        assert remote_play["mode"] == "direct"
        remote_stream = api.get(
            f"/api/v1/media/files/{remote_play['fileId']}/stream",
            headers={"Range": "bytes=0-1023"},
            expect=206,
        )
        assert len(remote_stream.content) == 1024
        assert list((data_dir / "cache" / "storage").rglob("manifest.json")), "remote cache manifest missing"
        api.delete(f"/api/v1/admin/storages/{remote_storage['id']}", expect=422)
        api.delete(f"/api/v1/admin/libraries/{remote_lib['id']}")
        api.delete(f"/api/v1/admin/storages/{remote_storage['id']}")

        # Watchlist + notification webhook: new episode scan must deliver a real HTTP callback.
        plugin_config(
            api,
            "notify.webhook",
            {"url": f"{fake.base_url}/hook", "events": "watchlist.new_episode"},
        )
        api.post(
            "/api/v1/me/subscriptions",
            user="guest",
            json={"seriesId": series_top["id"]},
        )
        assert api.get(f"/api/v1/me/subscriptions/{series_top['id']}", user="guest").json()["subscribed"]
        season_dir = media["series"] / "系统测试剧集" / "Season 1"
        make_video(season_dir / "系统测试剧集.S01E03.1080p.mp4", duration=1.0)
        scan_library(api, libraries["series"]["id"])
        hook_event = wait_until(
            lambda: next(
                (
                    hook
                    for hook in list(fake.hooks)
                    if hook.get("event") == "watchlist.new_episode"
                    and hook.get("payload", {}).get("seriesId") == series_top["id"]
                ),
                None,
            ),
            description="watchlist webhook delivery",
        )
        hook_payload = hook_event["payload"]
        assert guest_id in hook_payload["userIds"]
        assert hook_payload["episodeNumber"] == 3
        assert hook_payload["seriesTitle"]
        season_after = item_detail(api, season_id)
        assert any(child.get("episodeNumber") == 3 for child in season_after["children"])
        api.delete(f"/api/v1/me/subscriptions/{series_top['id']}", user="guest")

        # Marketplace + process-isolated plugin runtime: signed index -> install v1 -> update v2 -> uninstall.
        market_view = api.get("/api/v1/admin/market", params={"refresh": "true"}).json()
        entry = next((item for item in market_view["plugins"] if item["id"] == "acme.process-danmaku"), None)
        if entry is None:
            raise SystemTestFailure(f"market entry missing: {market_view}")
        assert entry["signatureValid"] is True and entry["installed"] is False
        assert entry["version"] == "2.0.0" and set(entry["availableVersions"]) == {"1.0.0", "2.0.0"}
        installed = api.post(
            "/api/v1/admin/market/install",
            json={"pluginId": "acme.process-danmaku", "version": "1.0.0"},
        ).json()
        assert installed["ok"] is True and installed["version"] == "1.0.0"
        assert installed["status"] == "running"
        plugins_now = api.get("/api/v1/admin/plugins").json()["items"]
        process_plugin = next((item for item in plugins_now if item["id"] == "acme.process-danmaku"), None)
        if process_plugin is None:
            raise SystemTestFailure("installed process plugin missing from plugin center")
        assert process_plugin["enabled"] and process_plugin["status"] == "running"
        with_process = api.get(f"/api/v1/items/{episode['id']}/danmaku", params={"refresh": "true"}).json()
        assert "process-danmaku" in with_process["providers"] and "dandanplay" in with_process["providers"]
        assert with_process["count"] == 3
        assert {entry["text"] for entry in with_process["comments"]} >= {"进程插件弹幕", "弹幕一"}
        market_installed = api.get("/api/v1/admin/market", params={"refresh": "true"}).json()
        installed_entry = next(
            item for item in market_installed["plugins"] if item["id"] == "acme.process-danmaku"
        )
        assert installed_entry["installedVersion"] == "1.0.0" and installed_entry["updateAvailable"] is True
        updated = api.post("/api/v1/admin/market/update", json={"pluginId": "acme.process-danmaku"}).json()
        assert updated["ok"] is True and updated["version"] == "2.0.0"
        with_updated = api.get(f"/api/v1/items/{episode['id']}/danmaku", params={"refresh": "true"}).json()
        assert "进程插件弹幕 v2" in {entry["text"] for entry in with_updated["comments"]}
        uninstalled = api.post(
            "/api/v1/admin/market/uninstall", json={"pluginId": "acme.process-danmaku"}
        ).json()
        assert uninstalled["ok"] is True
        assert all(
            item["id"] != "acme.process-danmaku" for item in api.get("/api/v1/admin/plugins").json()["items"]
        )
        after_uninstall = api.get(f"/api/v1/items/{episode['id']}/danmaku", params={"refresh": "true"}).json()
        assert after_uninstall["providers"] == ["dandanplay"] and after_uninstall["count"] == 2
        ui_after = api.get("/api/v1/plugins/ui").json()
        assert len({theme["id"] for theme in ui_after["themes"]}) == len(ui_after["themes"]) == 1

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

        api.put(
            f"/api/v1/items/{movie['id']}/skip-marks/intro",
            json={"startMs": 0, "endMs": 500},
        )
        api.patch(f"/api/v1/admin/items/{movie['id']}", json={"ageRating": 18})
        api.patch("/api/v1/auth/me", user="guest", json={"preferences": {"parentalMaxAge": 12}})
        api.get(f"/api/v1/items/{movie['id']}", user="guest", expect=404)
        guest_search = api.get("/api/v1/search", params={"q": "系统测试", "limit": 50}, user="guest").json()[
            "items"
        ]
        assert all(entry["id"] != movie["id"] for entry in guest_search)
        # Every media and action surface must enforce the same parental/library rules.
        api.get(f"/api/v1/items/{movie['id']}/share-poster", user="guest", expect=404)
        api.get(f"/api/v1/items/{movie['id']}/similar", user="guest", expect=404)
        api.get(f"/api/v1/items/{movie['id']}/skip-marks", user="guest", expect=404)
        api.post(f"/api/v1/items/{movie['id']}/skip-marks/auto", user="guest", expect=404)
        api.put(
            f"/api/v1/items/{movie['id']}/skip-marks/intro",
            user="guest",
            json={"startMs": 0, "endMs": 100},
            expect=404,
        )
        api.delete(f"/api/v1/items/{movie['id']}/skip-marks/intro", user="guest", expect=404)
        api.get(f"/api/v1/media/files/{file_id}/stream", user="guest", expect=404)
        api.post(f"/api/v1/items/{movie['id']}/favorite", user="guest", expect=404)
        api.post(
            "/api/v1/playback/decide",
            user="guest",
            json={"itemId": movie["id"], "capabilities": caps, "preferences": {}},
            expect=404,
        )
        api.post(
            "/api/v1/playback/progress",
            user="guest",
            json={"itemId": movie["id"], "fileId": file_id, "positionMs": 100, "durationMs": 1600},
            expect=404,
        )
        api.post("/api/v1/party", user="guest", json={"itemId": movie["id"]}, expect=404)
        private_room = api.post("/api/v1/party", json={"itemId": movie["id"]}).json()["room"]
        api.get(f"/api/v1/party/{private_room['roomId']}", user="guest", expect=404)
        api.post(
            "/api/v1/cast/play",
            user="guest",
            json={"itemId": movie["id"], "deviceId": "x", "url": "http://127.0.0.1:1/x.mp4"},
            expect=404,
        )
        # Guest library counts match the accessible items (hidden age-restricted entries excluded).
        guest_movie_lib = next(
            entry
            for entry in api.get("/api/v1/libraries", user="guest").json()["items"]
            if entry["id"] == movie_lib
        )
        guest_movie_total = api.get(
            f"/api/v1/libraries/{movie_lib}/items",
            params={"page_size": 100},
            user="guest",
        ).json()["total"]
        assert guest_movie_lib["itemCount"] == guest_movie_total
        # Public share links also hide age-restricted items; collection import never links hidden items.
        guest_import = api.post(
            "/api/v1/me/collections/import",
            user="guest",
            json={
                "name": "访客导入片单",
                "items": [{"itemId": movie["id"], "title": movie["title"], "kind": movie["kind"]}],
            },
        ).json()
        assert guest_import["matched"] == 0
        api.delete(f"/api/v1/me/collections/{guest_import['collection']['id']}", user="guest")
        share_hidden = api.post(f"/api/v1/me/collections/{collection['id']}/share").json()
        shared_hidden = api.get(f"/api/v1/shared/collections/{share_hidden['shareToken']}", user=None).json()[
            "collection"
        ]
        assert shared_hidden["itemCount"] == 0
        assert all(entry["id"] != movie["id"] for entry in shared_hidden["items"])
        api.delete(f"/api/v1/me/collections/{collection['id']}/share")
        # Episode-level media/subtitle/danmaku endpoints enforce item access as well.
        api.patch(f"/api/v1/admin/items/{episode['id']}", json={"ageRating": 18})
        api.get(f"/api/v1/media/files/{ep_decision['fileId']}/stream", user="guest", expect=404)
        api.get(f"/api/v1/media/subtitles/{subtitle_id}", user="guest", expect=404)
        api.get(f"/api/v1/items/{episode['id']}/danmaku", user="guest", expect=404)
        api.get(f"/api/v1/items/{episode['id']}/skip-marks", user="guest", expect=404)
        api.patch(f"/api/v1/admin/items/{episode['id']}", json={"ageRating": 0})
        api.delete(f"/api/v1/items/{movie['id']}/skip-marks/intro")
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
        results.metrics["granianRuntime"] = test_granian_runtime(workdir)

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
        fake.close()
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


def test_granian_runtime(workdir: Path) -> dict[str, Any]:
    """Boot the real server with the Granian runtime and verify the API answers."""

    server = SoluneServer(
        data_dir=workdir / "granian-data",
        port=free_port(),
        with_frontends=False,
        server_impl="granian",
        extra_env={"SOLUNE_ALLOW_REGISTRATION": "true"},
    )
    server.start()
    client = httpx.Client(base_url=server.base_url, timeout=20.0)
    try:
        health = client.get("/healthz")
        if health.status_code != 200 or health.json().get("status") != "ok":
            raise SystemTestFailure(f"granian healthz failed: {health.status_code} {health.text}")
        status = client.get("/api/v1/auth/status")
        if (
            status.status_code != 200
            or not status.json().get("setupRequired")
            or not status.json().get("allowRegistration")
        ):
            raise SystemTestFailure(f"granian auth status failed: {status.status_code} {status.text}")
        early_register = client.post(
            "/api/v1/auth/register",
            json={"username": "granian-self", "password": "granian-self-12345"},
        )
        if early_register.status_code != 409 or early_register.json()["error"]["code"] != "setup_required":
            raise SystemTestFailure(
                f"granian registration before setup failed: {early_register.status_code} {early_register.text}"
            )
        setup = client.post(
            "/api/v1/auth/setup",
            json={"username": "granian-admin", "password": "granian-pass-123"},
        )
        if setup.status_code != 200:
            raise SystemTestFailure(f"granian setup failed: {setup.status_code} {setup.text}")
        headers = {"Authorization": f"Bearer {setup.json()['accessToken']}"}
        register = client.post(
            "/api/v1/auth/register",
            json={"username": "granian-self", "password": "granian-self-12345", "displayName": "自助用户"},
        )
        if register.status_code != 200 or register.json().get("user", {}).get("role") != "user":
            raise SystemTestFailure(f"granian registration failed: {register.status_code} {register.text}")
        self_headers = {"Authorization": f"Bearer {register.json()['accessToken']}"}
        self_me = client.get("/api/v1/auth/me", headers=self_headers)
        if self_me.status_code != 200 or self_me.json()["user"]["username"] != "granian-self":
            raise SystemTestFailure(
                f"granian registered session failed: {self_me.status_code} {self_me.text}"
            )
        duplicate = client.post(
            "/api/v1/auth/register",
            json={"username": "granian-self", "password": "granian-self-12345"},
        )
        if duplicate.status_code != 409 or duplicate.json()["error"]["code"] != "username_taken":
            raise SystemTestFailure(
                f"granian duplicate registration failed: {duplicate.status_code} {duplicate.text}"
            )
        profiles = client.get("/api/v1/playback/profiles", headers=headers)
        if profiles.status_code != 200 or not profiles.json().get("items"):
            raise SystemTestFailure(f"granian API failed: {profiles.status_code} {profiles.text}")
        return {
            "server": "granian",
            "healthz": "ok",
            "auth": "ok",
            "registration": "ok",
            "api": "ok",
        }
    finally:
        client.close()
        server.stop()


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
