import json
import zipfile

import pytest

from core.roku_app import build_roku_project
from core.roku_studio import (
    default_intro,
    latest_build_config,
    load_studio,
    normalize_studio,
    save_intro_video,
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
    tagged = {item["title"] for item in shard if "News Picks" in item["browse"].get("collections", [])}
    assert tagged == {"CNN HD", "Cooking Show"}
    assert not any("Empty" in item["browse"].get("collections", []) for item in shard)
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


MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32


def test_intro_settings_validate_and_default():
    assert normalize_studio({})["intro"] == default_intro()
    intro = normalize_studio({"intro": {"web_style": "Glitch", "web_targets": ["masterchief", "bogus", "roku_web"],
                                        "roku_video": "0123456789abcdef.mp4"}})["intro"]
    assert intro == {**default_intro(), "web_style": "cinema", "web_targets": ["roku_web", "masterchief"],
                     "roku_video": "0123456789abcdef.mp4"}
    for bad in ({"web_style": "explode"}, {"roku_video": "../secrets.json"}, {"web_targets": "roku_web"}):
        with pytest.raises(ValueError):
            normalize_studio({"intro": bad})


def test_intro_creator_options_normalize_and_reject_bad_values():
    intro = normalize_studio({"intro": {
        "web_style": "synthwave", "web_title": "  JB   Cinema ", "web_accent": "ff00aa", "web_background": "#010203",
        "web_speed": "1.5", "web_sound": False, "web_effects": ["grain", "bogus", "letterbox"], "web_frequency": "DAILY",
    }})["intro"]
    assert intro["web_title"] == "JB Cinema" and intro["web_accent"] == "#FF00AA" and intro["web_background"] == "#010203"
    assert intro["web_speed"] == 1.5 and intro["web_sound"] is False and intro["web_frequency"] == "daily"
    assert intro["web_effects"] == ["letterbox", "grain"]
    assert normalize_studio({"intro": {"web_style": "random"}})["intro"]["web_style"] == "random"
    for bad in ({"web_speed": 3}, {"web_speed": "fast"}, {"web_accent": "blue"}, {"web_effects": "grain"},
                {"web_frequency": "hourly"}, {"web_title": "x" * 41}):
        with pytest.raises(ValueError):
            normalize_studio({"intro": bad})


def test_intro_video_upload_checks_mp4_and_prunes_unsaved(tmp_path):
    with pytest.raises(ValueError):
        save_intro_video(b"<html>not a video</html>", tmp_path)
    kept = save_intro_video(MP4, tmp_path)
    replaced = save_intro_video(MP4, tmp_path, keep=kept)
    newest = save_intro_video(MP4, tmp_path, keep=kept)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([kept, newest])
    assert replaced not in {p.name for p in tmp_path.iterdir()}


@pytest.mark.parametrize("with_video", [True, False])
def test_build_packages_intro_video_inside_the_app(tmp_path, with_video):
    video_dir = tmp_path / "intro"
    name = save_intro_video(MP4, video_dir) if with_video else ""
    archive = build_roku_project(tmp_path / "build", {
        "channel_name": "MasterChief TV", "bundle_id": "com.masterchief.tv",
        "studio": {"intro": {"roku_video": name}}, "intro_video_dir": video_dir,
    }, [_entry("CNN", "News", "http://tv.example/live/u/p/1.m3u8")])
    with zipfile.ZipFile(archive) as package:
        config = json.loads(package.read("data/app_config.json"))
        names = set(package.namelist())
    if with_video:
        assert config["intro_video"] == "pkg:/intro/intro.mp4"
        with zipfile.ZipFile(archive) as package:
            assert package.read("intro/intro.mp4") == MP4
    else:
        assert config["intro_video"] == ""
        assert "intro/intro.mp4" not in names


def test_web_splash_endpoint_only_plays_on_selected_targets(tmp_path):
    import ast
    from pathlib import Path
    from types import SimpleNamespace

    from flask import Flask, jsonify, request

    source_path = Path(__file__).resolve().parents[1] / "main.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "api_splash_active")
    node.decorator_list = []
    studio_path = tmp_path / "roku_studio.json"
    save_studio(studio_path, {"title": "JB Cinema", "accent": "#FF0000",
                              "intro": {"web_style": "hyperspace", "web_targets": ["roku_web"],
                                        "web_tagline": "Splash only", "web_speed": 0.75, "web_effects": ["vignette"]}})
    user = SimpleNamespace(is_authenticated=True)
    namespace = {"jsonify": jsonify, "request": request, "current_user": user, "_ROKU_STUDIO_PATH": studio_path}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(source_path), "exec"), namespace)
    app = Flask(__name__)
    app.add_url_rule("/active", view_func=namespace["api_splash_active"])
    client = app.test_client()

    shown = client.get("/active?target=roku_web").get_json()
    assert shown["style"] == "hyperspace" and shown["title"] == "JB Cinema" and shown["accent"] == "#FF0000"
    assert shown["tagline"] == "Splash only" and shown["speed"] == 0.75 and shown["effects"] == ["vignette"]
    assert shown["frequency"] == "session" and shown["sound"] is True
    assert client.get("/active?target=masterchief").get_json()["style"] == "none"
    user.is_authenticated = False
    assert client.get("/active?target=roku_web").status_code == 401

def test_studio_logo_endpoint_serves_latest_custom_logo_or_default(tmp_path):
    import ast
    import json
    from pathlib import Path

    from flask import Flask

    repo = Path(__file__).resolve().parents[1]
    source_path = repo / "main.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "api_roku_studio_logo")
    node.decorator_list = []
    build_root = tmp_path / "builds"
    namespace = {"Path": Path, "_ROKU_BUILD_ROOT": build_root, "__file__": str(source_path)}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(source_path), "exec"), namespace)
    app = Flask(__name__)
    app.add_url_rule("/logo", view_func=namespace["api_roku_studio_logo"])
    client = app.test_client()

    default = client.get("/logo")
    assert default.status_code == 200 and default.mimetype == "image/png"
    assert default.data == (repo / "roku" / "images" / "cinema_logo.png").read_bytes()

    project = build_root / "jb-tv"
    (project / "data").mkdir(parents=True)
    (project / "images").mkdir()
    (project / "data" / "app_config.json").write_text(json.dumps({"bundle_id": "com.jb.tv", "custom_logo": True}), encoding="utf-8")
    (project / "images" / "custom_logo.png").write_bytes(b"custom-png")
    assert client.get("/logo").data == b"custom-png"