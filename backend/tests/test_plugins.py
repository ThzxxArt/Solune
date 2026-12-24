"""Plugin runtime, extension points, permissions and hot lifecycle."""

from __future__ import annotations

from pathlib import Path

import pytest

from solune.plugins.runtime import GuardedHttp, PluginDB
from solune_plugin_sdk import version_satisfies


def test_api_version_satisfies():
    assert version_satisfies("1.0", ">=1.0,<2.0") is True
    assert version_satisfies("2.0", ">=1.0,<2.0") is False
    assert version_satisfies("1.4.2", "^1.0") is True
    assert version_satisfies("2.0.0", "^1.0") is False
    assert version_satisfies("1.2.9", "~1.2") is True
    assert version_satisfies("1.3.0", "~1.2") is False
    assert version_satisfies("0.9", "*") is True


def test_all_official_plugins_running_with_seven_kinds(admin_client):
    tc = admin_client
    response = tc.get("/api/v1/admin/plugins")
    assert response.status_code == 200
    data = response.json()
    plugins = {p["id"]: p for p in data["items"]}
    expected = {
        "kinds.core",
        "kinds.media",
        "kinds.extra",
        "parser.zh",
        "metadata.nfo",
        "metadata.tmdb",
        "metadata.douban",
        "recommend.similar",
        "theme.aurora",
        "example.hello-ui",
        "notify.webhook",
    }
    assert expected.issubset(plugins.keys())
    for plugin_id in expected:
        assert plugins[plugin_id]["status"] == "running", (plugin_id, plugins[plugin_id]["error"])

    points = {ext["point"] for ext in data["extensions"]}
    assert {
        "media.kind",
        "filename.parser",
        "metadata.provider",
        "recommend.similar",
        "theme",
        "ui.slot",
    }.issubset(points)

    kinds = tc.get("/api/v1/libraries").json()["kinds"]
    assert [k["label"] for k in kinds] == ["电影", "电视剧", "综艺", "短剧", "短视频", "音乐", "图片"]
    assert {k["structure"] for k in kinds} == {"single", "series", "album", "photo_album"}


def test_ui_plugin_manifest_and_asset(admin_client):
    tc = admin_client
    ui = tc.get("/api/v1/plugins/ui").json()
    assert any(p["id"] == "example.hello-ui" for p in ui["plugins"])
    assert any(t["id"] == "aurora" for t in ui["themes"])
    entry = next(p["entry"] for p in ui["plugins"] if p["id"] == "example.hello-ui")
    asset = tc.get(entry)
    assert asset.status_code == 200
    assert "registerSlot" in asset.text
    # path traversal is rejected
    assert tc.get("/api/v1/plugins/example.hello-ui/ui/../../__init__.py").status_code == 404


def test_disable_and_enable_plugin_hot(admin_client):
    tc = admin_client
    # Disabling the UI plugin removes it from the UI manifest immediately.
    disabled = tc.post("/api/v1/admin/plugins/example.hello-ui/disable")
    assert disabled.status_code == 200
    assert disabled.json()["item"]["status"] == "disabled"
    assert all(p["id"] != "example.hello-ui" for p in tc.get("/api/v1/plugins/ui").json()["plugins"])

    enabled = tc.post("/api/v1/admin/plugins/example.hello-ui/enable")
    assert enabled.status_code == 200
    assert enabled.json()["item"]["status"] == "running"
    assert any(p["id"] == "example.hello-ui" for p in tc.get("/api/v1/plugins/ui").json()["plugins"])

    # Disabling the parser plugin removes its filename rules from the registry.
    assert tc.post("/api/v1/admin/plugins/parser.zh/disable").status_code == 200
    extensions = tc.get("/api/v1/admin/plugins").json()["extensions"]
    assert not any(e["pluginId"] == "parser.zh" for e in extensions)
    assert tc.post("/api/v1/admin/plugins/parser.zh/enable").json()["item"]["status"] == "running"


def test_plugin_config_update_restarts_plugin(admin_client):
    tc = admin_client
    response = tc.put(
        "/api/v1/admin/plugins/metadata.tmdb/config", json={"config": {"language": "zh-TW", "api_key": "k"}}
    )
    assert response.status_code == 200
    assert response.json()["config"]["language"] == "zh-TW"
    assert response.json()["item"]["status"] == "running"
    # Defaults from the manifest are merged in.
    assert "access_token" in response.json()["config"]


def test_drop_in_declarative_plugin_reload_enable(admin_client):
    tc = admin_client
    data_dir: Path = tc.tmp_path / "data"  # type: ignore[attr-defined]
    plugin_dir = data_dir / "plugins" / "demo-podcast"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "solune-plugin.toml").write_text(
        """
[plugin]
id = "demo.podcast"
name = "播客类型（落盘插件）"
version = "0.1.0"
solune_api = ">=1.0,<2.0"
type = ["capability"]
description = "drop-in demo"

[[capabilities]]
point = "media.kind"
name = "podcast"

[capabilities.meta]
kind = "podcast"
library_kind = "podcast"
label = "播客"
icon = "mic"
structure = "album"
extensions = ["mp3"]
""",
        encoding="utf-8",
    )
    reloaded = tc.post("/api/v1/admin/plugins/reload")
    assert reloaded.status_code == 200
    item = next(p for p in reloaded.json()["items"] if p["id"] == "demo.podcast")
    assert item["source"] == "data-dir"
    assert item["enabled"] is False and item["status"] == "disabled"

    enabled = tc.post("/api/v1/admin/plugins/demo.podcast/enable")
    assert enabled.json()["item"]["status"] == "running"
    kinds = tc.get("/api/v1/libraries").json()["kinds"]
    assert any(k["libraryKind"] == "podcast" and k["label"] == "播客" for k in kinds)


def test_guarded_http_enforces_domain_whitelist():
    client = GuardedHttp("demo.plugin", ["api.example.com", "*.tmdb.org"])
    assert client.is_allowed("https://api.example.com/v1?a=1") is True
    assert client.is_allowed("https://image.tmdb.org/t/p/w500/x.jpg") is True
    assert client.is_allowed("https://tmdb.org/path") is True
    assert client.is_allowed("https://evil.example.com/") is False
    assert client.is_allowed("https://api.example.com.evil.net/") is False

    async def _try():
        with pytest.raises(PermissionError):
            await client.get("https://not-allowed.example.org/secret")
        await client.aclose()

    import asyncio

    asyncio.run(_try())

    no_perm = GuardedHttp("empty.plugin", [])
    assert no_perm.is_allowed("https://anything.dev") is False


def test_plugin_db_namespace_guard():
    db = PluginDB("metadata.demo", sessionmaker=None)
    ok = db._prepare("CREATE TABLE IF NOT EXISTS {p}notes (id TEXT PRIMARY KEY, body TEXT)")
    assert db.prefix.startswith("px_metadata_demo_") and db.prefix.endswith("__")
    assert db.prefix != PluginDB("metadata-demo", sessionmaker=None).prefix
    assert db.prefix != PluginDB("metadata_demo", sessionmaker=None).prefix
    assert ok.startswith(f"CREATE TABLE IF NOT EXISTS {db.prefix}notes")
    assert db._prepare("INSERT INTO {p}notes (id, body) VALUES (:id, :body)")
    with pytest.raises(PermissionError):
        db._prepare("SELECT * FROM users")
    with pytest.raises(PermissionError):
        db._prepare("UPDATE px_other__notes SET body = 'x'")
    with pytest.raises(PermissionError):
        db._prepare("SELECT * FROM {p}notes n JOIN users u ON u.id = n.id")
