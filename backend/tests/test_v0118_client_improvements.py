"""v0.1.18 desktop/mobile client reliability and PWA enhancement regression tests."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _text(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_release_version_markers_cover_v0118_client_assets():
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "verify_release.py"), "--version", "0.1.18"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "verified across 73 version markers" in result.stdout
    assert "const VERSION = '0.1.18'" in _text("native/shell/shell.js")
    assert "Solune 客户端 · v0.1.18" in _text("native/shell/index.html")
    assert "solune-shell-v0.1.18" in _text("frontend/web/public/sw.js")
    assert "SoluneMobile/0.1.18 Android" in _text(
        "mobile/capacitor/android/app/src/main/java/com/thzxxart/solune/MainActivity.java"
    )
    capacitor = _text("mobile/capacitor/capacitor.config.ts")
    assert "SoluneMobile/0.1.18 Android" in capacitor
    assert "SoluneMobile/0.1.18 iOS" in capacitor
    gradle = _text("mobile/capacitor/android/app/build.gradle")
    assert "versionCode 19" in gradle and 'versionName "0.1.18"' in gradle
    pbxproj = _text("mobile/capacitor/ios/App/App.xcodeproj/project.pbxproj")
    assert "CURRENT_PROJECT_VERSION = 19;" in pbxproj
    assert "MARKETING_VERSION = 0.1.18;" in pbxproj


def test_desktop_shell_improves_downloads_window_state_and_pinning():
    tauri = _text("desktop/tauri/src-tauri/src/main.rs")
    for needle in (
        "sanitize_download_name",
        "unique_download_path",
        "({index})",
        "record_normal_size",
        "normal_size",
        "WindowEvent::Resized",
        "normal_zoom",
        "DEFAULT_ZOOM",
        "set_zoom(geometry.zoom)",
        "set_always_on_top",
        "CheckMenuItem::with_id",
        "always_on_top",
        "窗口置顶",
        "persist_window_state(&window, state.inner())",
        'WindowGeometry::parse("1440 900 true")',
        "archive.tar (1).gz",
    ):
        assert needle in tauri, needle
    assert "destination = default_download_dir().join(name)" not in tauri


def test_android_url_policy_and_ios_plugins_harden_client_boundaries():
    policy = _text("mobile/capacitor/android/app/src/main/java/com/thzxxart/solune/ServerUrlPolicy.java")
    for needle in (
        "hasDotSegment",
        "Character.isWhitespace(ch)",
        "Character.isSpaceChar(ch)",
        "Character.isISOControl(ch)",
        "ch == '\\\\'",
        "isValidServerUrl",
        "normalizeServerUrl",
    ):
        assert needle in policy, needle
    policy_tests = _text(
        "mobile/capacitor/android/app/src/test/java/com/thzxxart/solune/ServerUrlPolicyTest.java"
    )
    for needle in (
        "rejectsWhitespaceControlBackslashAndDotSegments",
        "https://example.com/a/../b",
        "https://example.com/solune?",
        "https://example.com/solune#",
        "https://example.com/sol\\nune",
    ):
        assert needle in policy_tests, needle

    ios = _text("mobile/capacitor/ios/App/App/AppDelegate.swift")
    for needle in (
        "allowsBackForwardNavigationGestures = true",
        "registerPluginInstance(SoluneFilePlugin())",
        "registerPluginInstance(SoluneLinkPlugin())",
        "UIAdaptivePresentationControllerDelegate",
        "presentationControllerDidDismiss",
        "presentationController?.delegate = self",
        "presentedViewController == nil",
        "presenter.viewIfLoaded?.window != nil",
        "DispatchQueue.main.async",
        "Another save is already in progress",
        "class SoluneLinkPlugin",
        "UIApplication.shared.open",
        "mailto",
        "tel",
    ):
        assert needle in ios, needle


def test_native_shell_error_page_and_pwa_update_flow_are_consistent():
    shell = _text("native/shell/shell.js")
    for needle in (
        "cache: 'no-store'",
        "value.includes('?')",
        "value.includes('#')",
        "/[\\u0000-\\u001f\\u007f]/",
        "/\\s/.test(value)",
    ):
        assert needle in shell, needle
    error = _text("native/shell/error.js")
    for needle in (
        "value.includes('?')",
        "value.includes('#')",
        "parsed.search || parsed.hash",
        "/\\s/.test(value)",
        "/[\\u0000-\\u001f\\u007f]/",
    ):
        assert needle in error, needle

    pwa = _text("frontend/web/src/lib/pwa.ts")
    for needle in (
        "waiting?: ServiceWorkerLike",
        "registration.waiting",
        "watchWorker",
        "checkWorkers",
        "state === 'installed'",
    ):
        assert needle in pwa, needle
    main = _text("frontend/web/src/main.ts")
    for needle in ("发现新版本，刷新页面即可更新", "立即刷新", "window.location.reload()", "12000"):
        assert needle in main, needle
    sw = _text("frontend/web/public/sw.js")
    assert "cache.add(`${BASE}/`)" in sw
    assert "cache.add(`${BASE}/manifest.webmanifest`)" in sw
    assert "cache.addAll" not in sw

    ui = _text("frontend/web/src/stores/ui.ts")
    for needle in (
        "export interface ToastAction",
        "action?: ToastAction",
        "runAction",
        "action?.label?.trim()",
    ):
        assert needle in ui, needle
    toast_host = _text("frontend/web/src/components/ToastHost.vue")
    assert "toast__action" in toast_host and "ui.runAction(item.id)" in toast_host
    locales = _text("frontend/web/src/lib/locales/views-b.ts")
    assert "'立即刷新': 'Reload now'" in locales

    native = _text("frontend/web/src/lib/native.ts")
    for needle in (
        "invokeNativePlugin",
        "'SoluneLink', 'openExternal'",
        "'Browser', 'open'",
        "window.location.replace(`${base}/index.html?setup=1`)",
    ):
        assert needle in native, needle
