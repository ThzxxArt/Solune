"""Naming helpers, filename rule packs and metadata parsers."""

from __future__ import annotations

from helpers import make_registry

from solune.naming import (
    NameParser,
    chinese_to_int,
    fallback_title,
    normalize_date,
    parse_season_dir,
    pinyin_index,
    to_sort_title,
)
from solune_plugin_sdk import load_manifest


def test_chinese_numerals():
    assert chinese_to_int("一") == 1
    assert chinese_to_int("十") == 10
    assert chinese_to_int("十二") == 12
    assert chinese_to_int("二十三") == 23
    assert chinese_to_int("一百零五") == 105
    assert chinese_to_int("两千零二十四") == 2024
    assert chinese_to_int("abc") is None
    assert chinese_to_int("第7集") is None
    assert chinese_to_int("07") == 7


def test_pinyin_and_sort_title():
    full, initials = pinyin_index("让子弹飞")
    assert full == "rangzidanfei"
    assert initials == "rzdf"
    assert pinyin_index("漫长的季节")[1] == "mcdjj"
    assert to_sort_title("让子弹飞") == "rang zi dan fei"
    assert to_sort_title("Let It Go") == "let it go"
    assert normalize_date("20240512") == "2024-05-12"
    assert normalize_date("2024-13-40") is None
    assert fallback_title("让子弹飞.2010.BluRay.1080p.x265.10bit") == "让子弹飞"


def test_season_dirs():
    assert parse_season_dir("Season 2") == 2
    assert parse_season_dir("S02") == 2
    assert parse_season_dir("第2季") == 2
    assert parse_season_dir("第二季") == 2
    assert parse_season_dir("花絮") is None


def _rule_parser(tmp_path=None):
    registry, _ctx = make_registry(["parser.zh"])
    return NameParser(registry)


def test_filename_rules_zh_release():
    parser = _rule_parser()
    parsed = parser.parse("[桜都字幕组][葬送的芙莉莲][01][1080p][简繁日内封]", "series")
    assert parsed.title == "葬送的芙莉莲"
    assert parsed.group == "桜都字幕组"
    assert parsed.episode == 1

    parsed = parser.parse("庆余年.S02E01.2160p.WEB-DL.H265", "series")
    assert (parsed.title, parsed.season, parsed.episode) == ("庆余年", 2, 1)

    parsed = parser.parse("庆余年 第12集", "series")
    assert (parsed.title, parsed.episode) == ("庆余年", 12)

    parsed = parser.parse("【幻月字幕组】葬送的芙莉莲 - 03 [1080P]", "series")
    assert (parsed.title, parsed.episode, parsed.group) == ("葬送的芙莉莲", 3, "幻月字幕组")

    parsed = parser.parse("[字幕组][葬送的芙莉莲] - 03 [1080P]", "series")
    assert (parsed.title, parsed.episode, parsed.group) == ("葬送的芙莉莲", 3, "字幕组")
    parsed = parser.parse("S02E07.mkv", "series")
    assert (parsed.season, parsed.episode) == (2, 7)
    parsed = parser.parse("07.mkv", "series")
    assert parsed.episode == 7
    parsed = parser.parse("奔跑吧 2024-05-12", "variety")
    assert (parsed.title, parsed.air_date, parsed.episode) == ("奔跑吧", "2024-05-12", None)


def test_filename_rules_variety_and_short_drama_and_movie():
    parser = _rule_parser()
    parsed = parser.parse("奔跑吧.20240512.1080p.HDTV", "variety")
    assert parsed.title == "奔跑吧"
    assert parsed.air_date == "2024-05-12"

    parsed = parser.parse("奔跑吧 第12期", "variety")
    assert (parsed.title, parsed.episode) == ("奔跑吧", 12)

    parsed = parser.parse("《总裁的替身新娘》1-80集全", "short_drama")
    assert parsed.title == "总裁的替身新娘"
    assert (parsed.range_start, parsed.range_end) == (1, 80)

    parsed = parser.parse("让子弹飞.2010.BluRay.1080p.x265.10bit", "movie")
    assert (parsed.title, parsed.year) == ("让子弹飞", 2010)


def test_nfo_parser():
    from solune_metadata_nfo import _nfo_candidates, parse_nfo

    from solune_plugin_sdk import MetadataQuery

    content = """<?xml version="1.0" encoding="UTF-8"?>
    <movie>
      <title>让子弹飞</title><originaltitle>Let the Bullets Fly</originaltitle>
      <year>2010</year><rating>9.0</rating><plot>民国年间，土匪头子张麻子……</plot>
      <runtime>132</runtime><genre>剧情</genre><genre>喜剧</genre>
      <country>中国大陆</country><premiered>2010-12-16</premiered>
      <director>姜文</director>
      <actor><name>姜文</name><role>张麻子</role></actor>
      <uniqueid type="tmdb">37451</uniqueid>
    </movie>"""
    parsed = parse_nfo(content)
    assert parsed["title"] == "让子弹飞"
    assert parsed["year"] == 2010
    assert parsed["rating"] == 9.0
    assert parsed["runtime_ms"] == 132 * 60_000
    assert parsed["genres"] == ["剧情", "喜剧"]
    assert parsed["cast"][0] == {"name": "姜文", "role": "actor", "character": "张麻子"}
    assert parsed["external_ids"] == {"tmdb": "37451"}
    assert parse_nfo("not xml") == {}

    query = MetadataQuery(title="x", kind="series", extra={"_dirs": ["/media/剧名/Season 1"], "_files": []})
    candidates = _nfo_candidates(query)
    assert candidates == []  # no files on disk
    _ = load_manifest


def test_douban_parser():
    from solune_metadata_douban import parse_subject_html

    html = """
    <html><head>
      <meta property="og:image" content="https://img1.doubanio.com/view/photo/s_ratio_poster/public/p2574553860.jpg" />
    </head><body>
      <span property="v:itemreviewed">让子弹飞</span>
      <span class="year">(2010)</span>
      <strong class="ll rating_num" property="v:average"> 9.0 </strong>
      <div class="related-info"><span property="v:summary">
        民国年间，土匪头子张麻子劫下赴任的马邦德，摇身一变冒充县长来到鹅城。
      </span></div>
      <span property="v:genre">剧情</span><span property="v:genre">喜剧</span>
      <span class="pl">制片国家/地区:</span> 中国大陆 / 中国香港<br/>
      <span property="v:initialReleaseDate" content="2010-12-16">2010-12-16(中国大陆)</span>
      <span property="v:runtime" content="132">132分钟</span>
      <span class="pl">又名:</span> 让子弹飞一会儿 / 火烧云<br/>
      <a rel="v:directedBy">姜文</a>
      <a rel="v:starring">姜文</a><a rel="v:starring">葛优</a>
    </body></html>
    """
    info = parse_subject_html(html)
    assert info["title"] == "让子弹飞"
    assert info["year"] == 2010
    assert info["rating"] == 9.0
    assert "土匪头子张麻子" in info["overview"]
    assert info["genres"] == ["剧情", "喜剧"]
    assert info["countries"] == ["中国大陆", "中国香港"]
    assert info["premiere_date"] == "2010-12-16"
    assert info["runtime_ms"] == 132 * 60_000
    assert info["aliases"] == ["让子弹飞一会儿", "火烧云"]
    assert info["poster"].endswith("l_ratio_poster/public/p2574553860.jpg")
    assert info["directors"] == ["姜文"]
    assert info["actors"] == ["姜文", "葛优"]
