"""SPA static hosting, HTTP middleware and plugin runtime guard tests."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import httpx
import pytest

from solune.config import Settings
from solune.main import _default_dist, _spa_handler, create_app
from solune.models import KvCache, utcnow
from solune.plugins.runtime import GuardedHttp, PluginDB, PluginKV, _module_dir, manifest_permissions

# --------------------------------------------------------------------------- #
# SPA hosting & middleware
# --------------------------------------------------------------------------- #


def test_spa_mounting_static_assets_health_and_security_headers(tmp_path: Path):
    web = tmp_path / "web"
    admin = tmp_path / "admin"
    (web / "assets").mkdir(parents=True)
    (admin / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<!doctype html><title>web-index</title>", encoding="utf-8")
    (web / "assets" / "web.js").write_text("console.log('web')", encoding="utf-8")
    (admin / "index.html").write_text("<!doctype html><title>admin-index</title>", encoding="utf-8")
    (admin / "assets" / "admin.js").write_text("console.log('admin')", encoding="utf-8")

    settings = Settings(
        data_dir=tmp_path / "data",
        web_dist=web,
        admin_dist=admin,
        secret_key="spa-test-secret-key-for-solune-tests-0123456789",
        cors_origins=["https://app.example.com"],
    )
    app = create_app(settings)
    from fastapi.testclient import TestClient

    with TestClient(app) as tc:
        health = tc.get("/healthz")
        assert health.status_code == 200 and health.json() == {"status": "ok", "version": "0.1.17"}
        assert health.headers["access-control-allow-origin"] == "*"
        assert health.headers["cache-control"] == "no-store"
        assert health.headers["x-content-type-options"] == "nosniff"
        assert health.headers["x-frame-options"] == "SAMEORIGIN"
        assert "camera=()" in health.headers["permissions-policy"]
        assert health.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert health.headers["x-request-id"]
        assert (
            tc.get("/healthz", headers={"X-Request-Id": "my-request-id"}).headers["x-request-id"]
            == "my-request-id"
        )

        # Web SPA: index, client-side routes, hashed assets
        root = tc.get("/")
        assert root.status_code == 200 and "web-index" in root.text
        assert root.headers["content-type"].startswith("text/html")
        assert root.headers["cache-control"] == "no-cache"
        assert "web-index" in tc.get("/collections/abc").text
        assert "web-index" in tc.get("/settings").text
        asset = tc.get("/assets/web.js")
        assert asset.status_code == 200 and "console.log('web')" in asset.text

        # Admin SPA lives under /admin and is registered before the web catch-all
        admin_root = tc.get("/admin")
        assert admin_root.status_code == 200 and "admin-index" in admin_root.text
        assert "admin-index" in tc.get("/admin/items").text
        assert "admin-index" in tc.get("/admin/settings/plugins").text
        admin_asset = tc.get("/admin/assets/admin.js")
        assert admin_asset.status_code == 200 and "console.log('admin')" in admin_asset.text

        # Unmatched API paths stay JSON 404s instead of falling back to the SPA
        for path in ("/api", "/api/", "/api/v1/does-not-exist", "/api/anything-else"):
            missing = tc.get(path)
            assert missing.status_code == 404, path
            assert missing.headers["content-type"].startswith("application/json")
            assert missing.json()["error"]["code"] == "not_found"
            assert "web-index" not in missing.text

        # CORS preflight is handled by the middleware
        preflight = tc.options(
            "/healthz",
            headers={
                "Origin": "https://app.example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert preflight.headers.get("access-control-allow-origin") == "https://app.example.com"
        # Native shell origins (file://, tauri://, capacitor://) are opaque/custom; probe preflight
        # without an Origin header still receives a cache-busted permissive response.
        native_preflight = tc.options("/healthz")
        assert native_preflight.status_code == 204
        assert native_preflight.headers.get("access-control-allow-origin") == "*"
        assert native_preflight.headers.get("cache-control") == "no-store"


def test_spa_handler_edge_cases(tmp_path: Path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("INDEX", encoding="utf-8")
    (dist / "app.js").write_text("APP", encoding="utf-8")
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET", encoding="utf-8")
    handler = _spa_handler(dist)

    import asyncio

    async def call(path: str):
        return await handler(path)

    async def run():
        # static file inside the dist root
        ok = await call("app.js")
        assert Path(ok.path).name == "app.js"
        # directory path falls back to index with runtime <base> injection so relative assets work
        nested = await call("some/deep/route")
        body = nested.body.decode()
        assert nested.status_code == 200 and "INDEX" in body
        assert '<base href="/" />' in body and "window.__SOLUNE_CONFIG__" in body
        # api-like paths never fall through to index
        api = await call("api/v1/missing")
        assert api.status_code == 404 and b"not_found" in api.body
        # traversal outside the root falls back to index rather than leaking files
        escaped = await call("../secret.txt")
        assert escaped.status_code == 200 and "INDEX" in escaped.body.decode()
        assert "TOP-SECRET" not in escaped.body.decode()

    asyncio.run(run())
    # _default_dist only returns an existing frontend dist directory
    assert _default_dist("definitely-not-a-frontend") is None


def test_default_dist_supports_bundled_wheel_assets(tmp_path: Path, monkeypatch):
    import solune.main as main_module

    pkg = tmp_path / "site-packages" / "solune"
    (pkg / "_static" / "web").mkdir(parents=True)
    (pkg / "_static" / "web" / "index.html").write_text("BUNDLED", encoding="utf-8")
    (pkg / "main.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(main_module, "__file__", str(pkg / "main.py"))
    assert main_module._default_dist("web") == pkg / "_static" / "web"
    assert main_module._default_dist("admin") is None


# --------------------------------------------------------------------------- #
# Plugin runtime service guards
# --------------------------------------------------------------------------- #


@pytest.mark.asyncio
async def test_plugin_db_namespace_isolation_and_queries(bare_ctx):
    db = PluginDB("Demo.Plugin", bare_ctx.sessionmaker)
    assert db.prefix.startswith("px_demo_plugin_") and db.prefix.endswith("__")

    # DDL through the {p} placeholder is allowed and executescript splits statements
    await db.executescript(
        """
        CREATE TABLE IF NOT EXISTS {p}notes (id INTEGER PRIMARY KEY, title TEXT);
        CREATE TABLE IF NOT EXISTS {p}tags (id INTEGER PRIMARY KEY, name TEXT);
        """
    )
    assert await db.execute("INSERT INTO {p}notes (title) VALUES (:t)", {"t": "第一条"}) == 1
    assert await db.execute("INSERT INTO {p}notes (title) VALUES (:t)", {"t": "第二条"}) == 1
    assert await db.execute("UPDATE {p}notes SET title = :t WHERE id = 1", {"t": "已更新"}) == 1
    rows = await db.fetch_all("SELECT id, title FROM {p}notes ORDER BY id")
    assert rows == [{"id": 1, "title": "已更新"}, {"id": 2, "title": "第二条"}]
    assert await db.fetch_one("SELECT title FROM {p}notes WHERE id = 2") == {"title": "第二条"}
    assert await db.fetch_one("SELECT title FROM {p}notes WHERE id = 99") is None
    # executescript skips empty statements
    await db.executescript(" ; ; ")
    # SQL keywords are ignored by the table guard
    assert await db.fetch_all("SELECT id FROM {p}notes WHERE id IN (SELECT id FROM {p}notes)") == [
        {"id": 1},
        {"id": 2},
    ]
    # JOIN ... ON aliases are allowed as long as both tables are in the plugin namespace.
    assert await db.fetch_all("SELECT n.title FROM {p}notes n JOIN {p}tags t ON t.name = n.title") == []
    assert db._prepare("CREATE INDEX {p}idx_notes_title ON {p}notes (title)")
    assert db._prepare("ALTER TABLE {p}notes RENAME TO {p}notes_old")
    assert db._prepare("SELECT * FROM ({p}notes)")

    # cross-namespace table access is denied in every statement shape
    for sql in (
        "SELECT * FROM users",
        "SELECT * FROM {p}notes JOIN libraries ON libraries.id = 1",
        "INSERT INTO sessions (id) VALUES ('x')",
        "UPDATE plugin_records SET enabled = 0",
        "DELETE FROM \"libraries\" WHERE id = 'x'",
        "CREATE TABLE IF NOT EXISTS other_table (id INTEGER)",
        "SELECT * FROM sqlite_master",
        "SELECT * FROM [users]",
        "SELECT * FROM `users`",
        "SELECT * FROM (users)",
        "SELECT * FROM {p}notes JOIN (users)",
        "SELECT * FROM {p}notes, (users)",
        "INSERT INTO {p}notes (title) SELECT title FROM (users)",
        "ALTER TABLE {p}notes RENAME TO evil",
        "SELECT * FROM /**/ users",
        "SELECT 1 FROM {p}notes; DELETE FROM users",
        "PRAGMA table_info(users)",
        "ATTACH DATABASE ':memory:' AS evil",
        "CREATE TRIGGER evil AFTER INSERT ON {p}notes BEGIN DELETE FROM users; END",
    ):
        with pytest.raises(PermissionError):
            await db.fetch_all(sql)

    # raw table names without the placeholder are also blocked
    with pytest.raises(PermissionError):
        await db.execute("DELETE FROM notes")


def test_guarded_http_allowlist_and_requests():
    http = GuardedHttp("demo.plugin", ["api.example.com", "*.cdn.example.com", "*."])
    assert http.is_allowed("https://api.example.com/path") is True
    assert http.is_allowed("https://API.EXAMPLE.COM./path") is True
    assert http.is_allowed("https://img.cdn.example.com/a.jpg") is True
    assert http.is_allowed("https://cdn.example.com/a.jpg") is True
    assert http.is_allowed("https://evildomain.example.org") is False
    assert http.is_allowed("https://example.com.evil.net") is False
    assert http.is_allowed("not a url") is False

    wildcard = GuardedHttp("demo.plugin", "*")
    assert wildcard.is_allowed("https://anything.invalid/x") is True

    single = GuardedHttp("demo.plugin", "only.example.com")
    assert single._allowed == ["only.example.com"]
    none = GuardedHttp("demo.plugin", None)
    assert none.is_allowed("https://anything.invalid") is False
    assert isinstance(none._client, httpx.AsyncClient)

    import asyncio

    async def run():
        with pytest.raises(PermissionError):
            await http.get("https://blocked.example.org/data")

        seen: list[tuple[str, str]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append((request.method, str(request.url)))
            return httpx.Response(200, json={"ok": True})

        await http.aclose()
        http._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        got = await http.get("https://api.example.com/items")
        assert got.status_code == 200 and got.json() == {"ok": True}
        posted = await http.post("https://img.cdn.example.com/hook", json={"a": 1})
        assert posted.status_code == 200
        assert seen == [
            ("GET", "https://api.example.com/items"),
            ("POST", "https://img.cdn.example.com/hook"),
        ]
        await http.aclose()
        await wildcard.aclose()
        await single.aclose()
        await none.aclose()

    asyncio.run(run())

    async def redirects() -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/start":
                return httpx.Response(307, headers={"location": "https://evil.example/x"})
            if request.url.path == "/loop":
                return httpx.Response(302, headers={"location": "/loop"})
            return httpx.Response(200, json={"path": request.url.path})

        guarded = GuardedHttp("demo.plugin", ["allowed.example"])
        await guarded.aclose()
        guarded._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        with pytest.raises(PermissionError):
            await guarded.get("https://allowed.example/start")
        with pytest.raises(PermissionError):
            await guarded.get("https://allowed.example/loop")
        await guarded.aclose()

    asyncio.run(redirects())


@pytest.mark.asyncio
async def test_plugin_kv_set_get_expiry_and_overwrite(bare_ctx):
    kv = PluginKV("demo.plugin", bare_ctx.sessionmaker)
    long_key = kv._key("k" * 400)
    assert len(long_key) <= 250 and long_key.startswith("demo.plugin:")
    assert long_key != ("demo.plugin:" + "k" * 400)[:250]
    assert long_key == kv._key("k" * 400)
    assert await kv.get("missing") is None
    assert await kv.get("missing", "fallback") == "fallback"
    await kv.set("name", "拾光")
    assert await kv.get("name") == "拾光"
    # ttl-less overwrite keeps the single row
    await kv.set("name", {"nested": [1, 2]})
    assert await kv.get("name") == {"nested": [1, 2]}
    await kv.set("temp", "value", ttl_seconds=60)
    assert await kv.get("temp") == "value"

    # expired entries return the default; malformed payloads are treated as absent
    async with bare_ctx.sessionmaker() as session:
        row = await session.get(KvCache, "demo.plugin:expired")
        assert row is None
        session.add(
            KvCache(
                key="demo.plugin:expired",
                plugin_id="demo.plugin",
                value={"v": "old"},
                expires_at=utcnow() - dt.timedelta(seconds=1),
            )
        )
        session.add(
            KvCache(key="demo.plugin:weird", plugin_id="demo.plugin", value={"other": 1}, expires_at=None)
        )
        await session.commit()
    assert await kv.get("expired", "gone") == "gone"
    assert await kv.get("weird", "gone") == "gone"


def test_manifest_permissions_and_module_dir_defaults():
    assert manifest_permissions({}) == {}
    manifest = {
        "permissions": {
            "net": {"outbound": ["api.example.com"]},
            "storage": {"read": ["movies"]},
        }
    }
    perms = manifest_permissions(manifest)
    assert perms["net"]["outbound"] == ["api.example.com"]
    assert perms["storage"]["read"] == ["movies"]
    # untyped/unknown permission sections are passed through
    assert manifest_permissions({"permissions": {"custom": True}}) == {"custom": True}
    assert manifest_permissions({"permissions": None}) == {}
    assert _module_dir(object()) is None
