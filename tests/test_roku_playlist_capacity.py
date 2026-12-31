import ast
import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
import requests
from flask import Flask, jsonify, request

from core.roku_playlist import group_entries, parse_json_playlist, parse_m3u_playlist


@pytest.mark.parametrize("playlist_format", ["m3u", "json"])
def test_playlist_parsers_keep_entries_above_previous_100k_cap(playlist_format):
    entry_count = 100_001
    if playlist_format == "m3u":
        source = "\n".join(
            f"#EXTINF:-1,Channel {index}\nhttps://streams.example/{index}.m3u8"
            for index in range(entry_count)
        )
        entries = parse_m3u_playlist(source)
    else:
        entries = parse_json_playlist([
            {"title": f"Channel {index}", "url": f"https://streams.example/{index}.m3u8"}
            for index in range(entry_count)
        ])
    assert len(entries) == entry_count
    assert "https://streams.example/100000.m3u8" in {entry["url"] for entry in entries}


def test_roku_validation_merges_playlists_up_to_200k_cap(monkeypatch):
    import core.roku_playlist as roku_playlist

    monkeypatch.setattr(roku_playlist, "MAX_PLAYLIST_ENTRIES", 100_000)
    source_path = Path(__file__).resolve().parents[1] / "main.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    nodes = [
        node for node in tree.body
        if (
            isinstance(node, ast.ImportFrom) and node.module == "core.roku_playlist"
        ) or (
            isinstance(node, ast.FunctionDef)
            and node.name in {"_parse_roku_playlist_sources", "api_roku_validate"}
        )
    ]
    for node in nodes:
        if isinstance(node, ast.FunctionDef):
            node.decorator_list = []
    app = Flask(__name__)
    app.config["TESTING"] = True
    namespace = {
        "app": app, "request": request, "jsonify": jsonify,
        "json": json, "requests": requests,
        "get_roku_settings": lambda: {"enabled": True},
        "_read_roku_xmltv": lambda payload, entries: ({"matches": 0, "guide_channels": 0}, ""),
        "_build_roku_preview": group_entries,
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source_path), "exec"), namespace)
    app.add_url_rule("/validate", view_func=namespace["api_roku_validate"], methods=["POST"])

    def playlist(start, stop):
        return json.dumps([
            {"title": f"Channel {index}", "url": f"https://streams.example/{index}.m3u8"}
            for index in range(start, stop)
        ])

    response = app.test_client().post("/validate", data={
        "file": [
            (BytesIO(playlist(0, 60_001).encode()), "first.json"),
            (BytesIO(playlist(60_000, 120_001).encode()), "additional.json"),
        ],
    })
    assert response.status_code == 200
    body = response.get_json()
    assert body["count"] == len(body["entries"]) == 100_000
    assert body["truncated"] is True
    assert body["max_entries"] == 100_000
    assert "grouped" not in body
    assert body["categories"]
    urls = [entry["url"] for entry in body["entries"]]
    assert len(set(urls)) == 100_000


def test_saved_playlist_rebuild_preserves_guide_only_for_same_web_app():
    source_path = Path(__file__).resolve().parents[1] / "main.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    helper = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_roku_saved_guide_api_url"
    )
    namespace = {}
    exec(compile(ast.Module(body=[helper], type_ignores=[]), str(source_path), "exec"), namespace)
    previous = {
        "web_app_url": "http://masterchief.local:8080/",
        "guide_api_url": "http://masterchief.local:8080/api/roku/guide/token",
    }

    assert namespace["_roku_saved_guide_api_url"](previous, "http://masterchief.local:8080") == previous["guide_api_url"]
    assert namespace["_roku_saved_guide_api_url"](previous, "https://masterchief.example") == ""
    assert namespace["_roku_saved_guide_api_url"](previous, "") == ""


def test_builder_distinguishes_reused_and_scanned_guides():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required to exercise the Builder's JavaScript.")
    source = (Path(__file__).resolve().parents[1] / "roku_builder.html").read_text(encoding="utf-8")
    start = source.index("let guideMessage = '';")
    end = source.index("notify(`Roku package ready", start)
    script = (
        "const format = new Function('body', process.argv[1] + '\\nreturn guideMessage;');"
        "console.log(JSON.stringify(JSON.parse(process.argv[2]).map(body => format(body))));"
    )
    cases = [
        {"live_guide": True, "epg_guide_channels": None, "epg_matches": 753},
        {"live_guide": True, "epg_guide_channels": 12, "epg_matches": 7},
        {"live_guide": True, "epg_guide_channels": 0, "epg_matches": 0},
        {"live_guide": False, "epg_guide_channels": 0, "epg_matches": 0},
    ]
    result = subprocess.run(
        [node, "-e", script, source[start:end], json.dumps(cases)],
        check=True, capture_output=True, text=True,
    )
    retained, scanned, empty, disabled = json.loads(result.stdout)
    assert "Existing EPG retained" in retained and "753" in retained and "0 channels" not in retained
    assert "12 channels" in scanned and "7 playlist entries" in scanned
    assert "0 channels" in empty
    assert disabled == ""


def test_guide_build_and_saved_playlist_rebuild_keep_the_live_guide(tmp_path, monkeypatch):
    import blueprints.roku_routes as roku_routes
    import core.roku_imdb as roku_imdb

    source_path = Path(__file__).resolve().parents[1] / "main.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    names = {
        "_parse_roku_playlist_sources", "_read_roku_xmltv", "_roku_guide_size_error",
        "_roku_saved_guide_api_url", "api_roku_build",
    }
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    for node in nodes:
        node.decorator_list = []
    app = Flask(__name__)
    app.config["TESTING"] = True
    app.root_path = str(tmp_path)
    app.register_blueprint(roku_routes.roku_bp)
    entries = [
        {
            "title": "News",
            "url": f"https://streams.example/live/{index}.m3u8",
            "group": "News",
            "tvg_id": "news.us",
            "stream_format": "hls",
        }
        for index in (1, 2)
    ]
    namespace = {
        "__file__": str(tmp_path / "main.py"),
        "app": app,
        "Path": Path,
        "request": request,
        "jsonify": jsonify,
        "json": json,
        "requests": requests,
        "get_roku_settings": lambda: {"enabled": True},
        "_parse_roku_json_playlist": parse_json_playlist,
        "_parse_m3u_playlist": parse_m3u_playlist,
        "_MAX_ROKU_PLAYLIST_ENTRIES": 200_000,
        "_build_roku_preview": group_entries,
        "_roku_link_base_url": lambda: "",
        "_roku_tmdb_build_config": lambda url: {},
        "_roku_account_build_config": lambda url: {},
        "_roku_record_build": lambda directory: None,
        "_roku_library_cache": None,
        "_ROKU_STUDIO_PATH": tmp_path / "studio.json",
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source_path), "exec"), namespace)
    app.add_url_rule("/build", view_func=namespace["api_roku_build"], methods=["POST"])
    monkeypatch.setattr(roku_imdb, "load_imdb_index", lambda: None)
    monkeypatch.setattr(roku_routes, "_GUIDE_CACHE", {})

    now = datetime.now(timezone.utc)
    start = (now - timedelta(minutes=30)).strftime("%Y%m%d%H%M%S +0000")
    stop = (now + timedelta(minutes=30)).strftime("%Y%m%d%H%M%S +0000")
    xml = (
        f'<tv><channel id="news.us"><display-name>News</display-name></channel>'
        f'<programme channel="news.us" start="{start}" stop="{stop}"><title>Current News</title></programme></tv>'
    ).encode()

    class GuideResponse:
        def __init__(self):
            self.url = "https://guide.example/guide.xml"
            self.headers = {}
            self.raw = BytesIO(xml)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def raise_for_status(self):
            return None

    downloads = []

    def download_guide(*args, **kwargs):
        downloads.append(args[0])
        return GuideResponse()

    monkeypatch.setattr(requests, "get", download_guide)
    client = app.test_client()
    web_app_url = "http://masterchief.local:8080"
    response = client.post("/build", data={
        "web_app_url": web_app_url,
        "epg_url": "https://guide.example/guide.xml",
        "playlist_json": json.dumps(entries),
    })
    assert response.status_code == 200
    result = response.get_json()
    assert result["playlist_count"] == 2
    assert result["epg_matches"] == 2
    assert result["epg_guide_channels"] == 1
    assert result["live_guide"] is True
    first_project = tmp_path / "data" / "roku_builds" / result["slug"]
    config = json.loads((first_project / "data" / "app_config.json").read_text(encoding="utf-8"))
    guide_url = config["guide_xmltv_url"]
    assert config["guide_api_url"] == ""
    packaged_guide = json.loads((first_project / "data" / "guide.json").read_text(encoding="utf-8"))
    assert packaged_guide["programmes"]["news.us"][0]["title"] == "Current News"
    with ZipFile(first_project / f'{result["slug"]}.zip') as package:
        shard = json.loads(package.read("data/channels_0000.json"))
        panel = package.read("components/IPTVPanel.xml").decode("utf-8")
        api_task = package.read("components/ApiTask.xml").decode("utf-8")
    assert "sub openGuideGrid()" in panel
    assert "guideXmltvUrl" in panel
    assert "timeout_ms" in api_task
    assert {item["url"] for item in shard} == {item["url"] for item in entries}
    assert all(item["title"] == "News" and item["epg_id"] == "news.us" for item in shard)
    assert all(item["program_now"]["title"] == "Current News" for item in shard)
    assert len(downloads) == 1

    rebuilt = client.post("/build", data={"use_saved_playlist": "true", "web_app_url": web_app_url})
    assert rebuilt.status_code == 200
    rebuild_result = rebuilt.get_json()
    assert rebuild_result["live_guide"] is True
    assert rebuild_result["playlist_count"] == 2
    assert rebuild_result["epg_matches"] == 2
    assert rebuild_result["epg_guide_channels"] == 1
    rebuilt_config = json.loads((
        tmp_path / "data" / "roku_builds" / rebuild_result["slug"] / "data" / "app_config.json"
    ).read_text(encoding="utf-8"))
    assert rebuilt_config["guide_api_url"] == ""
    assert rebuilt_config["guide_xmltv_url"] == guide_url
    rebuilt_project = tmp_path / "data" / "roku_builds" / rebuild_result["slug"]
    with ZipFile(rebuilt_project / f'{rebuild_result["slug"]}.zip') as package:
        rebuilt_shard = json.loads(package.read("data/channels_0000.json"))
        rebuilt_guide = json.loads(package.read("data/guide.json"))
    assert {item["url"] for item in rebuilt_shard} == {item["url"] for item in entries}
    assert rebuilt_guide["programmes"]["news.us"][0]["title"] == "Current News"
    assert len(downloads) == 1

    read_xmltv = namespace["_read_roku_xmltv"]
    namespace["_read_roku_xmltv"] = lambda payload, loaded: (_ for _ in ()).throw(
        ValueError("XMLTV guide exceeds the 1,536 MiB processing limit.")
    )
    oversized = client.post("/build", data={
        "web_app_url": web_app_url,
        "epg_url": "https://guide.example/guide.xml",
        "playlist_json": json.dumps(entries),
    })
    assert oversized.status_code == 200
    oversized_result = oversized.get_json()
    assert oversized_result["packaged_guide"] is True
    assert oversized_result["live_guide"] is True
    assert "retained the most recent packaged guide" in oversized_result["guide_warning"]
    oversized_project = tmp_path / "data" / "roku_builds" / oversized_result["slug"]
    with ZipFile(oversized_project / f'{oversized_result["slug"]}.zip') as package:
        fallback_guide = json.loads(package.read("data/guide.json"))
    assert fallback_guide["programmes"]["news.us"][0]["title"] == "Current News"
    assert len(downloads) == 1

    namespace["_read_roku_xmltv"] = read_xmltv
    empty_guide = client.post("/build", data={
        "use_saved_playlist": "true",
        "web_app_url": web_app_url,
        "epg_file": (BytesIO(b"<tv/>"), "empty.xml"),
    })
    assert empty_guide.status_code == 200
    assert empty_guide.get_json()["epg_guide_channels"] == 0
    assert empty_guide.get_json()["epg_matches"] == 0
