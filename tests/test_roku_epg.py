from datetime import datetime, timedelta, timezone
import gzip
from io import BytesIO

import pytest

from core.roku_epg import (
    apply_xmltv_listings,
    load_guide_cache,
    load_guide_config,
    parse_xmltv_listings,
    read_xmltv_guide,
    save_guide_cache,
    save_guide_source,
    scan_xmltv,
    schedule_in_window,
)


def test_parse_xmltv_preserves_programme_titles_and_matches_channel_ids():
    content = """<?xml version="1.0" encoding="UTF-8"?>
    <tv>
      <channel id="news.one"><display-name>Evening News</display-name></channel>
      <programme start="20260101120000 +0000" stop="20260101130000 +0000" channel="news.one">
        <title>Current <b>News</b></title><desc>Top stories today</desc>
      </programme>
      <programme start="20260101130000 +0000" stop="20260101140000 +0000" channel="news.one">
        <title>Weather</title>
      </programme>
    </tv>
    """

    guide = parse_xmltv_listings(
        content,
        now=datetime(2026, 1, 1, 12, 30, tzinfo=timezone.utc),
    )
    entries = [{"tvg_id": "news.one"}, {"tvg_id": "other"}]

    assert guide["news.one"]["now"]["title"] == "Current News"
    assert guide["news.one"]["now"]["description"] == "Top stories today"
    assert guide["news.one"]["next"]["title"] == "Weather"
    assert apply_xmltv_listings(entries, guide) == 1
    assert entries[0]["program_now"]["title"] == "Current News"
    assert "program_now" not in entries[1]


def test_schedule_window_reports_truncation_and_avoids_ambiguous_casefold_matches():
    programmes = {
        "News.us": [[100, 200, "First", ""], [200, 300, "Second", ""], [300, 400, "Third", ""]],
        "NEWS.us": [[100, 200, "Different", ""]],
    }

    result, truncated = schedule_in_window(programmes, ["News.us", "news.us"], 100, 400, limit=2)

    assert [item["title"] for item in result["News.us"]] == ["First", "Second"]
    assert result["news.us"] == []
    assert truncated == ["News.us"]


def test_parse_xmltv_rejects_entity_declarations():
    with pytest.raises(ValueError, match="entity declarations"):
        parse_xmltv_listings(
            '<!DOCTYPE tv [<!ENTITY x "unsafe">]><tv><programme>&x;</programme></tv>'
        )


def test_parse_xmltv_reports_invalid_xml():
    with pytest.raises(ValueError, match="not valid XML"):
        parse_xmltv_listings("<tv><programme></tv>")


def test_streaming_xmltv_supports_gzip_and_filters_to_selected_channels():
    now = datetime(2026, 1, 1, 12, 30, tzinfo=timezone.utc)
    xml = b"""<tv>
      <channel id="news.us"><display-name>News</display-name></channel>
      <channel id="sports.us"><display-name>Sports</display-name></channel>
      <programme start="20260101120000 +0000" stop="20260101130000 +0000" channel="news.us"><title>Current</title></programme>
      <programme start="20260101120000 +0000" stop="20260101130000 +0000" channel="sports.us"><title>Game</title></programme>
    </tv>"""

    scanned = scan_xmltv(
        BytesIO(gzip.compress(xml)),
        now=now,
        select=lambda channels: {"news.us"},
    )

    assert scanned["channels"]["news.us"] == ["News"]
    assert set(scanned["programmes"]) == {"news.us"}
    assert scanned["programmes"]["news.us"][0][2] == "Current"


def test_packaged_guide_lookahead_covers_three_days():
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    in_range = now + timedelta(hours=48)
    out_of_range = now + timedelta(hours=73)
    xml = (
        '<tv><channel id="news.us"><display-name>News</display-name></channel>'
        f'<programme channel="news.us" start="{in_range.strftime("%Y%m%d%H%M%S")} +0000" '
        f'stop="{(in_range + timedelta(hours=1)).strftime("%Y%m%d%H%M%S")} +0000"><title>Day 2</title></programme>'
        f'<programme channel="news.us" start="{out_of_range.strftime("%Y%m%d%H%M%S")} +0000" '
        f'stop="{(out_of_range + timedelta(hours=1)).strftime("%Y%m%d%H%M%S")} +0000"><title>Day 4</title></programme></tv>'
    )

    scanned = scan_xmltv(BytesIO(xml.encode()), now=now)

    assert [item[2] for item in scanned["programmes"]["news.us"]] == ["Day 2"]


def test_streaming_xmltv_matches_case_insensitive_ids_and_skips_radio_and_vod():
    now = datetime(2026, 1, 1, 12, 30, tzinfo=timezone.utc)
    xml = b"""<tv>
      <channel id="FOXWNYW.US"><display-name>US - FOX WNYW NYC NY</display-name></channel>
      <channel id="KPLZ.us"><display-name>US - KPLZ Seattle WA</display-name></channel>
      <programme start="20260101120000 +0000" stop="20260101130000 +0000" channel="FOXWNYW.US"><title>Local News</title></programme>
    </tv>"""
    entries = [
        {"title": "FOX 5", "url": "https://provider/live/user/pass/1", "tvg_id": "foxwnyw.us"},
        {"title": "KPLZ", "url": "https://provider/live/user/pass/2", "tvg_id": "kplz.us", "group": "Radio"},
        {"title": "FOX Movie", "url": "https://provider/movie/user/pass/3", "tvg_id": "foxwnyw.us"},
        {"title": "FOX Radio", "url": "https://provider/live/user/pass/4", "tvg_id": "foxwnyw.us", "category": "Radio"},
    ]

    result = read_xmltv_guide(BytesIO(xml), entries, now=now)

    assert result["matches"] == 1
    assert result["channel_ids"] == ["FOXWNYW.US"]
    assert entries[0]["epg_id"] == "FOXWNYW.US"
    assert entries[0]["program_now"]["title"] == "Local News"
    assert "epg_id" not in entries[1] and "epg_id" not in entries[2]
    assert "program_now" not in entries[2] and "program_now" not in entries[3]
    assert set(result["programmes"]) == {"FOXWNYW.US"}


def test_guide_matching_ignores_placeholder_event_ids_even_when_ids_are_exact():
    entries = [{
        "title": "Football",
        "url": "https://provider/live/user/pass/1",
        "tvg_id": "game.nfl",
        "group": "Sports",
    }]

    result = read_xmltv_guide(
        BytesIO(b'<tv><channel id="game.nfl"><display-name>Football</display-name></channel></tv>'),
        entries,
    )

    assert result["matches"] == 0
    assert "epg_id" not in entries[0]


def test_streaming_xmltv_enforces_expanded_processing_limit():
    with pytest.raises(ValueError, match="processing limit"):
        scan_xmltv(BytesIO(b"<tv><channel id='12345'/></tv>"), max_bytes=8)


def test_guide_source_and_filtered_cache_round_trip(tmp_path):
    token = "a" * 43
    programmes = {"news.us": [[1, 2, "News", "Description"]]}

    save_guide_source(tmp_path, token, "https://guide.example/guide.xml", ["news.us"])
    save_guide_cache(tmp_path, token, programmes, "2026-01-01T00:00:00Z")

    assert load_guide_config(tmp_path, token) == {
        "url": "https://guide.example/guide.xml",
        "channel_ids": ["news.us"],
    }
    cached = load_guide_cache(tmp_path, token)
    assert cached["programmes"] == programmes
    assert cached["updated_at"] == "2026-01-01T00:00:00Z"
    assert load_guide_config(tmp_path, "invalid") is None


def test_applying_empty_refresh_removes_stale_programmes():
    entries = [{"epg_id": "news.us", "program_now": {"title": "Old"}, "program_next": {"title": "Later"}}]

    assert apply_xmltv_listings(entries, {}) == 0
    assert "program_now" not in entries[0]
    assert "program_next" not in entries[0]
