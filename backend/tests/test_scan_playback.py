"""End-to-end backend flows: library creation → scan → enrich → search → playback."""

from __future__ import annotations

import time
from pathlib import Path
from urllib.parse import quote

import pytest
from conftest import make_image, make_mp3, make_video, wait_job

NFO_MOVIE = """<?xml version="1.0" encoding="UTF-8"?>
<movie>
  <title>让子弹飞</title><originaltitle>Let the Bullets Fly</originaltitle>
  <year>2010</year><rating>9.0</rating>
  <plot>民国年间，土匪头子张麻子劫下赴任的马邦德，摇身一变冒充县长来到鹅城，与恶霸黄四郎斗智斗勇。</plot>
  <runtime>132</runtime><genre>剧情</genre><genre>喜剧</genre><genre>动作</genre>
  <country>中国大陆</country><premiered>2010-12-16</premiered>
  <director>姜文</director>
  <actor><name>姜文</name><role>张麻子</role></actor>
  <actor><name>葛优</name><role>马邦德</role></actor>
</movie>
"""

NFO_TVSHOW = """<?xml version="1.0" encoding="UTF-8"?>
<tvshow>
  <title>庆余年</title><originaltitle>Joy of Life</originaltitle>
  <year>2019</year><rating>8.0</rating>
  <plot>身世神秘的少年范闲自澹州入京，一路披荆斩棘。</plot>
  <genre>古装</genre><genre>剧情</genre><country>中国大陆</country>
  <actor><name>张若昀</name><role>范闲</role></actor>
</tvshow>
"""


def create_library(tc, name: str, kind: str, root: Path) -> tuple[dict, dict]:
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


def test_invalid_library_path_is_rejected(admin_client):
    tc = admin_client
    response = tc.post(
        "/api/v1/admin/libraries",
        json={"name": "x", "kind": "movie", "paths": [{"rootPath": "/definitely/not/here"}]},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_path"
    unknown = tc.post(
        "/api/v1/admin/libraries",
        json={"name": "x", "kind": "nope", "paths": [{"rootPath": str(tc.tmp_path)}]},  # type: ignore[attr-defined]
    )
    assert unknown.status_code == 422
    assert unknown.json()["error"]["code"] == "unknown_kind"


def test_movie_scan_metadata_search_playback(admin_client, ffmpeg_available):
    tc = admin_client
    if not ffmpeg_available:
        pytest.skip("ffmpeg is required")
    tmp: Path = tc.tmp_path  # type: ignore[attr-defined]
    media = tmp / "movies-media"
    movie_dir = media / "让子弹飞 (2010)"
    movie_dir.mkdir(parents=True)
    make_video(movie_dir / "让子弹飞.2010.1080p.x264.mp4", duration=2.0)
    (movie_dir / "movie.nfo").write_text(NFO_MOVIE, encoding="utf-8")
    make_image(movie_dir / "poster.jpg", size=(400, 600))
    make_image(movie_dir / "fanart.jpg", size=(960, 540), color=(40, 60, 120))

    library, result = create_library(tc, "电影", "movie", media)
    assert result["found"] == 1
    assert result["new"] == 1
    assert result["failed"] == 0
    assert result["enriched"] == 1

    listing = tc.get(f"/api/v1/libraries/{library['id']}/items").json()
    assert listing["total"] == 1
    brief = listing["items"][0]
    assert brief["title"] == "让子弹飞"
    assert brief["year"] == 2010
    assert brief["rating"] == 9.0
    assert brief["poster"] and brief["backdrop"]
    assert brief["genres"] == ["剧情", "喜剧", "动作"]

    detail = tc.get(f"/api/v1/items/{brief['id']}").json()["item"]
    assert detail["playable"] is True
    assert len(detail["files"]) == 1
    assert detail["files"][0]["videoCodec"] == "h264"
    assert detail["files"][0]["audioCodec"] == "aac"
    assert "张麻子" in detail["overview"]
    assert any(c["name"] == "姜文" and c["role"] == "actor" for c in detail["cast"])
    assert any(c["name"] == "姜文" and c["role"] == "director" for c in detail["cast"])
    assert "nfo" in detail["externalIds"]

    # Poster is served from the content-addressed image cache.
    token = tc.admin_token  # type: ignore[attr-defined]
    image = tc.get(f"/api/v1/media/images/{brief['poster']}?size=sm&token={quote(token)}")
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/jpeg"
    assert len(image.content) > 500

    # Unified search: Chinese, pinyin initials, Traditional Chinese.
    for query in ("让子弹飞", "子弹", "rzdf", "rangzidanfei", "讓子彈飛"):
        found = tc.get("/api/v1/search", params={"q": query}).json()
        assert any(item["id"] == brief["id"] for item in found["items"]), query
    suggest = tc.get("/api/v1/search/suggest", params={"q": "rzdf"}).json()
    assert suggest["items"][0]["title"] == "让子弹飞"

    # Home before watching.
    home = tc.get("/api/v1/me/home").json()
    assert home["recentlyAdded"][0]["id"] == brief["id"]
    assert home["continueWatching"] == []

    # Direct-play decision with default web capabilities.
    decision = tc.post(
        "/api/v1/playback/decide",
        json={
            "itemId": brief["id"],
            "capabilities": {
                "containers": ["mp4", "webm"],
                "videoCodecs": ["h264"],
                "audioCodecs": ["aac"],
                "hls": True,
                "maxHeight": 1080,
            },
        },
    ).json()
    assert decision["mode"] == "direct"
    assert decision["reasons"][0]["code"] == "direct_play"
    assert decision["playbackId"] is None
    assert decision["fileId"] == detail["files"][0]["id"]
    assert decision["next"] is None

    # Full stream + Range request.
    stream = tc.get(decision["url"])
    assert stream.status_code == 200
    assert len(stream.content) > 1000
    ranged = tc.get(decision["url"], headers={"Range": "bytes=0-99"})
    assert ranged.status_code == 206
    assert ranged.headers["content-range"].startswith("bytes 0-99/")
    assert len(ranged.content) == 100

    # Progress → continue watching (with a long virtual duration).
    progressed = tc.post(
        "/api/v1/playback/progress",
        json={"itemId": brief["id"], "fileId": decision["fileId"], "positionMs": 5000, "durationMs": 600000},
    )
    assert progressed.status_code == 200
    assert abs(progressed.json()["progress"]["percent"] - 5000 / 600000) < 0.0002
    home = tc.get("/api/v1/me/home").json()
    assert len(home["continueWatching"]) == 1
    assert home["continueWatching"][0]["item"]["id"] == brief["id"]
    history = tc.get("/api/v1/me/history").json()
    assert history["total"] == 1

    # Favorite.
    assert tc.post(f"/api/v1/items/{brief['id']}/favorite").json()["favorite"] is True
    assert tc.get("/api/v1/me/favorites").json()["total"] == 1
    assert tc.delete(f"/api/v1/items/{brief['id']}/favorite").json()["favorite"] is False

    # Similar items endpoint works (empty library neighbours).
    assert tc.get(f"/api/v1/items/{brief['id']}/similar").json()["items"] == []


def test_transcode_remux_hls_session(admin_client, ffmpeg_available):
    tc = admin_client
    if not ffmpeg_available:
        pytest.skip("ffmpeg is required")
    tmp: Path = tc.tmp_path  # type: ignore[attr-defined]
    media = tmp / "hls-media"
    movie_dir = media / "盗梦空间 (2010)"
    movie_dir.mkdir(parents=True)
    make_video(movie_dir / "盗梦空间.2010.1080p.mp4", duration=6.0)
    (movie_dir / "movie.nfo").write_text(NFO_MOVIE.replace("让子弹飞", "盗梦空间"), encoding="utf-8")
    _library, result = create_library(tc, "电影HLS", "movie", media)
    assert result["failed"] == 0
    item = tc.get("/api/v1/libraries").json()["items"]
    lib_id = next(lib["id"] for lib in item if lib["name"] == "电影HLS")
    movie = tc.get(f"/api/v1/libraries/{lib_id}/items").json()["items"][0]

    # Client that cannot play h264 → transcode.
    decision = tc.post(
        "/api/v1/playback/decide",
        json={
            "itemId": movie["id"],
            "capabilities": {
                "containers": ["webm"],
                "videoCodecs": ["vp9"],
                "audioCodecs": ["opus"],
                "hls": True,
                "maxHeight": 720,
                "bandwidthKbps": 2500,
            },
            "preferences": {"quality": "auto"},
        },
    ).json()
    assert decision["mode"] == "transcode"
    assert decision["playbackId"] and decision["token"]
    assert decision["reasons"][0]["code"] == "video_codec_unsupported"
    assert decision["profile"]["id"] in {"480p", "720p"}
    assert decision["url"].endswith("/index.m3u8")

    playlist = None
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        playlist = tc.get(decision["url"])
        if playlist.status_code == 200:
            break
        time.sleep(0.2)
    assert playlist is not None and playlist.status_code == 200, getattr(playlist, "text", "")
    assert playlist.headers["content-type"].startswith("application/vnd.apple.mpegurl")
    body = playlist.text
    assert "#EXTM3U" in body and "init.mp4" in body and ".m4s" in body
    base = decision["url"].rsplit("/", 1)[0]
    init = tc.get(f"{base}/init.mp4")
    assert init.status_code == 200 and len(init.content) > 0
    segment_name = next(
        line.strip()
        for line in body.splitlines()
        if line.strip().endswith(".m4s") and not line.startswith("#")
    )
    segment = tc.get(f"{base}/{segment_name}")
    assert segment.status_code == 200 and len(segment.content) > 1000

    # Wrong token is rejected, session heartbeat & stop work.
    assert tc.get(f"/api/v1/media/hls/{decision['playbackId']}/badtoken/index.m3u8").status_code == 404
    stopped = tc.post(f"/api/v1/playback/sessions/{decision['playbackId']}/stop")
    assert stopped.status_code == 200
    assert tc.get(decision["url"]).status_code == 404

    # A client that only lacks the container → remux (video copy, audio copy).
    remux = tc.post(
        "/api/v1/playback/decide",
        json={
            "itemId": movie["id"],
            "capabilities": {
                "containers": ["webm"],
                "videoCodecs": ["h264"],
                "audioCodecs": ["aac"],
                "hls": True,
                "maxHeight": 1080,
            },
        },
    ).json()
    assert remux["mode"] == "remux"
    assert remux["reasons"][0]["code"] == "container_unsupported"
    tc.post(f"/api/v1/playback/sessions/{remux['playbackId']}/stop")


def test_series_scan_hierarchy_and_continue(admin_client, ffmpeg_available):
    tc = admin_client
    if not ffmpeg_available:
        pytest.skip("ffmpeg is required")
    tmp: Path = tc.tmp_path  # type: ignore[attr-defined]
    media = tmp / "series-media"
    show = media / "庆余年"
    season_dir = show / "Season 1"
    season_dir.mkdir(parents=True)
    (show / "tvshow.nfo").write_text(NFO_TVSHOW, encoding="utf-8")
    make_image(show / "poster.jpg", size=(400, 600))
    for ep in (1, 2):
        make_video(season_dir / f"庆余年.S01E0{ep}.1080p.mkv", duration=2.0)
        (season_dir / f"庆余年.S01E0{ep}.1080p.zh-Hans.srt").write_text(
            f"1\n00:00:00,000 --> 00:00:01,500\n第 {ep} 集台词\n", encoding="utf-8"
        )

    library, result = create_library(tc, "剧集", "series", media)
    assert result["new"] == 2 and result["failed"] == 0
    listing = tc.get(f"/api/v1/libraries/{library['id']}/items").json()
    assert listing["total"] == 1
    series_brief = listing["items"][0]
    assert (
        series_brief["title"] == "庆余年" and series_brief["year"] == 2019 and series_brief["rating"] == 8.0
    )

    series = tc.get(f"/api/v1/items/{series_brief['id']}").json()["item"]
    assert series["kind"] == "series"
    assert len(series["children"]) == 1
    season_brief = series["children"][0]
    assert season_brief["kind"] == "series.season"
    assert season_brief["extra"]["episodeCount"] == 2

    season = tc.get(f"/api/v1/items/{season_brief['id']}").json()["item"]
    episodes = season["children"]
    assert [e["kind"] for e in episodes] == ["series.episode", "series.episode"]
    assert [e["episodeNumber"] for e in episodes] == [1, 2]
    assert episodes[0]["title"] == "第 1 集"
    assert episodes[0]["backdrop"]  # extracted frame
    assert season["series"]["id"] == series_brief["id"]

    # Playing the series resolves to episode 1; next points to episode 2.
    caps = {
        "containers": ["mp4", "webm"],
        "videoCodecs": ["h264"],
        "audioCodecs": ["aac"],
        "hls": True,
        "maxHeight": 1080,
    }
    decision = tc.post(
        "/api/v1/playback/decide", json={"itemId": series_brief["id"], "capabilities": caps}
    ).json()
    assert decision["itemId"] == episodes[0]["id"]
    assert decision["next"]["id"] == episodes[1]["id"]
    # The episodes are MKV (H.264/AAC): browsers cannot play Matroska natively → zero-cost remux.
    assert decision["mode"] == "remux"
    assert decision["reasons"][0]["code"] == "container_unsupported"
    assert decision["container"] == "mkv"

    # External subtitle track is attached and converted to WebVTT.
    subtitles = decision["subtitles"]
    assert len(subtitles) == 1
    assert subtitles[0]["language"] == "zh-Hans" and subtitles[0]["default"] is True
    vtt = tc.get(subtitles[0]["url"])
    assert vtt.status_code == 200
    assert vtt.text.startswith("WEBVTT")
    assert "第 1 集台词" in vtt.text

    # Mark episode 1 finished → playing the series now resumes at episode 2.
    tc.post(
        "/api/v1/playback/progress",
        json={"itemId": episodes[0]["id"], "positionMs": 2000, "durationMs": 2000, "finished": True},
    )
    decision2 = tc.post(
        "/api/v1/playback/decide", json={"itemId": series_brief["id"], "capabilities": caps}
    ).json()
    assert decision2["itemId"] == episodes[1]["id"]
    assert decision2["next"] is None

    # Search finds the series and its episodes' show through pinyin initials.
    found = tc.get("/api/v1/search", params={"q": "qyn"}).json()
    assert any(item["id"] == series_brief["id"] for item in found["items"])


def test_music_and_photo_libraries(admin_client, ffmpeg_available):
    tc = admin_client
    if not ffmpeg_available:
        pytest.skip("ffmpeg is required")
    tmp: Path = tc.tmp_path  # type: ignore[attr-defined]

    music_root = tmp / "music-media"
    album_dir = music_root / "林深" / "夜航"
    make_mp3(album_dir / "01 夜航星.mp3", title="夜航星", artist="林深", album="夜航", track=1)
    make_mp3(album_dir / "02 沿途的光.mp3", title="沿途的光", artist="林深", album="夜航", track=2)

    music_lib, result = create_library(tc, "音乐", "music", music_root)
    assert result["failed"] == 0
    albums = tc.get(f"/api/v1/libraries/{music_lib['id']}/items").json()["items"]
    assert len(albums) == 1 and albums[0]["title"] == "夜航"
    assert albums[0]["extra"]["artist"] == "林深"
    album = tc.get(f"/api/v1/items/{albums[0]['id']}").json()["item"]
    assert [t["title"] for t in album["children"]] == ["夜航星", "沿途的光"]
    assert [t["episodeNumber"] for t in album["children"]] == [1, 2]

    caps = {
        "containers": ["mp4", "webm"],
        "videoCodecs": ["h264"],
        "audioCodecs": ["aac", "mp3"],
        "hls": True,
        "maxHeight": 1080,
    }
    decision = tc.post(
        "/api/v1/playback/decide", json={"itemId": albums[0]["id"], "capabilities": caps}
    ).json()
    assert decision["mode"] == "direct"
    assert decision["next"]["title"] == "沿途的光"
    stream = tc.get(decision["url"])
    assert stream.status_code == 200 and len(stream.content) > 500

    photo_root = tmp / "photo-media"
    make_image(photo_root / "2024 京都之行" / "01 哲学之道.jpg", size=(640, 427), color=(120, 80, 40))
    make_image(photo_root / "2024 京都之行" / "02 清水寺的黄昏.jpg", size=(640, 427), color=(40, 80, 160))
    photo_lib, result = create_library(tc, "图片", "photo", photo_root)
    assert result["failed"] == 0
    albums = tc.get(f"/api/v1/libraries/{photo_lib['id']}/items").json()["items"]
    assert len(albums) == 1 and albums[0]["title"] == "2024 京都之行"
    album = tc.get(f"/api/v1/items/{albums[0]['id']}").json()["item"]
    assert len(album["children"]) == 2
    first = album["children"][0]
    assert first["poster"].startswith("file:")
    file_id = first["poster"].split(":", 1)[1]
    token = tc.admin_token  # type: ignore[attr-defined]
    thumb = tc.get(f"/api/v1/media/photos/{file_id}?size=sm&token={quote(token)}")
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/jpeg"
    original = tc.get(f"/api/v1/media/photos/{file_id}?size=orig&token={quote(token)}")
    assert original.status_code == 200 and len(original.content) > 1000


def test_scan_is_incremental_and_tracks_moves(admin_client, ffmpeg_available):
    tc = admin_client
    if not ffmpeg_available:
        pytest.skip("ffmpeg is required")
    tmp: Path = tc.tmp_path  # type: ignore[attr-defined]
    media = tmp / "rescan-media"
    folder = media / "千与千寻 (2001)"
    folder.mkdir(parents=True)
    video = folder / "千与千寻.2001.1080p.mp4"
    make_video(video, duration=1.0)
    (folder / "movie.nfo").write_text(
        NFO_MOVIE.replace("让子弹飞", "千与千寻").replace("2010", "2001"), encoding="utf-8"
    )

    library, first = create_library(tc, "电影重扫", "movie", media)
    assert first["new"] == 1
    item_before = tc.get(f"/api/v1/libraries/{library['id']}/items").json()["items"][0]

    # Nothing changed → no new files, no metadata re-scrape.
    scan = tc.post(f"/api/v1/admin/libraries/{library['id']}/scan", json={}).json()
    second = wait_job(tc, scan["jobId"])
    assert second["status"] == "succeeded"
    assert (
        second["result"]["new"] == 0 and second["result"]["moved"] == 0 and second["result"]["missing"] == 0
    )

    # Rename/move the file → same item is kept (progress preserved).
    renamed = folder / "合集" / "千与千寻.2001.1080p.remux.mp4"
    renamed.parent.mkdir()
    video.rename(renamed)
    scan = tc.post(f"/api/v1/admin/libraries/{library['id']}/scan", json={}).json()
    third = wait_job(tc, scan["jobId"])
    assert third["result"]["moved"] == 1 and third["result"]["new"] == 0
    items_after = tc.get(f"/api/v1/libraries/{library['id']}/items").json()["items"]
    assert len(items_after) == 1 and items_after[0]["id"] == item_before["id"]

    # Removing the file marks it missing; the item stays but becomes unplayable.
    renamed.unlink()
    scan = tc.post(f"/api/v1/admin/libraries/{library['id']}/scan", json={}).json()
    fourth = wait_job(tc, scan["jobId"])
    assert fourth["result"]["missing"] == 1
    detail = tc.get(f"/api/v1/items/{item_before['id']}").json()["item"]
    assert detail["playable"] is False
    decide = tc.post("/api/v1/playback/decide", json={"itemId": item_before["id"]}).json()
    assert decide["error"]["code"] == "not_playable"
