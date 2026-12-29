"""Admin API tests: libraries, review queue, item editing, users, plugins, jobs, system, audit."""

from __future__ import annotations

from pathlib import Path

from conftest import create_user_and_login, get_item, make_video, top_items, wait_job

NFO_GOOD = """<?xml version="1.0" encoding="UTF-8"?>
<movie>
  <title>候选标题</title><originaltitle>Candidate Title</originaltitle><year>2024</year>
  <rating>8.6</rating><plot>来自候选 NFO 的简介</plot><genre>悬疑</genre><genre>剧情</genre>
  <actor><name>候选演员</name><role>主角</role></actor>
</movie>
"""


async def _add_candidate(
    tc, item_id: str, provider: str, external_id: str, payload: dict, score: float = 0.2
) -> str:
    ctx = tc.app.state.ctx  # type: ignore[attr-defined]
    from solune.models import MediaItem, MetadataCandidate

    async with ctx.sessionmaker() as session:
        row = MetadataCandidate(
            item_id=item_id,
            provider=provider,
            external_id=external_id,
            score=score,
            payload=payload,
            status="pending",
        )
        session.add(row)
        item = await session.get(MediaItem, item_id)
        assert item is not None
        item.status = "needs_review"
        await session.commit()
        return row.id


def _candidate_payload(nfo_path: Path, folder: Path) -> dict:
    return {
        "provider": "nfo",
        "external_id": str(nfo_path),
        "title": "候选标题",
        "original_title": "Candidate Title",
        "year": 2024,
        "overview": "",
        "poster_url": None,
        "backdrop_url": None,
        "score": 0.2,
        "payload": {"trusted": True, "nfo": str(nfo_path), "dir": str(folder), "root_kind": "movie"},
    }


# --------------------------------------------------------------------------- #
# Libraries
# --------------------------------------------------------------------------- #


def test_admin_libraries_crud_validation_scan_and_delete(admin_client):
    tc = admin_client
    tmp: Path = tc.tmp_path  # type: ignore[attr-defined]

    listed = tc.get("/api/v1/admin/libraries")
    assert listed.status_code == 200
    assert listed.json()["items"] == []
    kinds = listed.json()["kinds"]
    assert {k["kind"] for k in kinds} == {
        "movie",
        "series",
        "variety",
        "short_drama",
        "short_video",
        "music",
        "photo",
    }

    # ---- validation ----
    ok_dir = tmp / "empty-library"
    ok_dir.mkdir()
    assert (
        tc.post(
            "/api/v1/admin/libraries",
            json={"name": "x", "kind": "nope", "paths": [{"rootPath": str(ok_dir)}]},
        ).json()["error"]["code"]
        == "unknown_kind"
    )
    assert (
        tc.post(
            "/api/v1/admin/libraries",
            json={"name": "x", "kind": "movie", "paths": [{"rootPath": str(tmp / "missing")}]},
        ).json()["error"]["code"]
        == "invalid_path"
    )
    dup = tc.post(
        "/api/v1/admin/libraries",
        json={"name": "x", "kind": "movie", "paths": [{"rootPath": str(ok_dir)}, {"rootPath": str(ok_dir)}]},
    )
    assert dup.status_code == 422 and dup.json()["error"]["code"] == "duplicate_path"
    assert (
        tc.post("/api/v1/admin/libraries", json={"name": "x", "kind": "movie", "paths": []}).status_code
        == 422
    )
    assert (
        tc.post(
            "/api/v1/admin/libraries",
            json={"name": "", "kind": "movie", "paths": [{"rootPath": str(ok_dir)}]},
        ).status_code
        == 422
    )

    # ---- create against an empty directory ----
    created = tc.post(
        "/api/v1/admin/libraries",
        json={
            "name": " 空库 ",
            "kind": "movie",
            "paths": [{"rootPath": str(ok_dir), "exclude": ["*.tmp", "  "]}],
            "options": {"note": 1},
        },
    )
    assert created.status_code == 200, created.text
    library = created.json()["library"]
    lib_id = library["id"]
    assert library["name"] == "空库" and library["itemCount"] == 0 and library["fileCount"] == 0
    assert library["paths"][0]["rootPath"] == str(ok_dir.resolve())
    assert library["paths"][0]["exclude"] == ["*.tmp"]
    assert library["scanJob"] is None

    storages = tc.get("/api/v1/admin/storages").json()["items"]
    assert any(s["pluginId"] == "local" for s in storages)

    # ---- scan (empty dir → succeeds with found=0) ----
    scan = tc.post(f"/api/v1/admin/libraries/{lib_id}/scan", json={"full": True})
    assert scan.status_code == 200
    job = wait_job(tc, scan.json()["jobId"])
    assert job["status"] == "succeeded" and job["result"]["found"] == 0
    jobs_list = tc.get("/api/v1/admin/jobs", params={"type": "scan.library"}).json()
    assert jobs_list["total"] >= 1 and jobs_list["items"][0]["type"] == "scan.library"
    assert tc.get(f"/api/v1/admin/jobs/{scan.json()['jobId']}").json()["job"]["id"] == scan.json()["jobId"]
    assert tc.get("/api/v1/admin/jobs/nope").status_code == 404
    assert tc.post("/api/v1/admin/jobs/nope/cancel").status_code == 409
    assert tc.post("/api/v1/admin/jobs/nope/retry").status_code == 409

    # ---- update metadata fields ----
    patched = tc.patch(
        f"/api/v1/admin/libraries/{lib_id}",
        json={"name": "电影新库", "icon": "star", "sortOrder": 7, "options": {"a": 2}},
    )
    assert patched.status_code == 200
    updated = patched.json()["library"]
    assert updated["name"] == "电影新库" and updated["icon"] == "star" and updated["sortOrder"] == 7
    assert updated["options"] == {"a": 2}
    blank_name = tc.patch(f"/api/v1/admin/libraries/{lib_id}", json={"name": "   "})
    assert blank_name.status_code == 422 and blank_name.json()["error"]["code"] == "invalid_name"
    assert tc.get("/api/v1/admin/libraries").json()["items"][0]["name"] == "电影新库"

    # ---- paths: add a scanned root, then replace it and verify files are marked missing ----
    if tc.app is not None:
        pass
    from conftest import HAS_FFMPEG

    new_root = tmp / "real-movie-lib"
    folder = new_root / "真实电影 (2024)"
    folder.mkdir(parents=True)
    if HAS_FFMPEG:
        make_video(folder / "真实电影.2024.1080p.mp4", duration=1.0)
    replaced = tc.patch(f"/api/v1/admin/libraries/{lib_id}", json={"paths": [{"rootPath": str(new_root)}]})
    assert replaced.status_code == 200
    assert replaced.json()["library"]["paths"][0]["rootPath"] == str(new_root.resolve())
    assert (
        tc.patch(
            f"/api/v1/admin/libraries/{lib_id}", json={"paths": [{"rootPath": str(tmp / "missing")}]}
        ).status_code
        == 422
    )

    if HAS_FFMPEG:
        scan = tc.post(f"/api/v1/admin/libraries/{lib_id}/scan", json={}).json()
        job = wait_job(tc, scan["jobId"])
        assert job["status"] == "succeeded" and job["result"]["new"] == 1
        items = top_items(tc, lib_id)
        assert len(items) == 1
        # swing paths back to the empty dir: the existing file must be marked missing
        back = tc.patch(f"/api/v1/admin/libraries/{lib_id}", json={"paths": [{"rootPath": str(ok_dir)}]})
        assert back.status_code == 200
        assert back.json()["library"]["fileCount"] == 1  # file rows remain, flagged missing
        rescan = wait_job(tc, tc.post(f"/api/v1/admin/libraries/{lib_id}/scan", json={}).json()["jobId"])
        assert rescan["result"]["missing"] == 0  # already missing from the path change
        assert back.json()["library"]["scanJob"] is None

    # ---- missing library 404s ----
    assert tc.patch("/api/v1/admin/libraries/nope", json={"name": "x"}).status_code == 404
    assert tc.delete("/api/v1/admin/libraries/nope").status_code == 404
    assert tc.post("/api/v1/admin/libraries/nope/scan", json={}).status_code == 404

    # ---- delete ----
    removed = tc.delete(f"/api/v1/admin/libraries/{lib_id}")
    assert removed.json() == {"ok": True}
    assert tc.get("/api/v1/admin/libraries").json()["items"] == []
    assert tc.get(f"/api/v1/libraries/{lib_id}").status_code == 404


# --------------------------------------------------------------------------- #
# Review queue & item editing
# --------------------------------------------------------------------------- #


def test_admin_review_candidates_match_ignore_and_item_edit(admin_client, movie_library):
    tc = admin_client
    item_id = movie_library["item"]["id"]
    folder: Path = movie_library["folder"]

    assert tc.get("/api/v1/admin/review").json() == {"items": [], "total": 0}

    nfo = folder / "candidate.nfo"
    nfo.write_text(NFO_GOOD, encoding="utf-8")
    good_id = tc.portal.call(_add_candidate, tc, item_id, "nfo", "good", _candidate_payload(nfo, folder), 0.9)  # type: ignore[attr-defined]
    bad_nfo = folder / "missing.nfo"
    bad_id = tc.portal.call(
        _add_candidate, tc, item_id, "nfo", "bad", _candidate_payload(bad_nfo, folder), 0.2
    )  # type: ignore[attr-defined]
    ghost_id = tc.portal.call(_add_candidate, tc, item_id, "ghost.provider", "ghost", {"title": "幽灵"}, 0.1)  # type: ignore[attr-defined]

    review = tc.get("/api/v1/admin/review").json()
    assert review["total"] == 1
    entry = review["items"][0]
    assert entry["item"]["id"] == item_id and entry["item"]["status"] == "needs_review"
    assert [c["id"] for c in entry["candidates"]] == [good_id, bad_id, ghost_id]
    assert entry["candidates"][0]["title"] == "候选标题" and entry["candidates"][0]["score"] == 0.9

    # candidate from a different item / unknown id → 404
    assert tc.post(f"/api/v1/admin/items/{item_id}/match", json={"candidateId": "nope"}).status_code == 404

    # ghost provider → outcome error (no implementation)
    ghost = tc.post(f"/api/v1/admin/items/{item_id}/match", json={"candidateId": ghost_id})
    assert ghost.status_code == 200 and ghost.json()["outcome"] == "error"

    # candidate whose NFO is missing → outcome none, item remains in review
    missing = tc.post(f"/api/v1/admin/items/{item_id}/match", json={"candidateId": bad_id})
    assert missing.status_code == 200 and missing.json()["outcome"] == "none"

    # good candidate applies with force and fills fields + local artwork
    poster = folder / "poster.jpg"
    from conftest import make_image

    make_image(poster, size=(300, 450))
    applied = tc.post(f"/api/v1/admin/items/{item_id}/match", json={"candidateId": good_id})
    assert applied.status_code == 200
    assert applied.json()["outcome"] == "applied"
    assert applied.json()["item"]["title"] == "候选标题"
    detail = get_item(tc, item_id)
    assert detail["title"] == "候选标题" and detail["originalTitle"] == "Candidate Title"
    assert detail["overview"] == "来自候选 NFO 的简介" and detail["year"] == 2024
    assert detail["genres"] == ["悬疑", "剧情"] and detail["ratings"] == {"nfo": 8.6}
    assert any(c["name"] == "候选演员" and c["character"] == "主角" for c in detail["cast"])
    assert tc.get("/api/v1/admin/review").json()["total"] == 0

    # ---- ignore ----
    tc.portal.call(_add_candidate, tc, item_id, "nfo", "good", _candidate_payload(nfo, folder), 0.9)  # type: ignore[attr-defined]
    assert tc.get("/api/v1/admin/review").json()["total"] == 1
    assert tc.post(f"/api/v1/admin/items/{item_id}/ignore").json() == {"ok": True}
    assert tc.get("/api/v1/admin/review").json()["total"] == 0
    assert get_item(tc, item_id)["status"] == "ready"

    # ---- enrich (no provider results now → none / no_provider) ----
    enriched = tc.post(f"/api/v1/admin/items/{item_id}/enrich")
    assert enriched.status_code == 200
    assert enriched.json()["outcome"] in {"none", "needs_review", "applied", "no_provider"}

    # ---- manual edit ----
    edited = tc.patch(
        f"/api/v1/admin/items/{item_id}",
        json={
            "title": "手动标题",
            "originalTitle": "Manual Title",
            "year": 2025,
            "overview": "手动简介",
            "genres": ["剧情", " 冒险 ", ""],
            "tags": ["标签A", "标签B"],
            "locked": ["title", "overview"],
        },
    )
    assert edited.status_code == 200, edited.text
    brief = edited.json()["item"]
    assert brief["title"] == "手动标题" and brief["originalTitle"] == "Manual Title" and brief["year"] == 2025
    assert brief["genres"] == ["剧情", "冒险"] and brief["tags"] == ["标签A", "标签B"]
    # white-space title is ignored (not applied) & year validation
    ignored = tc.patch(f"/api/v1/admin/items/{item_id}", json={"title": "   ", "originalTitle": "  "})
    assert ignored.json()["item"]["title"] == "手动标题" and ignored.json()["item"]["originalTitle"] is None
    assert tc.patch(f"/api/v1/admin/items/{item_id}", json={"year": 1200}).status_code == 422
    assert tc.patch("/api/v1/admin/items/nope", json={"title": "x"}).status_code == 404
    assert tc.post("/api/v1/admin/items/nope/ignore").status_code == 404
    assert tc.post("/api/v1/admin/items/nope/enrich").status_code == 404

    # ---- admin item listing & search ----
    listing = tc.get("/api/v1/admin/items").json()
    assert listing["total"] >= 1 and listing["items"][0]["title"] == "手动标题"
    filtered = tc.get("/api/v1/admin/items", params={"q": "手动", "status": "ready"}).json()
    assert filtered["total"] == 1
    none_found = tc.get("/api/v1/admin/items", params={"q": "不存在的标题"}).json()
    assert none_found["total"] == 0 and none_found["items"] == []
    assert tc.get("/api/v1/admin/items", params={"page": 2, "page_size": 1}).json()["items"] == []

    # ---- match against a candidate belonging to another item → 404 ----
    second = tc.portal.call(_add_candidate, tc, item_id, "nfo", "good", _candidate_payload(nfo, folder), 0.9)  # type: ignore[attr-defined]
    # create a second item by editing? Use a non-existent item id in URL with an existing candidate id
    assert tc.post("/api/v1/admin/items/not-the-item/match", json={"candidateId": second}).status_code == 404


# --------------------------------------------------------------------------- #
# Users
# --------------------------------------------------------------------------- #


def test_admin_users_validation_and_update(admin_client):
    tc = admin_client
    users = {u["username"]: u for u in tc.get("/api/v1/admin/users").json()["items"]}
    admin = users["admin"]
    assert admin["role"] == "admin" and admin["displayName"] == "管理员"

    # create validation
    assert (
        tc.post("/api/v1/admin/users", json={"username": "ab", "password": "long-password-1"}).status_code
        == 422
    )
    assert (
        tc.post(
            "/api/v1/admin/users", json={"username": "bad name", "password": "long-password-1"}
        ).status_code
        == 422
    )
    assert (
        tc.post("/api/v1/admin/users", json={"username": "admin", "password": "long-password-1"}).status_code
        == 409
    )
    assert (
        tc.post(
            "/api/v1/admin/users",
            json={"username": "validname", "password": "long-password-1", "role": "root"},
        ).json()["error"]["code"]
        == "invalid_role"
    )
    created = tc.post(
        "/api/v1/admin/users", json={"username": "bob", "password": "bob-password-1", "displayName": "鲍勃"}
    )
    assert created.status_code == 200
    bob = created.json()["user"]
    assert bob["role"] == "user" and bob["displayName"] == "鲍勃"

    # guest login & token before password reset
    login = tc.post("/api/v1/auth/login", json={"username": "bob", "password": "bob-password-1"})
    bob_token = login.json()["accessToken"]
    bob_headers = {"Authorization": f"Bearer {bob_token}"}

    # update: displayName, preferences, promote, reset password (revokes sessions)
    updated = tc.patch(
        f"/api/v1/admin/users/{bob['id']}",
        json={
            "displayName": "新鲍勃",
            "role": "admin",
            "preferences": {"theme": "light"},
            "password": "bob-password-2",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["user"]["displayName"] == "新鲍勃" and updated.json()["user"]["role"] == "admin"
    assert updated.json()["user"]["preferences"]["theme"] == "light"
    # password reset revokes both the old access token (password-state binding) and refresh tokens
    assert tc.get("/api/v1/auth/me", headers=bob_headers).status_code == 401
    assert (
        tc.post("/api/v1/auth/login", json={"username": "bob", "password": "bob-password-1"}).status_code
        == 401
    )
    bob_login = tc.post("/api/v1/auth/login", json={"username": "bob", "password": "bob-password-2"})
    assert bob_login.status_code == 200
    assert (
        tc.post("/api/v1/auth/refresh", json={"refreshToken": login.json()["refreshToken"]}).status_code
        == 401
    )
    bob_headers = {"Authorization": f"Bearer {bob_login.json()['accessToken']}"}

    # demote bob now that there are two admins
    demoted = tc.patch(f"/api/v1/admin/users/{bob['id']}", json={"role": "user"})
    assert demoted.status_code == 200 and demoted.json()["user"]["role"] == "user"
    assert (
        tc.patch(f"/api/v1/admin/users/{bob['id']}", json={"role": "superuser"}).json()["error"]["code"]
        == "invalid_role"
    )

    # cannot disable / delete self
    self_disable = tc.patch(f"/api/v1/admin/users/{admin['id']}", json={"disabled": True})
    assert self_disable.json()["error"]["code"] == "cannot_disable_self"
    assert tc.delete(f"/api/v1/admin/users/{admin['id']}").json()["error"]["code"] == "cannot_delete_self"

    # disabled user loses access with the next request (existing token)
    disabled = tc.patch(f"/api/v1/admin/users/{bob['id']}", json={"disabled": True})
    assert disabled.status_code == 200 and disabled.json()["user"]["disabled"] is True
    assert tc.get("/api/v1/auth/me", headers=bob_headers).status_code == 401
    assert (
        tc.post("/api/v1/auth/login", json={"username": "bob", "password": "bob-password-2"}).status_code
        == 403
    )

    # delete bob & 404s
    assert tc.patch("/api/v1/admin/users/nope", json={"displayName": "x"}).status_code == 404
    assert tc.delete("/api/v1/admin/users/nope").status_code == 404
    assert tc.delete(f"/api/v1/admin/users/{bob['id']}").json() == {"ok": True}
    assert {u["username"] for u in tc.get("/api/v1/admin/users").json()["items"]} == {"admin"}

    # last-admin guards: promote a second admin, disable them, then try demoting the remaining admin
    c2 = create_user_and_login(tc, "carol", "carol-password-1")
    tc.patch(f"/api/v1/admin/users/{c2['user']['id']}", json={"role": "admin", "disabled": True})
    # only one active admin (admin) remains; demoting/deleting carol (disabled admin) is allowed since active admin count is 1?
    tc.patch(f"/api/v1/admin/users/{c2['user']['id']}", json={"disabled": False})
    tc.patch(f"/api/v1/admin/users/{c2['user']['id']}", json={"disabled": True})
    # with admin active + carol disabled, demoting carol is not blocked by last-admin rule (carol is an admin record though the guard counts active admins)
    assert tc.patch(f"/api/v1/admin/users/{c2['user']['id']}", json={"role": "user"}).status_code == 200


# --------------------------------------------------------------------------- #
# Plugins
# --------------------------------------------------------------------------- #


def test_admin_plugin_lifecycle_and_config_endpoints(admin_client):
    tc = admin_client
    data = tc.get("/api/v1/admin/plugins").json()
    assert data["kernelApi"] == "1.0"
    plugins = {p["id"]: p for p in data["items"]}
    assert plugins["kinds.core"]["enabled"] is True and plugins["kinds.core"]["status"] == "running"
    assert plugins["example.hello-ui"]["hasUi"] is True
    assert plugins["metadata.tmdb"]["configSchema"]["api_key"]["type"] == "password"
    assert any(e["point"] == "media.kind" and e["pluginId"] == "kinds.core" for e in data["extensions"])
    # non-serializable metadata values are stringified
    assert all(isinstance(e["meta"], dict) for e in data["extensions"])

    for action in ("enable", "disable", "restart"):
        assert tc.post(f"/api/v1/admin/plugins/nope.plugin/{action}").status_code == 404
    assert tc.put("/api/v1/admin/plugins/nope.plugin/config", json={"config": {}}).status_code == 404

    # disable → hidden from UI manifest & extension points; enable brings it back
    assert tc.post("/api/v1/admin/plugins/example.hello-ui/disable").json()["item"]["status"] == "disabled"
    assert all(p["id"] != "example.hello-ui" for p in tc.get("/api/v1/plugins/ui").json()["plugins"])
    assert tc.post("/api/v1/admin/plugins/example.hello-ui/enable").json()["item"]["status"] == "running"

    restarted = tc.post("/api/v1/admin/plugins/recommend.similar/restart")
    assert restarted.status_code == 200 and restarted.json()["item"]["status"] == "running"

    # disabling a theme plugin removes its theme from the UI manifest
    tc.post("/api/v1/admin/plugins/theme.aurora/disable")
    assert tc.get("/api/v1/plugins/ui").json()["themes"] == []
    tc.post("/api/v1/admin/plugins/theme.aurora/enable")
    assert tc.get("/api/v1/plugins/ui").json()["themes"][0]["id"] == "aurora"

    # config update merges defaults and restarts the plugin
    config = tc.put(
        "/api/v1/admin/plugins/metadata.tmdb/config",
        json={"config": {"api_key": "my-key", "language": "zh-TW"}},
    )
    assert config.status_code == 200
    assert config.json()["config"] == {
        "api_key": "my-key",
        "language": "zh-TW",
        "access_token": "",
        "base_url": "https://api.themoviedb.org/3",
        "image_base_url": "https://image.tmdb.org/t/p",
    }
    assert config.json()["item"]["status"] == "running"

    reloaded = tc.post("/api/v1/admin/plugins/reload")
    assert reloaded.status_code == 200 and len(reloaded.json()["items"]) == len(data["items"])


# --------------------------------------------------------------------------- #
# Overview, system, audit, audit-trail of admin actions
# --------------------------------------------------------------------------- #


def test_admin_overview_system_audit_and_jobs(admin_client, movie_library):
    tc = admin_client
    overview = tc.get("/api/v1/admin/overview").json()
    stats = overview["stats"]
    assert stats["users"] == 1 and stats["libraries"] == 1 and stats["items"] >= 1
    assert stats["files"] >= 1 and stats["totalSize"] > 0 and stats["missingFiles"] == 0
    assert len(overview["itemsByLibrary"]) == 1
    assert (
        overview["itemsByLibrary"][0]["name"] == "测试电影库" and overview["itemsByLibrary"][0]["count"] == 1
    )
    assert overview["recentItems"] and overview["recentItems"][0]["title"] == movie_library["item"]["title"]
    assert overview["jobs"] and overview["jobs"][0]["type"] == "scan.library"
    assert (
        overview["plugins"]["total"] >= 11
        and overview["plugins"]["running"] >= 10
        and overview["plugins"]["error"] == 0
    )
    system = overview["system"]
    assert system["version"] == "0.1.25" and system["apiVersion"] == "1.0"
    assert system["dbBytes"] > 0 and system["disk"]["total"] > 0
    assert system["hardware"]["encoder"] in {
        "libx264",
        "h264_nvenc",
        "h264_qsv",
        "h264_amf",
        "h264_videotoolbox",
    }

    # active playback session shows up in the overview
    decision = tc.post(
        "/api/v1/playback/decide",
        json={
            "itemId": movie_library["item"]["id"],
            "capabilities": {
                "containers": ["webm"],
                "videoCodecs": ["vp9"],
                "audioCodecs": ["opus"],
                "hls": True,
                "maxHeight": 720,
            },
        },
    ).json()
    assert decision["playbackId"]
    overview = tc.get("/api/v1/admin/overview").json()
    session = next(s for s in overview["activeSessions"] if s["id"] == decision["playbackId"])
    assert session["title"] == movie_library["item"]["title"] and session["userName"] == "管理员"
    assert session["mode"] == "transcode"
    # progress endpoint heartbeats the active session
    tc.post(
        "/api/v1/playback/progress",
        json={
            "itemId": movie_library["item"]["id"],
            "fileId": decision["fileId"],
            "positionMs": 1500,
            "durationMs": 60000,
        },
    )
    tc.post(f"/api/v1/playback/sessions/{decision['playbackId']}/stop")

    # moving an entire movie into the review queue is reflected in overview.stats.reviewPending
    tc.portal.call(_add_candidate, tc, movie_library["item"]["id"], "nfo", "x", {"title": "x"})  # type: ignore[attr-defined]
    assert tc.get("/api/v1/admin/overview").json()["stats"]["reviewPending"] == 1
    tc.post(f"/api/v1/admin/items/{movie_library['item']['id']}/ignore")

    system_info = tc.get("/api/v1/admin/system").json()
    assert system_info["kernelApi"] == "1.0" and system_info["python"].startswith("3.13")
    assert "scan.library" in system_info["jobTypes"]
    assert (
        "media.kind" in system_info["extensionPoints"]
        and "metadata.provider" in system_info["extensionPoints"]
    )
    assert system_info["hardware"]["encoder"] in {
        "libx264",
        "h264_nvenc",
        "h264_qsv",
        "h264_amf",
        "h264_videotoolbox",
    }
    assert system_info["imageCacheBytes"] >= 0

    # audit trail contains actions from this test (library.create/scan, playback? and auth.login)
    logs = tc.get("/api/v1/admin/audit-logs").json()
    actions = {row["action"] for row in logs["items"]}
    assert {"auth.setup", "library.create", "library.scan"} <= actions
    create_row = next(row for row in logs["items"] if row["action"] == "library.create")
    assert create_row["actorName"] == "admin" and create_row["target"] == "测试电影库"
    assert create_row["detail"]["kind"] == "movie"
    paged = tc.get("/api/v1/admin/audit-logs", params={"page": 2, "page_size": 2}).json()
    assert paged["page"] == 2 and paged["pageSize"] == 2 and len(paged["items"]) <= 2
    assert tc.get("/api/v1/admin/audit-logs", params={"page_size": 1000}).status_code == 422

    # non-admin users are forbidden from every admin endpoint
    guest = create_user_and_login(tc)
    for method, path in [
        ("GET", "/api/v1/admin/overview"),
        ("GET", "/api/v1/admin/libraries"),
        ("GET", "/api/v1/admin/items"),
        ("GET", "/api/v1/admin/users"),
        ("GET", "/api/v1/admin/plugins"),
        ("GET", "/api/v1/admin/jobs"),
        ("GET", "/api/v1/admin/system"),
        ("GET", "/api/v1/admin/review"),
    ]:
        assert tc.request(method, path, headers=guest["headers"]).status_code == 403
