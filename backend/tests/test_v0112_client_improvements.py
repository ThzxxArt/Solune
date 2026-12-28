"""v0.1.12 desktop/mobile client enhancements and defect regression tests."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _text(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _verify_release_module():
    spec = importlib.util.spec_from_file_location("verify_release", ROOT / "scripts" / "verify_release.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_release_version_markers_cover_v0112_client_assets():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "verify_release.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "verified across 73 version markers" in result.stdout

    shell = _text("native/shell/shell.js")
    assert "const VERSION = '0.1.23'" in shell
    assert "Solune 客户端 · v0.1.23" in _text("native/shell/index.html")
    assert "solune-shell-v0.1.23" in _text("frontend/web/public/sw.js")
    assert "SoluneMobile/0.1.23 Android" in _text(
        "mobile/capacitor/android/app/src/main/java/com/thzxxart/solune/MainActivity.java"
    )
    capacitor = _text("mobile/capacitor/capacitor.config.ts")
    assert "SoluneMobile/0.1.23 Android" in capacitor
    assert "SoluneMobile/0.1.23 iOS" in capacitor
    gradle = _text("mobile/capacitor/android/app/build.gradle")
    assert "versionCode 24" in gradle and 'versionName "0.1.23"' in gradle
    pbxproj = _text("mobile/capacitor/ios/App/App.xcodeproj/project.pbxproj")
    assert "CURRENT_PROJECT_VERSION = 24;" in pbxproj
    assert "MARKETING_VERSION = 0.1.23;" in pbxproj


def test_native_shell_validates_addresses_consistently_and_handles_offline_probes():
    shell = _text("native/shell/shell.js")
    assert "parsed.search || parsed.hash" in shell
    assert "code: 'query'" in shell
    assert "/\\s/.test(value)" in shell
    assert "code: 'offline'" in shell
    assert "当前设备处于离线状态，请连接网络后重试" in shell
    error = _text("native/shell/error.js")
    assert "openSetup" in error and "normalize" in error


def test_web_pwa_assets_and_update_notice_are_base_path_safe():
    index = _text("frontend/web/index.html")
    for expected in (
        'href="%BASE_URL%manifest.webmanifest"',
        'href="%BASE_URL%branding/favicon.svg"',
        'href="%BASE_URL%branding/icon-192.png"',
    ):
        assert expected in index
    for forbidden in ('href="/manifest.webmanifest"', 'href="/branding/'):
        assert forbidden not in index

    pwa = _text("frontend/web/src/lib/pwa.ts")
    for needle in (
        "watchServiceWorkerUpdates",
        "updatefound",
        "statechange",
        "installed",
        "hadController",
    ):
        assert needle in pwa, needle
    main = _text("frontend/web/src/main.ts")
    assert "watchServiceWorkerUpdates" in main
    assert "发现新版本，刷新页面即可更新" in main
    locale = _text("frontend/web/src/lib/locales/views-b.ts")
    assert "发现新版本，刷新页面即可更新" in locale


def test_desktop_shell_persists_window_state_and_supports_downloads_and_zoom():
    tauri = _text("desktop/tauri/src-tauri/src/main.rs")
    for needle in (
        "on_download",
        "handle_download",
        "DownloadEvent::Requested",
        "default_download_dir",
        "WINDOW_STATE_FILE",
        "WindowGeometry",
        "load_window_geometry",
        "save_window_geometry",
        "persist_window_state",
        "toggle_fullscreen",
        "apply_zoom",
        "next_zoom",
        "CmdOrCtrl+=",
        "CmdOrCtrl+-",
        "CmdOrCtrl+0",
        "F11",
    ):
        assert needle in tauri, needle
    assert "on_download(|webview, event| handle_download(&webview, event))" in tauri
    assert "set_zoom" in tauri and "set_fullscreen" in tauri

    verify = _verify_release_module()
    errors = verify._native_client_errors(ROOT)
    assert errors == []


def test_android_shell_scopes_bridge_pages_and_safely_stages_saves():
    policy = _text("mobile/capacitor/android/app/src/main/java/com/thzxxart/solune/ServerUrlPolicy.java")
    for needle in (
        "pathWithinBasePath",
        "trimTrailingSlashes",
        "current.getRawPath()",
        "expected.getRawPath()",
    ):
        assert needle in policy, needle

    download = _text("mobile/capacitor/android/app/src/main/java/com/thzxxart/solune/DownloadPolicy.java")
    assert "sanitizeMimeType" in download
    assert "java.util.Locale" in download

    activity = _text("mobile/capacitor/android/app/src/main/java/com/thzxxart/solune/MainActivity.java")
    for needle in (
        "PENDING_SAVE_FILE",
        "ActivityResultContracts.StartActivityForResult",
        "Intent.ACTION_CREATE_DOCUMENT",
        "Intent.EXTRA_TITLE",
        "AtomicBoolean saveBusy",
        "currentWebUrlSafely()",
        "sanitizeMimeType(mime)",
        "FileInputStream",
        "FileOutputStream",
        "已取消保存",
    ):
        assert needle in activity, needle
    assert "pendingDownloadBytes" not in activity
    assert "ActivityResultContracts.CreateDocument" not in activity


def test_web_native_bridge_reports_client_info_and_cancelled_saves():
    native = _text("frontend/web/src/lib/native.ts")
    for needle in (
        "nativeClientVersion",
        "isStandaloneDisplay",
        "nativeClientInfo",
        "platformLabel",
        "SaveBlobResult = 'native' | 'download' | 'cancelled'",
        "saved === false",
        "con|prn|aux|nul|com[1-9]|lpt[1-9]",
        "^capacitor:\\/\\/",
    ):
        assert needle in native, needle
    assert "withBase" in native and "APP_VERSION" in native

    settings = _text("frontend/web/src/views/SettingsView.vue")
    assert "native-client-info" in settings
    assert "nativeClientInfo()" in settings

    shorts = _text("frontend/web/src/views/ShortsView.vue")
    for needle in (
        "installMediaActions",
        "setMediaMetadata",
        "setMediaPlaybackState",
        "setupMediaSession(item)",
        "clearMediaSession()",
        "nexttrack",
        "previoustrack",
        "touch-action: none",
        "env(safe-area-inset-top)",
    ):
        assert needle in shorts, needle

    detail = _text("frontend/web/src/views/DetailView.vue")
    collection = _text("frontend/web/src/views/CollectionDetailView.vue")
    assert "result === 'cancelled'" in detail
    assert "result === 'cancelled'" in collection

    shell_css = _text("frontend/web/src/components/AppShell.vue")
    assert "padding-top: env(safe-area-inset-top)" in shell_css
    lightbox = _text("frontend/web/src/components/PhotoLightbox.vue")
    assert "previousBodyOverflow" in lightbox


def test_release_verifier_flags_desktop_and_pwa_regressions(tmp_path: Path):
    verify = _verify_release_module()

    def write_valid(repo: Path) -> None:
        (repo / "frontend" / "web").mkdir(parents=True)
        (repo / "frontend" / "web" / "index.html").write_text(
            '<link rel="manifest" href="%BASE_URL%manifest.webmanifest" />'
            '<link rel="icon" href="%BASE_URL%branding/favicon.svg" />'
            '<link rel="apple-touch-icon" href="%BASE_URL%branding/icon-192.png" />',
            encoding="utf-8",
        )
        (repo / "frontend" / "web" / "public").mkdir(parents=True)
        (repo / "frontend" / "web" / "public" / "manifest.webmanifest").write_text(
            json.dumps({"display": "standalone", "icons": [{"src": "/branding/icon-192.png"}]}),
            encoding="utf-8",
        )
        caps = repo / "desktop" / "tauri" / "src-tauri" / "capabilities"
        caps.mkdir(parents=True)
        (caps / "default.json").write_text(
            json.dumps({"permissions": ["core:default"], "windows": ["main"]}), encoding="utf-8"
        )
        conf = repo / "desktop" / "tauri" / "src-tauri" / "tauri.conf.json"
        conf.write_text(
            json.dumps({"app": {"security": {"csp": "default-src 'self'; script-src 'self'"}}}),
            encoding="utf-8",
        )
        ios = repo / "mobile" / "capacitor" / "ios" / "App" / "App"
        ios.mkdir(parents=True)
        (ios / "Info.plist").write_text(
            "<plist><dict><key>UIBackgroundModes</key><array><string>audio</string></array>"
            "<key>ITSAppUsesNonExemptEncryption</key><false/></dict></plist>",
            encoding="utf-8",
        )

    repo = tmp_path / "repo"
    write_valid(repo)
    assert verify._native_client_errors(repo) == []

    index = repo / "frontend" / "web" / "index.html"
    index.write_text(index.read_text(encoding="utf-8").replace("%BASE_URL%", "/"), encoding="utf-8")
    caps = repo / "desktop" / "tauri" / "src-tauri" / "capabilities" / "default.json"
    caps.write_text(
        json.dumps({"permissions": ["core:default", "shell:allow-open"], "remote": {"urls": ["https://*"]}}),
        encoding="utf-8",
    )
    plist = repo / "mobile" / "capacitor" / "ios" / "App" / "App" / "Info.plist"
    plist.write_text("<plist><dict></dict></plist>", encoding="utf-8")

    errors = verify._native_client_errors(repo)
    joined = "\n".join(errors)
    assert "BASE_URL" in joined
    assert "permissions" in joined
    assert "remote origins" in joined
    assert "background audio" in joined
