"""Shared pytest fixtures for the Solune backend test-suite."""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from solune.config import Settings
from solune.main import create_app

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


@pytest.fixture(scope="session")
def ffmpeg_available() -> bool:
    return HAS_FFMPEG


def make_video(path: Path, *, duration: float = 2.0, size: str = "320x180", vertical: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if vertical:
        size = "180x320"
    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size={size}:rate=15:duration={duration}",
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


def make_image(
    path: Path, *, size: tuple[int, int] = (640, 960), color: tuple[int, int, int] = (180, 110, 60)
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, color)
    img.save(path, "JPEG", quality=85)


def make_mp3(
    path: Path, *, title: str = "测试歌曲", artist: str = "测试歌手", album: str = "测试专辑", track: int = 1
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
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
        str(path),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    from mutagen.id3 import ID3, TALB, TIT2, TPE1, TRCK

    tags = ID3()
    tags.add(TIT2(encoding=3, text=title))
    tags.add(TPE1(encoding=3, text=artist))
    tags.add(TALB(encoding=3, text=album))
    tags.add(TRCK(encoding=3, text=str(track)))
    tags.save(str(path))


def wait_job(client: TestClient, job_id: str, timeout: float = 40.0) -> dict:
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/admin/jobs/{job_id}")
        assert response.status_code == 200, response.text
        last = response.json()["job"]
        if last["status"] in {"succeeded", "failed", "cancelled"}:
            return last
        time.sleep(0.1)
    raise TimeoutError(f"job {job_id} did not finish: {last}")


@pytest.fixture()
def app_env(tmp_path: Path):
    settings = Settings(
        data_dir=tmp_path / "data",
        web_dist=tmp_path / "no-web",
        admin_dist=tmp_path / "no-admin",
        transcode_idle_seconds=60,
        secret_key="test-secret-key-for-solune-unit-tests-0123456789",
    )
    app = create_app(settings)
    with TestClient(app) as tc:
        yield tc, app, tmp_path


@pytest.fixture()
def admin_client(app_env):
    tc, app, tmp_path = app_env
    response = tc.post(
        "/api/v1/auth/setup",
        json={"username": "admin", "password": "solune-admin-123", "displayName": "管理员"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    token = payload["accessToken"]
    tc.headers.update({"Authorization": f"Bearer {token}"})
    tc.admin_token = token  # type: ignore[attr-defined]
    tc.tmp_path = tmp_path  # type: ignore[attr-defined]
    tc.app = app  # type: ignore[attr-defined]
    return tc
