"""v0.1.4 interface & management API regression tests."""

from __future__ import annotations

from solune import __version__
from solune.main import _inject_runtime


def test_admin_cannot_demote_self_even_with_another_admin(admin_client):
    tc = admin_client
    me = tc.get("/api/v1/auth/me").json()["user"]
    # Create a second admin so the last-admin guard is not the reason for rejection.
    created = tc.post(
        "/api/v1/admin/users",
        json={
            "username": "second-admin",
            "password": "second-admin-pass",
            "role": "admin",
            "displayName": "Second",
        },
    )
    assert created.status_code == 200

    demote = tc.patch(f"/api/v1/admin/users/{me['id']}", json={"role": "user"})
    assert demote.status_code == 422
    assert demote.json()["error"]["code"] == "cannot_demote_self"
    assert tc.get("/api/v1/auth/me").json()["user"]["role"] == "admin"

    # Another admin can still be demoted normally.
    other = created.json()["user"]["id"]
    ok = tc.patch(f"/api/v1/admin/users/{other}", json={"role": "user"})
    assert ok.status_code == 200 and ok.json()["user"]["role"] == "user"


def test_runtime_config_injects_server_version():
    html = _inject_runtime(
        "<!doctype html><html><head><title>x</title></head><body></body></html>",
        base_path="/solune",
        admin=True,
    )
    assert f'"version": "{__version__}"' in html
    assert '"basePath": "/solune"' in html
    assert '"adminPath": "/solune/admin/"' in html
    assert '<base href="/solune/admin/" />' in html
    assert __version__ == "0.1.16"
