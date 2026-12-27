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
        allow_private_metadata_images=True,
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
    # Keep tests deterministic/offline: the experimental Douban provider must never hit the network.
    tc.put("/api/v1/admin/plugins/metadata.douban/config", json={"config": {"enabled": False}})
    tc.admin_token = token  # type: ignore[attr-defined]
    tc.tmp_path = tmp_path  # type: ignore[attr-defined]
    tc.app = app  # type: ignore[attr-defined]
    return tc


# --------------------------------------------------------------------------- #
# Higher-level helpers shared by several test modules
# --------------------------------------------------------------------------- #


def create_library_via_api(tc: TestClient, name: str, kind: str, root: Path) -> tuple[dict, dict]:
    response = tc.post(
        "/api/v1/admin/libraries",
        json={"name": name, "kind": kind, "paths": [{"rootPath": str(root)}]},
    )
    assert response.status_code == 200, response.text
    library = response.json()["library"]
    scan = tc.post(f"/api/v1/admin/libraries/{library['id']}/scan", json={"full": False})
    assert scan.status_code == 200, scan.text
    job = wait_job(tc, scan.json()["jobId"])
    assert job["status"] == "succeeded", job
    return library, job["result"]


def top_items(tc: TestClient, library_id: str) -> list[dict]:
    return tc.get(f"/api/v1/libraries/{library_id}/items", params={"page_size": 100}).json()["items"]


def get_item(tc: TestClient, item_id: str) -> dict:
    response = tc.get(f"/api/v1/items/{item_id}")
    assert response.status_code == 200, response.text
    return response.json()["item"]


@pytest.fixture()
def movie_library(admin_client):
    """A scanned movie library containing one 2-second synthetic movie."""

    tc = admin_client
    if not HAS_FFMPEG:
        pytest.skip("ffmpeg is required")
    root = tc.tmp_path / "fx-movies"  # type: ignore[attr-defined]
    folder = root / "测试电影 (2024)"
    folder.mkdir(parents=True)
    make_video(folder / "测试电影.2024.1080p.mp4", duration=2.0)
    library, result = create_library_via_api(tc, "测试电影库", "movie", root)
    assert result["failed"] == 0
    item = get_item(tc, top_items(tc, library["id"])[0]["id"])
    return {"library": library, "item": item, "root": root, "folder": folder}


@pytest.fixture()
def series_library(admin_client):
    """A scanned series library: 1 show, 1 season, 2 episodes (with external zh-Hans subtitles)."""

    tc = admin_client
    if not HAS_FFMPEG:
        pytest.skip("ffmpeg is required")
    root = tc.tmp_path / "fx-series"  # type: ignore[attr-defined]
    season = root / "测试剧集" / "Season 1"
    season.mkdir(parents=True)
    for ep in (1, 2):
        make_video(season / f"测试剧集.S01E0{ep}.1080p.mkv", duration=2.0)
        (season / f"测试剧集.S01E0{ep}.1080p.zh-Hans.srt").write_text(
            f"1\n00:00:00,000 --> 00:00:01,500\n第 {ep} 集测试字幕\n", encoding="utf-8"
        )
    library, result = create_library_via_api(tc, "测试剧集库", "series", root)
    assert result["failed"] == 0
    library_items = top_items(tc, library["id"])
    series = get_item(tc, library_items[0]["id"])
    season_item = get_item(tc, series["children"][0]["id"])
    return {
        "library": library,
        "series": series,
        "season": season_item,
        "episodes": season_item["children"],
        "root": root,
    }


@pytest.fixture()
async def bare_ctx(tmp_path: Path):
    """A lightweight AppContext with a migrated database but without the HTTP app / plugins."""

    from solune.context import AppContext, ensure_default_storage
    from solune.db import ensure_fts
    from solune.migrations_runner import run_migrations

    settings = Settings(
        data_dir=tmp_path / "data",
        web_dist=tmp_path / "no-web",
        admin_dist=tmp_path / "no-admin",
        allow_private_metadata_images=True,
        secret_key="bare-ctx-secret-key-for-solune-tests-0123456789",
    )
    settings.ensure_dirs()
    ctx = AppContext.create(settings)
    await run_migrations(settings.migration_db_url())
    await ensure_fts(ctx.engine)
    await ensure_default_storage(ctx)
    try:
        yield ctx
    finally:
        await ctx.engine.dispose()


def create_user_and_login(
    tc: TestClient, username: str = "guest", password: str = "guest-password-1"
) -> dict:
    created = tc.post(
        "/api/v1/admin/users", json={"username": username, "password": password, "displayName": "访客"}
    )
    assert created.status_code == 200, created.text
    login = tc.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert login.status_code == 200, login.text
    token = login.json()["accessToken"]
    return {"user": login.json()["user"], "token": token, "headers": {"Authorization": f"Bearer {token}"}}
