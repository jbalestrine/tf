import json
import zipfile

import pytest

from core.roku_app import build_roku_project
from core.roku_studio import (
    latest_build_config,
    load_studio,
    normalize_studio,
    save_studio,
    search_library,
)


def _entry(title, group, url):
    return {"title": title, "url": url, "group": group, "category": "", "logo": "", "tvg_id": "",
            "duration": "-1", "metadata": {}, "stream_format": "hls"}


def test_studio_round_trip_normalizes_and_rejects_bad_input(tmp_path):
    path = tmp_path / "roku_studio.json"
    saved = save_studio(path, {
        "title": "  JB   Cinema ", "accent": "4fc3f7", "background": "plain",
        "categories": [{"name": "Marvel", "keywords": ["Marvel", "marvel", "Avengers"], "types": ["movies", "bogus"]}],
    })
    assert saved["title"] == "JB Cinema"
    assert saved["accent"] == "#4FC3F7"
    assert saved["categories"][0]["keywords"] == ["marvel", "avengers"]
    assert saved["categories"][0]["types"] == ["movies"]
    assert load_studio(path) == saved
    assert load_studio(tmp_path / "missing.json")["title"] == "MASTERCHIEF CINEMA"
    for background in ("aurora", "ocean", "sunset", "carbon", "curtain", "geometric"):
        assert normalize_studio({"background": background})["background"] == background

    for bad in (
        {"accent": "red"},
        {"background": "lava"},
        {"categories": [{"name": "Movies"}]},
        {"categories": [{"name": "A"}, {"name": "a"}]},
        {"categories": [{"name": ""}]},
    ):
        with pytest.raises(ValueError):
            normalize_studio(bad)


def test_build_tags_custom_categories_and_writes_device_config(tmp_path):
    entries = [
        _entry("Iron Man (2008)", "Movies | Action", "http://tv.example/movie/u/p/1.mp4"),
        _entry("CNN HD", "USA | News", "http://tv.example/live/u/p/2.m3u8"),
        _entry("Fox News", "USA | News", "http://tv.example/live/u/p/3.m3u8"),
        _entry("Cooking Show", "Food", "http://tv.example/live/u/p/4.m3u8"),
    ]
    studio = {
        "title": "JB Cinema", "tagline": "Home", "accent": "#FF0000", "background": "plain",
        "hidden_rows": ["Help"], "explore_rows": ["News Picks"],
        "categories": [
            # Rules combine with AND; a hand-picked URL always joins.
            {"name": "News Picks", "groups": ["USA | News"], "keywords": ["cnn"],
             "urls": ["http://tv.example/live/u/p/4.m3u8"]},
            {"name": "Empty", "groups": [], "keywords": [], "types": [], "urls": []},
        ],
    }
    project = tmp_path / "build"
    archive = build_roku_project(project, {
        "channel_name": "MasterChief TV", "bundle_id": "com.masterchief.tv", "studio": studio,
    }, entries)

    shard = json.loads((project / "data" / "channels_0000.json").read_text(encoding="utf-8"))
    tagged = {item["title"] for item in shard if "News Picks" in item["browse"]["collections"]}
    assert tagged == {"CNN HD", "Cooking Show"}
    assert not any("Empty" in item["browse"]["collections"] for item in shard)
    with zipfile.ZipFile(archive) as package:
        config = json.loads(package.read("data/app_config.json"))
    assert config["title"] == "JB Cinema"
    assert config["accent"] == "0xFF0000FF"
    assert config["background"] == "plain"
    assert config["custom_categories"] == ["News Picks", "Empty"]
    assert config["hidden_rows"] == ["Help"]
    assert config["explore_rows"] == ["News Picks"]

    previous, logo = latest_build_config(tmp_path)
    assert previous["bundle_id"] == "com.masterchief.tv"
    assert logo == b""


def test_search_library_filters_sorts_and_pages():
    items = [
        {"title": t, "group": g, "type": ty, "year": y, "rating": r, "url": t, "_search": t.lower(), "_entry": {}}
        for t, g, ty, y, r in [
            ("Alien", "Movies", "movies", "1979", 8.5),
            ("Aliens", "Movies", "movies", "1986", 8.4),
            ("Alien News", "News", "live", "", None),
            ("Batman", "Movies", "movies", "1989", 7.5),
        ]
    ]
    total, page = search_library(items, query="alien", content_type="movies", sort="rating", limit=1)
    assert total == 2
    assert [p["title"] for p in page] == ["Alien"]
    assert "_search" not in page[0]
    total, page = search_library(items, sort="rating", offset=3, limit=5)
    assert total == 4 and page[0]["title"] == "Alien News"
