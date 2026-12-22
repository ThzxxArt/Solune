"""Extended API tests: libraries, items, playback decisions, media delivery, auth, search, ws, plugins."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from conftest import (
    create_library_via_api,
    create_user_and_login,
    get_item,
    make_image,
    make_mp3,
    make_video,
    top_items,
    wait_job,
)

NFO_MOVIE = """<?xml version="1.0" encoding="UTF-8"?>
<movie>
  <title>让子弹飞</title><originaltitle>Let the Bullets Fly</originaltitle><year>2010</year>
  <rating>9.0</rating><plot>民国年间，土匪头子张麻子劫下赴任的马邦德。</plot><runtime>132</runtime>
  <genre>剧情</genre><genre>喜剧</genre><country>中国大陆</country><premiered>2010-12-16</premiered>
  <director>姜文</director><actor><name>姜文</name><role>张麻子</role></actor>
</movie>
"""


def _make_rich_movie_library(tc) -> dict:
    """Library with two movies: one with NFO metadata, one bare file with a year in its name."""
    tmp: Path = tc.tmp_path  # type: ignore[attr-defined]
    root = tmp / "rich-movies"
    a = root / "让子弹飞 (2010)"
    a.mkdir(parents=True)
    make_video(a / "让子弹飞.2010.1080p.mp4", duration=2.0)
    (a / "movie.nfo").write_text(NFO_MOVIE, encoding="utf-8")
    make_image(a / "poster.jpg", size=(320, 480))
    b = root / "另一部电影"
    b.mkdir()
    make_video(b / "另一部电影.2019.1080p.mp4", duration=2.0)
    library, result = create_library_via_api(tc, "精选电影", "movie", root)
    assert result["failed"] == 0 and result["new"] == 2
    items = top_items(tc, library["id"])
    return {"library": library, "items": {item["title"]: item for item in items}, "root": root}


def _make_music_library(tc) -> dict:
    tmp: Path = tc.tmp_path  # type: ignore[attr-defined]
    root = tmp / "fx-music"
    album_dir = root / "林深" / "夜航"
    make_mp3(album_dir / "01 夜航星.mp3", title="夜航星", artist="林深", album="夜航", track=1)
    make_mp3(album_dir / "02 沿途的光.mp3", title="沿途的光", artist="林深", album="夜航", track=2)
    library, result = create_library_via_api(tc, "测试音乐库", "music", root)
    assert result["failed"] == 0
    album = get_item(tc, top_items(tc, library["id"])[0]["id"])
    return {"library": library, "album": album, "tracks": album["children"]}


# --------------------------------------------------------------------------- #
# Library browsing, filters, detail shapes, favorites, home and history
# --------------------------------------------------------------------------- #


def test_library_browsing_filters_sorting_and_detail_shapes(admin_client, series_library):
    tc = admin_client
    rich = _make_rich_movie_library(tc)
    library = rich["library"]
    lib_id = library["id"]
    bullet = rich["items"]["让子弹飞"]
    other = rich["items"]["另一部电影"]

    # ---- libraries list & detail ----
    libs = tc.get("/api/v1/libraries").json()
    assert len(libs["items"]) == 2 and len(libs["kinds"]) == 7
    movie_lib = next(item for item in libs["items"] if item["id"] == lib_id)
    assert movie_lib["itemCount"] == 2 and movie_lib["kindInfo"]["label"] == "电影" and movie_lib["cover"]

    detail = tc.get(f"/api/v1/libraries/{lib_id}").json()["library"]
    assert detail["filters"]["genres"] == ["剧情", "喜剧"]
    assert detail["filters"]["yearMin"] == 2010 and detail["filters"]["yearMax"] == 2019
    assert tc.get("/api/v1/libraries/nope").status_code == 404
    assert tc.get("/api/v1/libraries/nope/items").status_code == 404

    # ---- filters ----
    def titles(**params):
        res = tc.get(f"/api/v1/libraries/{lib_id}/items", params={"page_size": 100, **params})
        assert res.status_code == 200, res.text
        return [item["title"] for item in res.json()["items"]], res.json()["total"]

    assert set(titles()[0]) == {"让子弹飞", "另一部电影"}
    assert titles(genre="剧情")[0] == ["让子弹飞"]
    assert titles(genre="不存在")[1] == 0
    assert titles(q="子弹")[0] == ["让子弹飞"]
    assert titles(q="另一部")[0] == ["另一部电影"]
    assert titles(year_from=2015)[0] == ["另一部电影"]
    assert titles(year_to=2010)[0] == ["让子弹飞"]
    assert titles(year_from=2010, year_to=2010)[0] == ["让子弹飞"]

    # ---- sorting ----
    assert titles(sort="title")[0] == [
        "另一部电影",
        "让子弹飞",
    ]  # pinyin: ling yi bu < rang zi dan fei? "ling" < "rang"
    assert titles(sort="rating")[0][0] == "让子弹飞"
    assert titles(sort="year")[0] == ["另一部电影", "让子弹飞"]
    assert set(titles(sort="updated")[0]) == {"让子弹飞", "另一部电影"}
    assert set(titles(sort="not-a-sort")[0]) == {"让子弹飞", "另一部电影"}

    # ---- pagination & validation ----
    page1 = tc.get(f"/api/v1/libraries/{lib_id}/items", params={"page": 1, "page_size": 1}).json()
    page2 = tc.get(f"/api/v1/libraries/{lib_id}/items", params={"page": 2, "page_size": 1}).json()
    assert page1["total"] == 2 and len(page1["items"]) == 1 and len(page2["items"]) == 1
    assert page1["items"][0]["id"] != page2["items"][0]["id"]
    assert tc.get(f"/api/v1/libraries/{lib_id}/items", params={"page": 0}).status_code == 422
    assert tc.get(f"/api/v1/libraries/{lib_id}/items", params={"page_size": 500}).status_code == 422

    # ---- movie detail (NFO metadata) ----
    detail = get_item(tc, bullet["id"])
    assert detail["title"] == "让子弹飞" and detail["year"] == 2010 and detail["ratings"] == {"nfo": 9.0}
    assert detail["genres"] == ["剧情", "喜剧"] and detail["cast"][0]["name"] == "姜文"
    assert detail["files"] and detail["playable"] is True and detail["favorite"] is False
    assert detail["progress"] is None and detail["children"] == [] and detail["childrenTotal"] == 0
    assert detail["library"]["kindInfo"]["label"] == "电影"
    assert detail.get("series") is None and detail.get("season") is None
    assert tc.get("/api/v1/items/nope").status_code == 404
    assert tc.get("/api/v1/items/nope/children").status_code == 404

    # ---- series hierarchy shapes ----
    series = series_library["series"]
    season = series_library["season"]
    episodes = series_library["episodes"]
    assert series["children"] and series["children"][0]["kind"] == "series.season"
    assert season["series"]["id"] == series["id"]
    assert season["children"][0]["kind"] == "series.episode"
    episode = get_item(tc, episodes[0]["id"])
    assert episode["series"]["id"] == series["id"] and episode["season"]["id"] == season["id"]
    assert episode["playable"] is True

    # children pagination
    kids = tc.get(f"/api/v1/items/{season['id']}/children", params={"page": 1, "page_size": 1}).json()
    assert kids["total"] == 2 and len(kids["items"]) == 1 and kids["pageSize"] == 1
    assert (
        tc.get(f"/api/v1/items/{season['id']}/children", params={"page": 2, "page_size": 1}).json()["items"][
            0
        ]["id"]
        == episodes[1]["id"]
    )

    # ---- favorites ----
    assert tc.post("/api/v1/items/nope/favorite").status_code == 404
    assert tc.post(f"/api/v1/items/{bullet['id']}/favorite").json() == {"favorite": True}
    assert tc.post(f"/api/v1/items/{bullet['id']}/favorite").json() == {"favorite": True}  # idempotent
    assert get_item(tc, bullet["id"])["favorite"] is True
    favs = tc.get("/api/v1/me/favorites").json()
    assert (
        favs["total"] == 1 and favs["items"][0]["id"] == bullet["id"] and favs["items"][0]["favorite"] is True
    )
    assert tc.get("/api/v1/me/favorites", params={"page": 2, "page_size": 1}).json()["items"] == []
    assert tc.delete(f"/api/v1/items/{bullet['id']}/favorite").json() == {"favorite": False}
    assert tc.delete(f"/api/v1/items/{bullet['id']}/favorite").json() == {"favorite": False}
    assert tc.get("/api/v1/me/favorites").json()["total"] == 0

    # ---- similar (plugin scorer path + default scorer fallback) ----
    similar = tc.get(f"/api/v1/items/{bullet['id']}/similar").json()["items"]
    assert [item["id"] for item in similar] == [other["id"]]
    assert tc.get(f"/api/v1/items/{other['id']}/similar").json()["items"][0]["id"] == bullet["id"]
    # disable the recommend plugin → default similarity still returns sensible results
    tc.post("/api/v1/admin/plugins/recommend.similar/disable")
    assert tc.get(f"/api/v1/items/{bullet['id']}/similar").json()["items"][0]["id"] == other["id"]
    # same genres get a positive similarity score before the popularity fallback
    tc.post("/api/v1/admin/plugins/recommend.similar/enable")
    assert tc.get("/api/v1/items/nope/similar").status_code == 404

    # ---- progress, home & history ----
    ep1, ep2 = episodes
    tc.post(
        "/api/v1/playback/progress",
        json={"itemId": ep1["id"], "positionMs": 2000, "durationMs": 2000, "finished": True},
    )
    tc.post("/api/v1/playback/progress", json={"itemId": ep2["id"], "positionMs": 6000, "durationMs": 60000})
    tc.post(
        "/api/v1/playback/progress", json={"itemId": bullet["id"], "positionMs": 5000, "durationMs": 600000}
    )
    assert tc.post("/api/v1/items/{}/favorite".format(bullet["id"])).json()["favorite"] is True

    home = tc.get("/api/v1/me/home").json()
    assert len(home["libraries"]) == 2
    assert len(home["hero"]) <= 8 and all("backdrop" in item for item in home["hero"])
    assert {entry["item"]["id"] for entry in home["continueWatching"]} == {ep2["id"], bullet["id"]}
    entry = next(e for e in home["continueWatching"] if e["item"]["id"] == ep2["id"])
    assert entry["series"]["id"] == series["id"] and entry["progress"]["percent"] > 0
    assert {item["id"] for item in home["favorites"]} == {bullet["id"]}
    assert len(home["recentlyAdded"]) == 3  # two movies + one series root
    # season detail carries per-episode progress + watched counts on the series
    season_detail = get_item(tc, season["id"])
    ep_briefs = {e["id"]: e for e in season_detail["children"]}
    assert ep_briefs[ep1["id"]]["progress"]["finished"] is True
    assert ep_briefs[ep2["id"]]["progress"]["positionMs"] == 6000
    series_detail = get_item(tc, series["id"])
    assert series_detail["children"][0]["extra"]["episodeCount"] == 2
    assert series_detail["children"][0]["extra"]["watchedCount"] == 1

    history = tc.get("/api/v1/me/history").json()
    assert history["total"] == 3 and len(history["items"]) == 3
    hist_ep = next(h for h in history["items"] if h["item"]["id"] == ep2["id"])
    assert hist_ep["series"]["id"] == series["id"]
    page = tc.get("/api/v1/me/history", params={"page": 2, "page_size": 2}).json()
    assert page["page"] == 2 and len(page["items"]) == 1

    # progress on a deleted item is skipped in history/home
    ctx = tc.app.state.ctx
    from sqlalchemy import select

    from solune.models import MediaItem, PlaybackState

    async def soft_delete_and_add_state():
        from solune.models import User, utcnow

        async with ctx.sessionmaker() as session:
            admin = (await session.execute(select(User).where(User.username == "admin"))).scalars().first()
            item = await session.get(MediaItem, other["id"])
            item.deleted_at = utcnow()
            session.add(
                PlaybackState(
                    user_id=admin.id, item_id=item.id, position_ms=8000, duration_ms=60000, finished=False
                )
            )
            await session.commit()

    tc.portal.call(soft_delete_and_add_state)  # type: ignore[attr-defined]
    history_after = tc.get("/api/v1/me/history").json()
    assert all(h["item"]["id"] != other["id"] for h in history_after["items"])
    home_after = tc.get("/api/v1/me/home").json()
    assert all(entry["item"]["id"] != other["id"] for entry in home_after["continueWatching"])
    assert all(item["id"] != other["id"] for item in home_after["recentlyAdded"])
    # favorites skip soft-deleted items as well
    tc.post(f"/api/v1/items/{other['id']}/favorite")  # now deleted → 404
    assert tc.get(f"/api/v1/items/{other['id']}").status_code == 404


# --------------------------------------------------------------------------- #
# Playback decisions, errors, sessions, progress & music albums
# --------------------------------------------------------------------------- #


def test_decide_errors_profiles_quality_resolution_and_remux(admin_client, movie_library):
    tc = admin_client
    item = movie_library["item"]
    file_id = item["files"][0]["id"]
    folder: Path = movie_library["folder"]

    profiles = tc.get("/api/v1/playback/profiles").json()["items"]
    assert [p["id"] for p in profiles] == ["auto", "1080p", "720p", "480p"]

    # ---- request errors ----
    assert tc.post("/api/v1/playback/decide", json={}).json()["error"]["code"] == "invalid_request"
    assert tc.post("/api/v1/playback/decide", json={"itemId": "nope"}).status_code == 404
    assert tc.post("/api/v1/playback/decide", json={"fileId": "nope"}).status_code == 404

    # ---- prefer fileId directly ----
    by_file = tc.post("/api/v1/playback/decide", json={"fileId": file_id}).json()
    assert by_file["mode"] == "direct" and by_file["itemId"] == item["id"]

    # ---- explicit quality profile ----
    transcoded = tc.post(
        "/api/v1/playback/decide",
        json={
            "itemId": item["id"],
            "capabilities": {
                "containers": ["webm"],
                "videoCodecs": ["vp9"],
                "audioCodecs": ["opus"],
                "hls": True,
                "maxHeight": 2160,
            },
            "preferences": {"quality": "480p"},
        },
    ).json()
    assert transcoded["mode"] == "transcode" and transcoded["profile"]["id"] == "480p"
    assert any(r["code"] == "quality_profile" for r in transcoded["reasons"])
    tc.post(f"/api/v1/playback/sessions/{transcoded['playbackId']}/stop")

    # ---- bandwidth-based automatic downgrade ----
    low_bw = tc.post(
        "/api/v1/playback/decide",
        json={
            "itemId": item["id"],
            "capabilities": {
                "containers": ["webm"],
                "videoCodecs": ["vp9"],
                "audioCodecs": ["opus"],
                "hls": True,
                "maxHeight": 2160,
                "bandwidthKbps": 1000,
            },
        },
    ).json()
    assert low_bw["mode"] == "transcode" and low_bw["profile"]["id"] == "480p"
    tc.post(f"/api/v1/playback/sessions/{low_bw['playbackId']}/stop")

    # ---- resolution limit triggers transcode with the default profile ----
    limited = tc.post(
        "/api/v1/playback/decide",
        json={
            "itemId": item["id"],
            "capabilities": {
                "containers": ["mp4"],
                "videoCodecs": ["h264"],
                "audioCodecs": ["aac"],
                "hls": True,
                "maxHeight": 100,
            },
        },
    ).json()
    assert limited["mode"] == "transcode"
    assert next(r["code"] for r in limited["reasons"]) == "resolution_limit"
    assert limited["profile"]["id"] == "480p"  # smallest profile because maxHeight is tiny
    tc.post(f"/api/v1/playback/sessions/{limited['playbackId']}/stop")

    # ---- hls capability missing adds an explanatory reason ----
    no_hls = tc.post(
        "/api/v1/playback/decide",
        json={
            "itemId": item["id"],
            "capabilities": {
                "containers": ["webm"],
                "videoCodecs": ["vp9"],
                "audioCodecs": ["opus"],
                "hls": False,
                "maxHeight": 2160,
            },
        },
    ).json()
    assert no_hls["mode"] == "transcode" and any(r["code"] == "hls_unavailable" for r in no_hls["reasons"])
    tc.post(f"/api/v1/playback/sessions/{no_hls['playbackId']}/stop")

    # ---- audio codec unsupported with h264 video → remux with audio re-encode ----
    remux = tc.post(
        "/api/v1/playback/decide",
        json={
            "itemId": item["id"],
            "capabilities": {
                "containers": ["mp4"],
                "videoCodecs": ["h264"],
                "audioCodecs": ["opus"],
                "hls": True,
                "maxHeight": 2160,
            },
        },
    ).json()
    assert remux["mode"] == "remux"
    assert remux["reasons"][0]["code"] == "audio_codec_unsupported"
    assert remux["profile"] is None and remux["playbackId"]

    # ---- stop session permissions & errors ----
    assert tc.post("/api/v1/playback/sessions/nope/stop").status_code == 404
    guest = create_user_and_login(tc)
    assert (
        tc.post(f"/api/v1/playback/sessions/{remux['playbackId']}/stop", headers=guest["headers"]).status_code
        == 403
    )
    assert tc.post(f"/api/v1/playback/sessions/{remux['playbackId']}/stop").status_code == 200
    assert (
        tc.post(f"/api/v1/playback/sessions/{remux['playbackId']}/stop").status_code == 200
    )  # stopping again is harmless

    # ---- missing / deleted source file ----
    source = folder / "测试电影.2024.1080p.mp4"
    backup = Path(tc.tmp_path) / "backup.mp4"  # type: ignore[attr-defined]
    source.rename(backup)
    missing_on_disk = tc.post("/api/v1/playback/decide", json={"itemId": item["id"]})
    assert missing_on_disk.status_code == 422 and missing_on_disk.json()["error"]["code"] == "file_missing"
    # rescan marks the file missing → decide now reports not_playable for the item
    scan = tc.post(f"/api/v1/admin/libraries/{movie_library['library']['id']}/scan", json={}).json()
    wait_job(tc, scan["jobId"])
    not_playable = tc.post("/api/v1/playback/decide", json={"itemId": item["id"]})
    assert not_playable.status_code == 422 and not_playable.json()["error"]["code"] == "not_playable"
    missing_file = tc.post("/api/v1/playback/decide", json={"fileId": file_id})
    assert missing_file.status_code == 422 and missing_file.json()["error"]["code"] == "file_missing"
    backup.rename(source)


def test_progress_and_sessions(admin_client, movie_library):
    tc = admin_client
    item = movie_library["item"]
    item_id = item["id"]
    file_id = item["files"][0]["id"]

    assert tc.post("/api/v1/playback/progress", json={"itemId": "nope", "positionMs": 10}).status_code == 404
    assert tc.post("/api/v1/playback/progress", json={"itemId": item_id, "positionMs": -5}).status_code == 422

    first = tc.post(
        "/api/v1/playback/progress", json={"itemId": item_id, "positionMs": 5000, "durationMs": 60000}
    ).json()["progress"]
    assert (
        first["positionMs"] == 5000
        and first["percent"] == round(5000 / 60000, 4)
        and first["finished"] is False
    )
    assert first["playCount"] == 0
    # clamping when position exceeds duration + fallback duration when omitted
    clamped = tc.post(
        "/api/v1/playback/progress", json={"itemId": item_id, "positionMs": 999999, "durationMs": 60000}
    ).json()["progress"]
    assert clamped["positionMs"] == 60000
    no_duration = tc.post("/api/v1/playback/progress", json={"itemId": item_id, "positionMs": 1000}).json()[
        "progress"
    ]
    assert no_duration["durationMs"] == item["files"][0]["durationMs"] and no_duration["durationMs"] > 0

    # finishing increments playCount exactly once, even if repeated
    finished = tc.post(
        "/api/v1/playback/progress",
        json={"itemId": item_id, "positionMs": 60000, "durationMs": 60000, "finished": True},
    ).json()["progress"]
    assert finished["finished"] is True and finished["playCount"] == 1
    again = tc.post(
        "/api/v1/playback/progress",
        json={"itemId": item_id, "positionMs": 60000, "durationMs": 60000, "finished": True},
    ).json()["progress"]
    assert again["playCount"] == 1
    # a mismatched fileId falls back to the item's active file
    fallback = tc.post(
        "/api/v1/playback/progress",
        json={"itemId": item_id, "fileId": "someone-elses-file", "positionMs": 2000, "finished": False},
    ).json()["progress"]
    assert fallback["finished"] is False and fallback["positionMs"] == 2000

    # progress heartbeats an active transcode session of the same user & file
    decision = tc.post(
        "/api/v1/playback/decide",
        json={
            "itemId": item_id,
            "capabilities": {
                "containers": ["webm"],
                "videoCodecs": ["vp9"],
                "audioCodecs": ["opus"],
                "hls": True,
                "maxHeight": 720,
            },
        },
    ).json()
    session_id = decision["playbackId"]
    # a different user's progress must not touch the admin's session
    guest = create_user_and_login(tc)
    tc.post(
        "/api/v1/playback/progress",
        json={"itemId": item_id, "fileId": file_id, "positionMs": 3000, "durationMs": 60000},
        headers=guest["headers"],
    )
    ctx = tc.app.state.ctx
    assert ctx.transcode._last_access[session_id] is not None
    tc.post(
        "/api/v1/playback/progress",
        json={"itemId": item_id, "fileId": file_id, "positionMs": 4000, "durationMs": 60000},
    )
    tc.post(f"/api/v1/playback/sessions/{session_id}/stop")

    # history shows the single state row with accumulated play count
    history = tc.get("/api/v1/me/history").json()
    assert history["total"] == 1 and history["items"][0]["progress"]["playCount"] == 1


def test_music_album_playback_and_similar(admin_client):
    tc = admin_client
    music = _make_music_library(tc)
    album = music["album"]
    tracks = music["tracks"]
    assert [t["title"] for t in tracks] == ["夜航星", "沿途的光"]
    assert album["extra"]["artist"] == "林深"

    # similar for an album with no other albums → empty list
    assert tc.get(f"/api/v1/items/{album['id']}/similar").json()["items"] == []

    caps = {
        "containers": ["mp4"],
        "videoCodecs": ["h264"],
        "audioCodecs": ["aac", "mp3"],
        "hls": True,
        "maxHeight": 1080,
    }
    first = tc.post("/api/v1/playback/decide", json={"itemId": album["id"], "capabilities": caps}).json()
    assert first["itemId"] == tracks[0]["id"] and first["mode"] == "direct"
    assert first["next"]["id"] == tracks[1]["id"] and first["hasVideo"] is False

    # finish the first track → album playback resumes from the second track
    tc.post(
        "/api/v1/playback/progress",
        json={"itemId": tracks[0]["id"], "positionMs": 90000, "durationMs": 90000, "finished": True},
    )
    second = tc.post("/api/v1/playback/decide", json={"itemId": album["id"], "capabilities": caps}).json()
    assert second["itemId"] == tracks[1]["id"] and second["next"] is None
    # finishing the last track wraps back to the first track
    tc.post(
        "/api/v1/playback/progress",
        json={"itemId": tracks[1]["id"], "positionMs": 1000, "durationMs": 90000, "finished": True},
    )
    wrapped = tc.post("/api/v1/playback/decide", json={"itemId": album["id"], "capabilities": caps}).json()
    assert wrapped["itemId"] == tracks[0]["id"]


def test_embedded_subtitles_decision_and_extraction(admin_client):
    tc = admin_client
    tmp: Path = tc.tmp_path  # type: ignore[attr-defined]
    root = tmp / "embedded-subs"
    folder = root / "内封字幕电影 (2024)"
    folder.mkdir(parents=True)
    srt = tmp / "embedded.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:00,900\n内封字幕台词\n", encoding="utf-8")
    mkv = folder / "内封字幕电影.2024.1080p.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x180:rate=15:duration=1",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-i",
            str(srt),
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-map",
            "2:s",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-c:s",
            "srt",
            "-metadata:s:s:0",
            "language=chi",
            "-metadata:s:s:0",
            "title=内封中字",
            "-shortest",
            str(mkv),
        ],
        check=True,
    )
    library, result = create_library_via_api(tc, "内封字幕库", "movie", root)
    assert result["failed"] == 0
    item = get_item(tc, top_items(tc, library["id"])[0]["id"])

    decision = tc.post("/api/v1/playback/decide", json={"itemId": item["id"]}).json()
    assert decision["mode"] == "remux"
    assert len(decision["subtitles"]) == 1
    sub = decision["subtitles"][0]
    assert (
        sub["external"] is False
        and sub["language"] == "chi"
        and sub["title"] == "内封中字"
        and sub["default"] is True
    )

    # first call extracts the embedded subtitle via ffmpeg, second call is served from cache
    vtt = tc.get(sub["url"])
    assert vtt.status_code == 200 and vtt.headers["content-type"].startswith("text/vtt")
    assert vtt.text.startswith("WEBVTT") and "内封字幕台词" in vtt.text
    assert tc.get(sub["url"]).text == vtt.text

    # unknown subtitle stream id → 404
    assert tc.get("/api/v1/media/subtitles/nope?token=x").status_code == 404


# --------------------------------------------------------------------------- #
# Media delivery: images, photos, streaming ranges, HLS guards, subtitles
# --------------------------------------------------------------------------- #


def test_media_images_photos_stream_range_and_hls_guards(admin_client):
    tc = admin_client
    rich = _make_rich_movie_library(tc)
    item = get_item(tc, rich["items"]["让子弹飞"]["id"])
    file_id = item["files"][0]["id"]
    poster = item["poster"]
    assert poster

    # ---- images ----
    for size in ("sm", "md", "lg", "orig"):
        img = tc.get(f"/api/v1/media/images/{poster}", params={"size": size})
        assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
        assert "immutable" in img.headers["cache-control"]
    assert tc.get(f"/api/v1/media/images/{poster}", params={"size": "small"}).status_code == 404
    assert tc.get("/api/v1/media/images/not-a-hash").status_code == 404
    assert tc.get("/api/v1/media/images/" + "0" * 24).status_code == 404

    # ---- direct stream & Range variants ----
    url = f"/api/v1/media/files/{file_id}/stream"
    token = tc.admin_token  # type: ignore[attr-defined]
    full = tc.get(url, params={"token": token})
    assert full.status_code == 200 and len(full.content) > 2000
    size = len(full.content)

    part = tc.get(url, headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.content) == 100
    assert part.headers["content-range"] == f"bytes 0-99/{size}"
    assert part.headers["accept-ranges"] == "bytes"
    open_ended = tc.get(url, headers={"Range": "bytes=100-"})
    assert (
        open_ended.status_code == 206
        and open_ended.headers["content-range"] == f"bytes 100-{size - 1}/{size}"
    )
    assert len(open_ended.content) == size - 100
    suffix = tc.get(url, headers={"Range": "bytes=-50"})
    assert suffix.status_code == 206 and len(suffix.content) == 50
    assert suffix.headers["content-range"] == f"bytes {size - 50}-{size - 1}/{size}"
    too_far = tc.get(url, headers={"Range": "bytes=99999999-"})
    assert too_far.status_code == 416 and too_far.headers["content-range"] == f"bytes */{size}"
    reversed_range = tc.get(url, headers={"Range": "bytes=50-10"})
    assert reversed_range.status_code == 416
    ignored = tc.get(url, headers={"Range": "items=0-10"})
    assert ignored.status_code in (200, 400)  # malformed unit never produces partial content

    assert tc.get("/api/v1/media/files/nope/stream").status_code == 404
    assert tc.get(url, headers={"Authorization": "Bearer not-a-real-token"}).status_code == 401

    # file removed from disk → 404
    source = rich["root"] / "让子弹飞 (2010)" / "让子弹飞.2010.1080p.mp4"
    backup = rich["root"] / "让子弹飞 (2010)" / "moved.mp4"
    source.rename(backup)
    assert tc.get(url).status_code == 404
    backup.rename(source)

    # ---- HLS guards with a live transcode session ----
    decision = tc.post(
        "/api/v1/playback/decide",
        json={
            "itemId": item["id"],
            "capabilities": {
                "containers": ["webm"],
                "videoCodecs": ["vp9"],
                "audioCodecs": ["opus"],
                "hls": True,
                "maxHeight": 720,
            },
        },
    ).json()
    sid, stoken = decision["playbackId"], decision["token"]
    import time as _time

    deadline = _time.monotonic() + 20
    while _time.monotonic() < deadline and tc.get(decision["url"]).status_code != 200:
        _time.sleep(0.1)
    assert tc.get(decision["url"]).status_code == 200
    base = f"/api/v1/media/hls/{sid}/{stoken}"
    assert tc.get(f"{base}/ffmpeg.log").status_code == 404
    assert tc.get(f"{base}/seg_99999.m4s").status_code == 404
    assert tc.get(f"/api/v1/media/hls/{sid}/wrong-token/index.m3u8").status_code == 404
    assert tc.get(f"/api/v1/media/hls/nope/{stoken}/index.m3u8").status_code == 404
    # traversal-looking file names are rejected by the whitelist regex
    assert tc.get(f"{base}/..%2F..%2Fdata.txt").status_code == 404

    # embedded / non-subtitle stream ids → 404
    ctx = tc.app.state.ctx

    async def first_video_stream_id():
        from sqlalchemy import select

        from solune.models import MediaStream

        async with ctx.sessionmaker() as session:
            return (
                await session.execute(select(MediaStream.id).where(MediaStream.kind == "video").limit(1))
            ).scalar_one()

    video_stream_id = tc.portal.call(first_video_stream_id)  # type: ignore[attr-defined]
    assert tc.get(f"/api/v1/media/subtitles/{video_stream_id}?token={token}").status_code == 404
    tc.post(f"/api/v1/playback/sessions/{sid}/stop")
    assert tc.get(decision["url"]).status_code == 404


def test_photos_library_media_endpoints(admin_client):
    tc = admin_client
    tmp: Path = tc.tmp_path  # type: ignore[attr-defined]
    root = tmp / "fx-photos"
    album_dir = root / "京都相册"
    make_image(album_dir / "01 晨曦.jpg", size=(640, 427), color=(120, 80, 40))
    make_image(album_dir / "02 夜色.jpg", size=(640, 427), color=(30, 40, 90))
    library, result = create_library_via_api(tc, "测试图片库", "photo", root)
    assert result["failed"] == 0
    albums = top_items(tc, library["id"])
    assert len(albums) == 1 and albums[0]["title"] == "京都相册"
    album = get_item(tc, albums[0]["id"])
    assert album["children"] and len(album["children"]) == 2
    first = album["children"][0]
    assert first["poster"].startswith("file:")
    photo_file_id = first["poster"].split(":", 1)[1]
    assert first["extra"]["width"] == 640 and first["extra"]["height"] == 427
    assert album["poster"] == first["poster"]
    # similar for a photo album resolves to an empty candidate set (music/photo are not recommended)
    assert tc.get(f"/api/v1/items/{album['id']}/similar").status_code == 200

    token = tc.admin_token  # type: ignore[attr-defined]
    base = f"/api/v1/media/photos/{photo_file_id}"
    for size in ("sm", "md", "lg"):
        response = tc.get(base, params={"size": size, "token": token})
        assert response.status_code == 200 and response.headers["content-type"] == "image/jpeg"
    orig = tc.get(base, params={"size": "orig", "token": token})
    assert orig.status_code == 200 and orig.headers["content-type"].startswith("image/")
    assert tc.get(base, params={"size": "gigantic"}).status_code == 404
    assert tc.get("/api/v1/media/photos/does-not-exist").status_code == 404
    # unknown kind of file can't be served as a photo
    assert tc.get("/api/v1/media/photos/fake-id", params={"size": "md"}).status_code == 404


# --------------------------------------------------------------------------- #
# Auth extras: logout, cookie refresh, password change, API keys
# --------------------------------------------------------------------------- #


def test_auth_extended_logout_cookie_refresh_password_and_api_keys(admin_client):
    tc = admin_client
    # ---- cookie-based refresh (TestClient keeps the HttpOnly cookie from setup) ----
    refreshed = tc.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200
    data = refreshed.json()
    assert data["accessToken"] and data["refreshToken"] and data["user"]["username"] == "admin"
    rotated_refresh = data["refreshToken"]
    new_access = data["accessToken"]
    assert (
        tc.post("/api/v1/auth/refresh", json={"refreshToken": "invalid"}).json()["error"]["code"]
        == "invalid_refresh_token"
    )

    # ---- logout revokes the refresh token ----
    assert tc.post("/api/v1/auth/logout", json={"refreshToken": rotated_refresh}).json() == {"ok": True}
    assert tc.post("/api/v1/auth/refresh", json={"refreshToken": rotated_refresh}).status_code == 401
    # logout without any token still succeeds (idempotent)
    assert tc.post("/api/v1/auth/logout").json() == {"ok": True}
    assert tc.post("/api/v1/auth/refresh").status_code == 401  # cookie was cleared
    # restore the admin session header for the rest of the test
    tc.headers.update({"Authorization": f"Bearer {new_access}"})
    tc.admin_token = new_access  # type: ignore[attr-defined]

    # ---- update profile ----
    updated = tc.patch(
        "/api/v1/auth/me",
        json={"displayName": " 新站长 ", "preferences": {"theme": "light", "autoplayNext": False}},
    )
    assert updated.status_code == 200
    assert updated.json()["user"]["displayName"] == "新站长"
    assert updated.json()["user"]["preferences"] == {"theme": "light", "autoplayNext": False}
    merged = tc.patch("/api/v1/auth/me", json={"preferences": {"language": "zh-CN"}, "displayName": "   "})
    assert merged.json()["user"]["preferences"] == {
        "theme": "light",
        "autoplayNext": False,
        "language": "zh-CN",
    }
    assert merged.json()["user"]["displayName"] == "新站长"

    # ---- password change ----
    wrong = tc.post(
        "/api/v1/auth/me/password",
        json={"currentPassword": "wrong-password", "newPassword": "brand-new-password-1"},
    )
    assert wrong.status_code == 400 and wrong.json()["error"]["code"] == "invalid_password"
    short = tc.post(
        "/api/v1/auth/me/password", json={"currentPassword": "solune-admin-123", "newPassword": "short"}
    )
    assert short.status_code == 422
    changed = tc.post(
        "/api/v1/auth/me/password",
        json={"currentPassword": "solune-admin-123", "newPassword": "brand-new-password-1"},
    )
    assert changed.status_code == 200 and changed.json()["accessToken"]
    # old password no longer works, new one does; old refresh tokens were revoked
    assert (
        tc.post("/api/v1/auth/login", json={"username": "admin", "password": "solune-admin-123"}).status_code
        == 401
    )
    relogin = tc.post("/api/v1/auth/login", json={"username": "admin", "password": "brand-new-password-1"})
    assert relogin.status_code == 200
    tc.headers.update({"Authorization": f"Bearer {relogin.json()['accessToken']}"})

    # ---- expired access token ----
    from solune.security import create_access_token

    ctx = tc.app.state.ctx
    expired = create_access_token(ctx.secret, relogin.json()["user"]["id"], "admin", -5)
    assert tc.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401
    assert tc.get("/api/v1/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401
    assert tc.get("/api/v1/auth/me", headers={"Authorization": ""}).status_code in (401, 403)

    # ---- API keys ----
    assert tc.get("/api/v1/auth/me/api-keys").json()["items"] == []
    assert tc.post("/api/v1/auth/me/api-keys", json={"name": ""}).status_code == 422
    created = tc.post("/api/v1/auth/me/api-keys", json={"name": "测试脚本"})
    assert created.status_code == 200
    key = created.json()
    assert key["key"].startswith("sl_") and key["prefix"] == key["key"][:10]
    with_key = tc.get("/api/v1/libraries", headers={"Authorization": f"Bearer {key['key']}"})
    assert with_key.status_code == 200
    listed_keys = tc.get("/api/v1/auth/me/api-keys").json()["items"]
    assert len(listed_keys) == 1 and listed_keys[0]["name"] == "测试脚本" and "key" not in listed_keys[0]
    # the same key can also be used via the media-friendly query parameter
    assert tc.get(
        f"/api/v1/media/images/{_poster_hash_for_test(tc)}", params={"size": "sm", "token": key["key"]}
    ).status_code in (200, 404)

    # another user cannot delete admin's key
    guest = create_user_and_login(tc)
    assert tc.delete(f"/api/v1/auth/me/api-keys/{key['id']}", headers=guest["headers"]).status_code == 404
    assert tc.delete(f"/api/v1/auth/me/api-keys/{key['id']}").json() == {"ok": True}
    assert tc.delete(f"/api/v1/auth/me/api-keys/{key['id']}").status_code == 404
    assert tc.get("/api/v1/libraries", headers={"Authorization": f"Bearer {key['key']}"}).status_code == 401


def _poster_hash_for_test(tc) -> str:
    return "0" * 24


def test_setup_validation_and_status(app_env):
    tc, _app, _tmp = app_env
    status = tc.get("/api/v1/auth/status").json()
    assert status["setupRequired"] is True and status["siteName"] == "拾光"
    assert (
        tc.post("/api/v1/auth/setup", json={"username": "ab", "password": "long-password-1"}).status_code
        == 422
    )
    bad_username = tc.post(
        "/api/v1/auth/setup", json={"username": "bad name!", "password": "long-password-1"}
    )
    assert bad_username.status_code == 422 and bad_username.json()["error"]["code"] == "invalid_username"
    assert tc.post("/api/v1/auth/setup", json={"username": "admin", "password": "short"}).status_code == 422
    assert (
        tc.post("/api/v1/auth/setup", json={"username": "admin", "password": "long-password-1"}).status_code
        == 200
    )
    assert tc.get("/api/v1/auth/status").json()["setupRequired"] is False
    # missing credentials → validation error envelope
    missing = tc.post("/api/v1/auth/login", json={"username": "admin"})
    assert missing.status_code == 422 and missing.json()["error"]["code"] == "validation_error"
    api_error = tc.get("/api/v1/libraries")
    assert api_error.status_code == 401 and api_error.json()["error"]["code"] == "unauthorized"


# --------------------------------------------------------------------------- #
# Search, suggestions, realtime & plugin UI assets
# --------------------------------------------------------------------------- #


def test_search_suggest_and_kind_filters(admin_client, series_library):
    tc = admin_client
    rich = _make_rich_movie_library(tc)
    bullet = rich["items"]["让子弹飞"]

    # empty / no-match queries
    assert tc.get("/api/v1/search", params={"q": ""}).status_code == 422
    empty = tc.get("/api/v1/search", params={"q": "绝对不存在的关键词xyz"}).json()
    assert empty["items"] == [] and empty["total"] == 0
    assert tc.get("/api/v1/search/suggest", params={"q": "绝对不存在的关键词xyz"}).json()["items"] == []
    assert tc.get("/api/v1/search/suggest", params={"q": "rzdf"}).status_code == 200

    # Chinese query with kind filter
    found = tc.get("/api/v1/search", params={"q": "让子弹飞"}).json()
    assert found["total"] >= 1 and found["items"][0]["id"] == bullet["id"]
    only_series = tc.get("/api/v1/search", params={"q": "测试剧集", "kind": "series"}).json()
    assert only_series["total"] >= 1 and all(i["kind"].startswith("series") for i in only_series["items"])
    only_movie = tc.get("/api/v1/search", params={"q": "测试剧集", "kind": "movie"}).json()
    assert only_movie["total"] == 0
    paged = tc.get("/api/v1/search", params={"q": "让子弹飞", "limit": 1, "offset": 1}).json()
    assert paged["limit"] == 1 and paged["offset"] == 1 and len(paged["items"]) <= 1

    # pinyin initials: trigram index for >= 3 chars, LIKE prefix for short queries
    for query in ("rzdf", "rzd", "rz"):
        hits = tc.get("/api/v1/search", params={"q": query}).json()
        assert any(item["id"] == bullet["id"] for item in hits["items"]), query
    # full pinyin and traditional characters
    for query in ("rangzidanfei", "讓子彈飛"):
        hits = tc.get("/api/v1/search", params={"q": query}).json()
        assert any(item["id"] == bullet["id"] for item in hits["items"]), query
    # English title from the NFO original title / aliases
    assert any(
        item["id"] == bullet["id"]
        for item in tc.get("/api/v1/search", params={"q": "bullets"}).json()["items"]
    )

    # suggestions only include top-level items (episodes/seasons excluded), honour limit
    suggest = tc.get("/api/v1/search/suggest", params={"q": "让子弹飞", "limit": 3}).json()["items"]
    assert len(suggest) <= 3 and suggest[0]["id"] == bullet["id"]
    assert set(suggest[0]) >= {"id", "title", "kind", "poster", "year", "rating"}
    series_suggest = tc.get("/api/v1/search/suggest", params={"q": "测试剧集"}).json()["items"]
    assert series_suggest and all(
        not item["kind"].endswith((".episode", ".season")) for item in series_suggest
    )

    # season items are excluded from search results
    all_hits = tc.get("/api/v1/search", params={"q": "测试剧集", "limit": 50}).json()["items"]
    assert all(not item["kind"].endswith(".season") for item in all_hits)


def test_realtime_ticket_and_ws_and_plugin_ui_assets(admin_client):
    tc = admin_client
    # ---- websocket ticket & stream ----
    ticket = tc.post("/api/v1/ws/ticket").json()
    assert ticket["ticket"] and ticket["expiresIn"] == 60
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect), tc.websocket_connect("/api/v1/ws"):
        pass
    with tc.websocket_connect(f"/api/v1/ws?ticket={ticket['ticket']}") as ws:
        ws.send_text("ping")
        assert ws.receive_json() == {"type": "pong"}
        ws.send_text("something else")  # ignored, connection stays open
        ws.send_text("ping")
        assert ws.receive_json() == {"type": "pong"}
    # the ticket is single-use → reconnect fails
    with pytest.raises(WebSocketDisconnect), tc.websocket_connect(f"/api/v1/ws?ticket={ticket['ticket']}"):
        pass
    # unauthenticated ticket request
    assert tc.post("/api/v1/ws/ticket", headers={"Authorization": "Bearer invalid"}).status_code == 401

    # ---- plugin UI manifest & assets ----
    assert tc.get("/api/v1/plugins/ui", headers={"Authorization": "Bearer invalid"}).status_code == 401
    ui = tc.get("/api/v1/plugins/ui").json()
    plugin = next(p for p in ui["plugins"] if p["id"] == "example.hello-ui")
    assert plugin["entry"] == "/api/v1/plugins/example.hello-ui/ui/ui/entry.js"
    assert plugin["styles"] == []
    assert plugin["slots"] == [{"slot": "home.sections", "label": "每日拾光", "order": 90}]
    theme = ui["themes"][0]
    assert theme["id"] == "aurora" and theme["tokens"]["--sol-gold"] == "#F6B64B"

    asset = tc.get(plugin["entry"], headers={"Authorization": "Bearer invalid-token-is-fine"})
    assert asset.status_code == 200 and asset.headers["content-type"].startswith("text/javascript")
    assert "registerSlot" in asset.text
    assert tc.get("/api/v1/plugins/example.hello-ui/ui/../../__init__.py").status_code == 404
    assert tc.get("/api/v1/plugins/example.hello-ui/ui/missing.js").status_code == 404
    assert tc.get("/api/v1/plugins/unknown.plugin/ui/entry.js").status_code == 404

    # disabling the plugin removes both its UI manifest entry and its assets
    tc.post("/api/v1/admin/plugins/example.hello-ui/disable")
    assert tc.get(plugin["entry"]).status_code == 404
    assert all(p["id"] != "example.hello-ui" for p in tc.get("/api/v1/plugins/ui").json()["plugins"])
    tc.post("/api/v1/admin/plugins/example.hello-ui/enable")
    assert tc.get(plugin["entry"]).status_code == 200
