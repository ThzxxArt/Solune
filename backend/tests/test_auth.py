"""Auth, user management and permissions."""

from __future__ import annotations


def test_status_and_setup_flow(app_env):
    tc, _app, _tmp = app_env
    status = tc.get("/api/v1/auth/status").json()
    assert status["setupRequired"] is True
    assert status["version"] == "0.1.18"

    setup = tc.post(
        "/api/v1/auth/setup",
        json={"username": "admin", "password": "solune-admin-123", "displayName": "站长"},
    )
    assert setup.status_code == 200
    data = setup.json()
    assert data["user"]["role"] == "admin"
    assert data["accessToken"] and data["refreshToken"]

    again = tc.post("/api/v1/auth/setup", json={"username": "other", "password": "solune-admin-123"})
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "already_initialized"


def test_login_refresh_and_me(admin_client):
    tc = admin_client
    tc.headers.pop("Authorization", None)
    assert tc.get("/api/v1/auth/me").status_code == 401

    bad = tc.post("/api/v1/auth/login", json={"username": "admin", "password": "wrong-password"})
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "invalid_credentials"

    login = tc.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "solune-admin-123", "deviceName": "pytest"},
    )
    assert login.status_code == 200
    refresh_token = login.json()["refreshToken"]
    access = login.json()["accessToken"]

    rotated = tc.post("/api/v1/auth/refresh", json={"refreshToken": refresh_token})
    assert rotated.status_code == 200
    new_access = rotated.json()["accessToken"]
    assert new_access != access
    # old refresh token is single-use
    reused = tc.post("/api/v1/auth/refresh", json={"refreshToken": refresh_token})
    assert reused.status_code == 401

    me = tc.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {new_access}"})
    assert me.status_code == 200
    assert me.json()["permissions"]["isAdmin"] is True

    updated = tc.patch(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {new_access}"},
        json={"displayName": "新名字", "preferences": {"theme": "dark"}},
    )
    assert updated.status_code == 200
    assert updated.json()["user"]["displayName"] == "新名字"
    assert updated.json()["user"]["preferences"]["theme"] == "dark"
    tc.headers.update({"Authorization": f"Bearer {new_access}"})
    tc.admin_token = new_access  # type: ignore[attr-defined]


def test_user_management_and_admin_guard(admin_client):
    tc = admin_client
    created = tc.post(
        "/api/v1/admin/users",
        json={"username": "alice", "password": "alice-password-1", "displayName": "爱丽丝"},
    )
    assert created.status_code == 200
    alice = created.json()["user"]
    assert alice["role"] == "user"

    duplicate = tc.post("/api/v1/admin/users", json={"username": "alice", "password": "alice-password-1"})
    assert duplicate.status_code == 409

    login = tc.post("/api/v1/auth/login", json={"username": "alice", "password": "alice-password-1"})
    assert login.status_code == 200
    alice_headers = {"Authorization": f"Bearer {login.json()['accessToken']}"}
    forbidden = tc.get("/api/v1/admin/overview", headers=alice_headers)
    assert forbidden.status_code == 403
    assert tc.get("/api/v1/libraries", headers=alice_headers).status_code == 200

    # cannot demote the last admin
    admins = [u for u in tc.get("/api/v1/admin/users").json()["items"] if u["role"] == "admin"]
    demote = tc.patch(f"/api/v1/admin/users/{admins[0]['id']}", json={"role": "user"})
    assert demote.status_code == 422
    assert demote.json()["error"]["code"] == "last_admin"

    # disabled users can no longer use their tokens
    disabled = tc.patch(f"/api/v1/admin/users/{alice['id']}", json={"disabled": True})
    assert disabled.status_code == 200
    assert tc.get("/api/v1/auth/me", headers=alice_headers).status_code == 401

    deleted = tc.delete(f"/api/v1/admin/users/{alice['id']}")
    assert deleted.status_code == 200
    assert all(u["username"] != "alice" for u in tc.get("/api/v1/admin/users").json()["items"])


def test_api_keys(admin_client):
    tc = admin_client
    created = tc.post("/api/v1/auth/me/api-keys", json={"name": "脚本"})
    assert created.status_code == 200
    raw_key = created.json()["key"]
    assert raw_key.startswith("sl_")

    anonymous = tc.get("/api/v1/libraries", headers={"Authorization": f"Bearer {raw_key}"})
    assert anonymous.status_code == 200
    keys = tc.get("/api/v1/auth/me/api-keys").json()["items"]
    assert any(k["name"] == "脚本" for k in keys)

    removed = tc.delete(f"/api/v1/auth/me/api-keys/{created.json()['id']}")
    assert removed.status_code == 200
    assert tc.get("/api/v1/libraries", headers={"Authorization": f"Bearer {raw_key}"}).status_code == 401
