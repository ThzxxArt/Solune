"""v0.1.9 desktop/mobile client shell regression tests."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from sqlalchemy import select

from solune.models import MediaFile, MediaStream
from solune.serializers import iso

ROOT = Path(__file__).resolve().parents[2]


def _text(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_release_version_markers_cover_native_shell_assets():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "verify_release.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "verified across 73 version markers" in result.stdout

    shell = _text("native/shell/shell.js")
    assert "const VERSION = '0.1.16'" in shell
    assert "connectSeq" in shell and "activeProbe" in shell and "readSavedUrl" in shell
    assert "Solune 客户端 · v0.1.16" in _text("native/shell/index.html")
    assert "solune-shell-v0.1.16" in _text("frontend/web/public/sw.js")
    assert "SoluneMobile/0.1.16 Android" in _text(
        "mobile/capacitor/android/app/src/main/java/com/thzxxart/solune/MainActivity.java"
    )
    assert "SoluneMobile/0.1.16 Android" in _text("mobile/capacitor/capacitor.config.ts")
    assert "SoluneMobile/0.1.16 iOS" in _text("mobile/capacitor/capacitor.config.ts")
    assert "versionCode 17" in _text("mobile/capacitor/android/app/build.gradle")
    assert 'versionName "0.1.16"' in _text("mobile/capacitor/android/app/build.gradle")


def test_desktop_and_mobile_shell_bridge_contracts():
    tauri = _text("desktop/tauri/src-tauri/src/main.rs")
    for needle in (
        "initialization_script(desktop_bridge_script())",
        "__SOLUNE_SHELL__",
        "RECONFIGURE_URL",
        "NavAction::Reconfigure",
        "NewWindowAction::NavigateInApp",
        "RunEvent::Reopen",
        "编辑",
        ".paste()",
        "classify_new_window",
    ):
        assert needle in tauri, needle

    native = _text("frontend/web/src/lib/native.ts")
    for needle in (
        "'tauri'",
        "__SOLUNE_SHELL__",
        "TAURI_RECONFIGURE_URL",
        "window.SoluneNative?.saveFile",
        "'SoluneFile'",
        "sanitizeFilename",
        "addEventListener('click'",
    ):
        assert needle in native, needle
    assert "window.Capacitor.nativePromise('SoluneFile', 'save'" in native

    android = _text("mobile/capacitor/android/app/src/main/java/com/thzxxart/solune/MainActivity.java")
    for needle in (
        "currentWebUrlSafely",
        "ActivityResultContracts.StartActivityForResult",
        "ACTION_CREATE_DOCUMENT",
        "PENDING_SAVE_FILE",
        "saveBusy",
        "sanitizeMimeType",
        "public boolean openExternal",
        "public boolean saveFile",
        "clearHistory()",
        "ServerUrlPolicy.isErrorPage",
    ):
        assert needle in android, needle
    policy = _text("mobile/capacitor/android/app/src/main/java/com/thzxxart/solune/ServerUrlPolicy.java")
    assert "normalizeServerUrl" in policy and "isExternalLink" in policy and "isErrorPage" in policy
    assert "DownloadPolicy" in _text(
        "mobile/capacitor/android/app/src/main/java/com/thzxxart/solune/DownloadPolicy.java"
    )
    assert 'android:windowSoftInputMode="adjustResize"' in _text(
        "mobile/capacitor/android/app/src/main/AndroidManifest.xml"
    )

    ios = _text("mobile/capacitor/ios/App/App/AppDelegate.swift")
    for needle in (
        "class MainViewController: CAPBridgeViewController",
        "SoluneFilePlugin",
        "UIDocumentPickerDelegate",
        "AVAudioSession",
        "registerPluginInstance(SoluneFilePlugin())",
    ):
        assert needle in ios, needle
    assert 'customClass="MainViewController"' in _text(
        "mobile/capacitor/ios/App/App/Base.lproj/Main.storyboard"
    )


def test_client_timestamps_are_utc_iso_strings(admin_client):
    assert iso(datetime(2026, 1, 2, 3, 4, 5)) == "2026-01-02T03:04:05Z"
    tc = admin_client
    created_key = tc.post("/api/v1/auth/me/api-keys", json={"name": "v015-client"})
    assert created_key.status_code == 200
    assert created_key.json()["createdAt"].endswith("Z")
    listed_keys = tc.get("/api/v1/auth/me/api-keys").json()["items"]
    assert any(entry["createdAt"].endswith("Z") for entry in listed_keys)

    created_collection = tc.post("/api/v1/me/collections", json={"name": "v015 客户端片单"})
    assert created_collection.status_code == 200
    assert created_collection.json()["collection"]["createdAt"].endswith("Z")


def test_bitmap_subtitles_are_filtered_from_decisions_and_rejected_with_422(admin_client, movie_library):
    tc = admin_client
    item = movie_library["item"]

    async def seed_bitmap_subtitle() -> str:
        async with tc.app.state.ctx.sessionmaker() as session:
            file = (
                (await session.execute(select(MediaFile).where(MediaFile.item_id == item["id"])))
                .scalars()
                .first()
            )
            assert file is not None
            stream = MediaStream(
                file_id=file.id,
                idx=99,
                kind="subtitle",
                codec="hdmv_pgs_subtitle",
                format="pgs",
                language="chi",
                title="PGS 特效字幕",
                is_external=False,
            )
            session.add(stream)
            await session.commit()
            return stream.id

    stream_id = asyncio.run(seed_bitmap_subtitle())
    decision = tc.post(
        "/api/v1/playback/decide",
        json={
            "itemId": item["id"],
            "capabilities": {
                "containers": ["mp4", "webm"],
                "videoCodecs": ["h264"],
                "audioCodecs": ["aac"],
                "hls": True,
                "maxHeight": 1080,
            },
        },
    )
    assert decision.status_code == 200, decision.text
    payload = decision.json()
    assert all(entry["id"] != stream_id for entry in payload["subtitles"])
    if payload.get("playbackId"):
        tc.post(f"/api/v1/playback/sessions/{payload['playbackId']}/stop")

    unsupported = tc.get(f"/api/v1/media/subtitles/{stream_id}")
    assert unsupported.status_code == 422
    assert unsupported.json()["error"]["code"] == "subtitle_unsupported"
