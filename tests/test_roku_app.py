from io import BytesIO
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import subprocess
import textwrap
import zipfile
from xml.etree import ElementTree

from PIL import Image
import pytest

from core.roku_app import (
    ROKU_APP_VERSION,
    ROKU_PLAYLIST_SHARD_SIZE,
    _budget_guide_programmes,
    build_roku_project,
    load_latest_build_guide,
    load_latest_saved_playlist,
)


def test_build_roku_project_packages_all_playlist_entries(tmp_path):
    entries = [
        {
            "title": f"Channel {index}",
            "url": f"https://streams.example/{index}.m3u8",
            "group": "News",
            "category": "live",
            "logo": "",
            "tvg_id": f"channel.{index}",
            "epg_id": f"guide.channel.{index}",
            "program_now": {"title": "Current programme"},
            "duration": "-1",
            "metadata": {"tvg_id": f"channel.{index}", "group_title": "News"},
            "stream_format": "hls",
        }
        for index in range(1, 4)
    ]
    project = tmp_path / "masterchief-tv-build"

    archive = build_roku_project(
        project,
        {
            "channel_name": "MasterChief TV",
            "bundle_id": "com.masterchief.tv",
            "theme": "dark",
            "render_url": "https://masterchief.example",
            "logo_text": "JBTV",
            "logo_color": "blue",
            "collection_order": ["Transporter", "XXX"],
            "web_app_url": "http://192.168.1.20:8080",
        },
        entries,
    )

    playlist_index = json.loads((project / "data" / "channels_index.json").read_text(encoding="utf-8"))
    packaged = []
    for shard_name in playlist_index["shards"]:
        packaged.extend(json.loads((project / "data" / shard_name).read_text(encoding="utf-8")))
    assert playlist_index["count"] == len(entries)
    # Shards drop empty defaults and duplicated metadata; Rebuild still reads back the same entries.
    assert all("duration" not in item and "logo" not in item and "metadata" not in item for item in packaged)
    assert all("search_text" not in item["browse"] for item in packaged)
    assert load_latest_saved_playlist(tmp_path) == [{**entry, "metadata": {}, "http_headers": {}} for entry in entries]
    with zipfile.ZipFile(archive) as package:
        zip_index = json.loads(package.read("data/channels_index.json"))
        packaged_entries = []
        for shard_name in zip_index["shards"]:
            packaged_entries.extend(json.loads(package.read(f"data/{shard_name}")))
        config = json.loads(package.read("data/app_config.json"))
        assert packaged_entries == packaged
        assert "data/channels.json" not in package.namelist()
        assert config["render_url"] == "https://masterchief.example"
        assert config["logo_text"] == "JBTV"
        assert config["logo_color"] == "blue"
        assert config["collection_order"] == ["Transporter", "XXX"]
        assert config["web_app_url"] == "http://192.168.1.20:8080"
        focus_icon = Image.open(BytesIO(package.read("images/icon_focus_hd.png")))
        assert focus_icon.size == (336, 210)
        assert focus_icon.getpixel((168, 105)) == (31, 111, 235, 255)
        assert "components/IPTVPanel.xml" in package.namelist()
        assert "images/cinema_logo.png" in package.namelist()
        assert "manifest" in package.namelist()
        assert "supports_input_launch=1" in package.read("manifest").decode("utf-8").splitlines()
        panel = package.read("components/IPTVPanel.xml").decode("utf-8")
        ElementTree.fromstring(panel)
        main_scene = package.read("components/MainScene.xml").decode("utf-8-sig").replace("\r\n", "\n")
        assert '<IPTVPanel\n      id="iptvPanel"' in main_scene
        assert 'id="iptvPanel"\n      translation="[0, 0]"\n      visible="true"' in main_scene
        assert '<Video' in main_scene
        assert 'id="iptvPlayer"' in main_scene
        assert "components/HomePanel.xml" not in package.namelist()
        task = package.read("components/M3UTask.xml").decode("utf-8")
        assert "openSearchDialog" in panel
        assert "MasterChiefFavorites" in panel
        assert "EXTINF attributes" in panel
        assert '"Live TV", "Movies", "Series", "TV Shows", "All Categories", "Other / Unclassified"' in panel
        assert '"XXX"' in panel
        assert '"Jackie Chan Films"' in panel
        assert '"Transporter"' in panel
        assert '"Two and a Half Men"' in panel
        assert "isAdultChannel(channel, text)" in panel
        assert 'if channelGroup = "movies" or channelCategory = "movies" then return false' in panel
        for adult_term in (
            'Instr(1, channel.name, "XXX")',
            'Instr(1, lowerText, "big ass")',
            'Instr(1, lowerText, "blow job")',
            'Instr(1, lowerText, "big tits")',
            'word = "milf"',
            'word = "anal"',
            'word = "blondes"',
            'word = "brunettes"',
            'word = "babes"',
            'word = "hustler"',
        ):
            assert adult_term in panel
        assert "isJackieChanFilm(text)" in panel
        assert '"police story"' in panel
        assert 'Instr(1, text, "transporter")' in panel
        assert "two and a half men" in panel
        assert "openAboutMe()" in panel
        assert "MASTERCHIEF CINEMA" in panel
        assert "JOEY BALLZ" in panel
        assert "ReadAsciiFile(\"pkg:/data/app_config.json\")" in panel
        assert "m.visibleCollectionNames = configuredCollections" in panel
        assert '"Batman"' in panel
        assert '"The Big Bang Theory"' in panel
        assert '"Curb Your Enthusiasm"' in panel
        assert '"BBC Earth"' in panel
        assert '"24/7 Channels"' in panel
        assert '"HBO"' in panel
        assert '"CINEMAX"' in panel
        assert '"SHOWTIME"' in panel
        assert '"STARZ"' in panel
        assert '"NETFLIX"' in panel
        assert '"NEWS CHANNELS"' in panel
        assert "isNewsChannel(channel, text)" in panel
        for sport_collection in (
            '"Sports"',
            '"UFC"',
            '"WWE"',
            '"Boxing"',
            '"NFL"',
            '"NBA"',
            '"MLB"',
            '"NHL"',
            '"Soccer"',
            '"Motorsports"',
            '"Tennis"',
            '"Cricket"',
            '"Rugby"',
            '"Golf"',
            '"Olympics"',
        ):
            assert sport_collection in panel
        assert "addSportsCollections(channel, text)" in panel
        assert 'tokens.DoesExist("ufc")' in panel
        assert 'tokens.DoesExist("nfl")' in panel
        assert 'tokens.DoesExist("nba")' in panel
        assert 'tokens.DoesExist("soccer")' in panel
        assert '"Web Tools Links"' in panel
        for route in ('"/web_ide"', '"/tf_wizard"', '"/arm_creator"', '"/masterchief_code_ui"'):
            assert route in panel
        assert "Roku has no web browser, so scan a code" in panel
        assert "isTolkienMovie" in panel
        assert "prioritized = []" in panel
        assert "playbackFormatRank(ch)" in panel
        assert 'if format = "hls" then return 0' in panel
        assert 'if format = "mp2ts" then return 1' in panel
        assert 'if format = "mp4" then return 2' in panel
        assert 'Instr(1, title, "lord of the rings")' in panel
        assert 'Instr(1, title, "lotr")' not in panel
        assert "channel.metadata = item.metadata" in task
        assert 'poster.uri = s.logo' in panel
        assert 'poster = m.streamList.createChild("Poster")' in panel
        assert "tvg_genre" in panel
        assert 'genreText = " | Genre=" + genre' in panel
        assert "channel.search_text = buildSearchText(channel)" in panel
        assert "channels = m.channelsByGroup[groupName]" in panel
        assert "return Instr(1, searchTextOf(channel), m.searchQuery) > 0" in panel
        assert "m.favoriteCount = m.favoritesChannels.count()" in panel
        assert "m.searchQuery = LCase(dialog.text.trim())" in panel
        assert "candidates = channelsForGroup(g)" in panel
        assert 'm.viewMode = "shelves"' in panel
        assert "sub renderGenreShelves()" in panel
        assert "function handleGenreShelfKey(key as String)" in panel
        assert "shelfGenreForChannel(channel)" in panel
        assert "Switch to netflix genre rows" in panel
        assert 'text = "netflix view"' in panel
        assert "m.smartCollections[collectionName] = []" in panel
        assert "RIGHT+OK: Fav" in panel
        assert '"Search channels", "All channels"' in panel and '"Lord of the Rings"' in panel
        player = package.read("components/MainScene.brs").decode("utf-8")
        assert {"components/IntroSplash.xml", "sounds/intro.wav", "images/intro_logo.png"} <= set(package.namelist())
        assert 'createChild("IntroSplash")' in player
        assert 'use_default_playback: useDefaultPlayback(stream)' in panel
        assert 'if streamFormat <> "default" then streamData.streamFormat = streamFormat' in player
        assert "nextUntriedFormat()" in player
        assert "Auto-scanning with " in player
        assert "All playback format attempts (HLS, TS, DASH, MP4, MKV) failed" in player
        task_text = task
        assert 'ReadAsciiFile("pkg:/data/channels_index.json")' in task_text
        assert "sendChannelsBatch(channels)" in task_text
        assert 'm.task.observeField("batchIndex", "onData")' in panel
        assert 'm.task.batchAck = batchIndex' in panel
        assert 'Instr(1, normalized, "output=mp2ts")' in task_text
        scripts = {
            "IPTVPanel": ElementTree.fromstring(panel).find("script").text,
            "M3UTask": ElementTree.fromstring(task).find("script").text,
            "MainScene": player,
        }
        for name, script in scripts.items():
            assert not re.search(r"\b(?:or|and)[ \t]*$", script, re.IGNORECASE | re.MULTILINE), name


def test_build_packages_direct_tmdb_and_three_day_guide_without_server_urls(tmp_path):
    guide = {"news.us": [[100, 200, "News", "Description"]]}
    archive = build_roku_project(
        tmp_path / "builds" / "direct-build",
        {
            "channel_name": "MasterChief TV",
            "bundle_id": "com.masterchief.tv",
            "web_app_url": "http://192.168.1.50:8080",
            "guide_api_url": "http://192.168.1.50:8080/api/roku/guide/old",
            "guide_xmltv_url": "https://guide.example/guide.xml",
            "tmdb_api_key": "a" * 32,
        },
        [{"title": "News", "url": "https://stream.example/live/1.m3u8", "epg_id": "news.us"}],
        guide_programmes=guide,
    )
    project = tmp_path / "builds" / "direct-build"
    config = json.loads((project / "data" / "app_config.json").read_text(encoding="utf-8"))
    packaged_guide = json.loads((project / "data" / "guide.json").read_text(encoding="utf-8"))
    assert config["guide_api_url"] == ""
    assert config["guide_xmltv_url"] == "https://guide.example/guide.xml"
    assert config["tmdb_api_url"] == "https://api.themoviedb.org/3"
    assert config["tmdb_api_key"] == "a" * 32
    assert packaged_guide["programmes"]["news.us"][0] == {
        "start": 100, "end": 200, "title": "News", "description": "Description",
    }
    assert load_latest_build_guide(tmp_path / "builds") == (
        "https://guide.example/guide.xml", guide,
    )
    with zipfile.ZipFile(archive) as package:
        names = set(package.namelist())
        assert "data/guide.json" in names
        assert not {"components/CloudPanel.xml", "components/DiagPanel.xml", "components/EchoPanel.xml",
                    "components/NotifsPanel.xml", "components/PipelinesPanel.xml"} & names
        assert all(b"10.0.0.159" not in package.read(name) for name in names if name.endswith((".xml", ".brs")))


def test_latest_build_guide_skips_newer_builds_without_a_guide(tmp_path):
    import os
    entries = [{"title": "News", "url": "https://stream.example/live/1.m3u8", "epg_id": "news.us"}]
    base = {"channel_name": "MasterChief TV", "bundle_id": "com.masterchief.tv"}
    guide = {"news.us": [[100, 200, "News", ""]]}
    build_roku_project(tmp_path / "with-guide", {**base, "guide_xmltv_url": "https://guide.example/a.xml"},
                       entries, guide_programmes=guide)
    build_roku_project(tmp_path / "no-guide", base, entries)
    os.utime(tmp_path / "with-guide" / "data" / "app_config.json", (1, 1))
    assert load_latest_build_guide(tmp_path) == ("https://guide.example/a.xml", guide)


def test_render_thread_never_creates_url_transfer():
    panel = (Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml").read_text(encoding="utf-8")
    assert 'CreateObject("roUrlTransfer")' not in panel


def test_packaged_guide_keeps_soonest_listings_within_budget():
    guide = {
        "late.us": [[300, 400, "Late", "x" * 500]],
        "early.us": [[100, 200, "Early", "y" * 500], [200, 300, "Second", "z"]],
    }
    kept = _budget_guide_programmes(guide, max_bytes=360)
    assert kept == {"early.us": [{"start": 100, "end": 200, "title": "Early", "description": "y" * 160},
                                 {"start": 200, "end": 300, "title": "Second", "description": "z"}]}


@pytest.mark.parametrize("entry_count", [ROKU_PLAYLIST_SHARD_SIZE + 1, 100_001])
def test_build_roku_project_splits_large_playlists_into_small_shards(tmp_path, entry_count):
    entries = [
        {"title": f"Channel {index}", "url": f"https://streams.example/{index}.m3u8"}
        for index in range(entry_count)
    ]

    archive = build_roku_project(
        tmp_path / "sharded-build",
        {
            "channel_name": "MasterChief TV",
            "bundle_id": "com.masterchief.tv",
            "theme": "dark",
        },
        entries,
    )

    index = json.loads((tmp_path / "sharded-build" / "data" / "channels_index.json").read_text())
    assert index["count"] == len(entries)
    assert len(index["shards"]) == (entry_count + ROKU_PLAYLIST_SHARD_SIZE - 1) // ROKU_PLAYLIST_SHARD_SIZE
    shard_sizes = [
        len(json.loads((tmp_path / "sharded-build" / "data" / name).read_text()))
        for name in index["shards"]
    ]
    assert sum(shard_sizes) == entry_count
    assert max(shard_sizes) <= ROKU_PLAYLIST_SHARD_SIZE
    assert index["prefixes"] == ["https://streams.example/"]
    first_shard = json.loads((tmp_path / "sharded-build" / "data" / index["shards"][0]).read_text())
    assert first_shard[0]["url"] == "0.m3u8" and first_shard[0]["up"] == 0
    with zipfile.ZipFile(archive) as package:
        assert json.loads(package.read("data/channels_index.json"))["shards"] == index["shards"]
        assert sum(
            len(json.loads(package.read(f"data/{name}")))
            for name in index["shards"]
        ) == len(entries)
    loaded = load_latest_saved_playlist(tmp_path)
    assert len(loaded) == entry_count
    assert f"https://streams.example/{entry_count - 1}.m3u8" in {entry["url"] for entry in loaded}


@pytest.fixture(scope="module")
def brs_runner(tmp_path_factory):
    npx = shutil.which("npx.cmd") or shutil.which("npx")
    if npx is None:
        pytest.skip("Optional BrightScript interpreter requires npx.")
    version = subprocess.run(
        [npx, "--no-install", "brs", "--version"],
        capture_output=True, text=True, timeout=30,
    )
    if version.returncode:
        pytest.skip("Optional brs interpreter is not installed; no packages are downloaded by these tests.")
    directory = tmp_path_factory.mktemp("roku-brs")

    def run(script, names, harness):
        sections = []
        for name in names:
            match = re.search(
                rf"(?ms)^(?:sub|function) {name}\(.*?^end (?:sub|function)\b", script,
            )
            assert match, f"Missing BrightScript function: {name}"
            sections.append(match.group())
        # Pure helpers are added automatically when an extracted function needs them.
        for helper in ("isTrue",):
            body = "\n".join(sections)
            if helper not in names and f"{helper}(" in body and f"function {helper}(" not in harness:
                sections.append(re.search(
                    rf"(?ms)^function {helper}\(.*?^end function\b", script,
                ).group())
        path = directory / "harness.brs"
        path.write_text("\n\n".join(sections) + "\n\n" + harness, encoding="utf-8")
        result = subprocess.run(
            [npx, "--no-install", "brs", str(path)],
            capture_output=True, text=True, timeout=30,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert not result.stderr, result.stderr
        # Component scripts may print debug lines; the harness result is the last line.
        return json.loads(result.stdout.strip().splitlines()[-1])

    return run


@pytest.fixture(scope="module")
def roku_navigation_runtime(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = ("onKeyEvent", "pageSelection", "moveGroupSelection", "moveStreamSelection", "renderScrollbar")
    return lambda harness: brs_runner(script, names, harness)


def test_roku_panel_script_parses_with_guide(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = re.findall(r"(?m)^(?:sub|function)\s+(\w+)\(", script)
    result = brs_runner(script, names, """
sub main()
    print FormatJson({parsed: true})
end sub
""")
    assert result == {"parsed": True}


def test_roku_epg_task_parses_and_converts_xmltv_timestamps(brs_runner):
    task_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "EPGTask.xml"
    script = textwrap.dedent(ElementTree.parse(task_path).getroot().find("script").text)
    names = re.findall(r"(?m)^\s*(?:sub|function)\s+(\w+)\(", script)
    parsed = brs_runner(script, names, """
sub main()
    print FormatJson({parsed: true})
end sub
""")
    assert parsed == {"parsed": True}

    timestamps = brs_runner(script, ["xmltvSeconds"], """
sub main()
    print FormatJson({
        utc: xmltvSeconds("20260101120000 +0000"),
        offset: xmltvSeconds("20260101070000 -0500")
    })
end sub
""")
    expected = int(datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc).timestamp())
    assert timestamps == {"utc": expected, "offset": expected}

    listings = brs_runner(script, ["listingsAt"], """
sub main()
    first = {start: 100, title: "Now", description: ""}
    first["end"] = 200
    second = {start: 200, title: "Next", description: ""}
    second["end"] = 300
    print FormatJson(listingsAt({"news.us": [second, first], "old.us": []}, 150))
end sub
""")
    assert listings == {"news.us": {
        "now": {"start": 100, "stop": 200, "title": "Now", "description": ""},
        "next": {"start": 200, "stop": 300, "title": "Next", "description": ""},
    }}


@pytest.mark.parametrize("state,done", [("error", True), ("finished", True), ("buffering", False)])
def test_roku_intro_video_never_blocks_startup(brs_runner, state, done):
    intro_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IntroSplash.xml"
    script = ElementTree.parse(intro_path).getroot().find("script").text
    names = re.findall(r"(?m)^(?:sub|function)\s+(\w+)\(", script)
    result = brs_runner(script, [n for n in names if n != "init"], f"""
sub main()
    m.top = {{done: false, muted: false}}
    m.finished = false
    m.ticker = {{control: ""}}
    m.syncTimer = {{control: ""}}
    m.videoGuard = {{control: "", duration: 8}}
    m.video = {{state: "{state}", control: "play", unobserveField: noop}}
    onVideoState()
    print FormatJson({{done: m.top.done, control: m.video.control}})
end sub

sub noop(field as String)
end sub
""")
    assert result == {"done": done, "control": "stop" if done else "play"}


@pytest.mark.parametrize(
    "side,total,index,offset,keys,expected",
    [
        ("group", 100_003, 3, 0, ["fastforward"], (12, 9, False)),
        ("group", 100_003, 3, 0, ["fastforward", "rewind"], (3, 0, False)),
        ("group", 19, 17, 9, ["fastforward", "down"], (18, 18, False)),
        ("group", 0, 0, 0, ["fastforward", "rewind"], (0, 0, True)),
        ("stream", 100_003, 7, 0, ["fastforward"], (15, 8, True)),
        ("stream", 17, 15, 8, ["fastforward", "fastforward"], (16, 16, True)),
        ("stream", 17, 16, 16, ["rewind", "up"], (6, 6, True)),
        ("stream", 3, 0, 0, ["rewind", "fastforward"], (2, 0, True)),
        ("stream", 0, 0, 0, ["fastforward", "rewind"], (0, 0, True)),
    ],
)
def test_roku_remote_paging_preserves_valid_selection(
    roku_navigation_runtime, side, total, index, offset, keys, expected,
):
    state = json.dumps({
        "side": side, "total": total, "index": index, "offset": offset, "keys": keys,
    }).replace('"', '""')
    result = roku_navigation_runtime(f'''
sub main()
    state = ParseJson("{state}")
    m.focusSide = state.side
    m.groups = {{total: state.total, count: itemCount}}
    m.filtered = {{total: state.total, count: itemCount}}
    m.groupIdx = state.index
    m.groupOffset = state.offset
    m.streamOffset = state.offset
    m.streamCursor = state.index - state.offset
    m.maxRows = 9
    m.streamPageSize = 8
    m.streamCols = 2
    m.viewMode = "list"
    m.searchActive = true
    m.searchQuery = "bbc"
    m.aboutVisible = false
    m.webToolsVisible = false
    m.browseMode = "root"
    for each key in state.keys
        handled = onKeyEvent(key, true)
    end for
    if m.focusSide = "group"
        index = m.groupIdx
        offset = m.groupOffset
    else
        index = m.streamOffset + m.streamCursor
        offset = m.streamOffset
    end if
    print FormatJson({{index: index, offset: offset, searchActive: m.searchActive, handled: handled}})
end sub

function itemCount() as Integer
    return m.total
end function

sub filterGroup()
    m.streamOffset = 0
    m.streamCursor = 0
end sub

sub focusTop10()
end sub

sub renderGroups()
end sub

sub renderStreams()
end sub
''')
    assert result == {
        "index": expected[0], "offset": expected[1], "searchActive": expected[2], "handled": True,
    }


@pytest.mark.parametrize(
    "index,offset,keys,expected",
    [
        (0, 0, ["right", "right", "down"], (7, 0, "stream", False)),
        (2, 0, ["down", "down", "down", "down"], (22, 15, "stream", False)),
        (22, 15, ["down"], (22, 15, "stream", True)),
        (18, 10, ["down"], (22, 15, "stream", False)),
        (4, 0, ["right"], (4, 0, "stream", False)),
        (5, 0, ["left"], (5, 0, "group", False)),
        (7, 5, ["up", "up"], (2, 0, "stream", False)),
    ],
)
def test_roku_grid_view_moves_by_rows_and_columns(roku_navigation_runtime, index, offset, keys, expected):
    result = roku_navigation_runtime(f'''
sub main()
    m.focusSide = "stream"
    m.favoriteActionFocused = false
    m.filtered = []
    for i = 0 to 22
        m.filtered.push({{name: "Title"}})
    end for
    m.streamOffset = {offset}
    m.streamCursor = {index} - {offset}
    m.streamPageSize = 10
    m.streamCols = 5
    m.viewMode = "grid"
    m.aboutVisible = false
    m.webToolsVisible = false
    m.browseMode = "root"
    m.top10 = false
    for each key in {json.dumps(keys)}
        onKeyEvent(key, true)
    end for
    print FormatJson({{index: m.streamOffset + m.streamCursor, offset: m.streamOffset, side: m.focusSide, top10: m.top10}})
end sub

sub focusTop10()
    m.top10 = true
end sub

sub focusTabs()
end sub

sub renderGroups()
end sub

sub renderStreams()
end sub
''')
    assert result == {"index": expected[0], "offset": expected[1], "side": expected[2], "top10": expected[3]}


@pytest.mark.parametrize(
    "total,page_size,offset,thumb",
    [
        (0, 8, 0, None),
        (8, 8, 0, None),
        (100_000, 8, 0, (0, 18)),
        (100_000, 8, 99_992, (358, 18)),
        (10, 8, 8, (76, 300)),
    ],
)
def test_roku_scrollbar_stays_visible_and_within_track(
    roku_navigation_runtime, total, page_size, offset, thumb,
):
    result = roku_navigation_runtime(f'''
sub main()
    m.cBorder = "track"
    m.cBlue = "thumb"
    parent = {{children: [], createChild: createRectangle}}
    renderScrollbar(parent, 532, 376, {offset}, {total}, {page_size})
    print FormatJson(parent.children)
end sub

function createRectangle(nodeType as String) as Object
    child = {{}}
    m.children.push(child)
    return child
end function
''')
    if thumb is None:
        assert result == []
    else:
        assert result == [
            {"translation": [532, 0], "width": 3, "height": 376, "color": "track"},
            {"translation": [532, thumb[0]], "width": 3, "height": thumb[1], "color": "thumb"},
        ]


@pytest.mark.parametrize(
    "side,mini_active,expected",
    [
        ("stream", True, (True, "maximize", 0, 0)),
        ("group", True, (True, "maximize", 0, 0)),
        ("stream", False, (True, "", 1, 0)),
        ("group", False, (True, "", 0, 1)),
    ],
)
def test_roku_play_key_maximizes_mini_player_instead_of_toggling_favorite(
    roku_navigation_runtime, side, mini_active, expected,
):
    result = roku_navigation_runtime(f'''
sub main()
    m.top = {{playerCommand: ""}}
    m.favoriteToggles = 0
    m.groupToggles = 0
    m.aboutVisible = false
    m.webToolsVisible = false
    m.browseMode = "root"
    m.focusSide = "{side}"
    m.streamOffset = 0
    m.streamCursor = 0
    m.filtered = [{{}}]
    m.miniPlayerActive = {"true" if mini_active else "false"}
    handled = onKeyEvent("play", true)
    print FormatJson({{handled: handled, command: m.top.playerCommand, favoriteToggles: m.favoriteToggles, groupToggles: m.groupToggles}})
end sub

sub toggleFavorite()
    m.favoriteToggles = m.favoriteToggles + 1
end sub

sub toggleFavoriteGroup()
    m.groupToggles = m.groupToggles + 1
end sub
''')
    assert result == {
        "handled": expected[0], "command": expected[1],
        "favoriteToggles": expected[2], "groupToggles": expected[3],
    }


@pytest.mark.parametrize(
    "mini,keys,index,focused,toggles",
    [
        (False, ["right", "OK"], 23, True, 1),
        (True, ["right", "OK"], 23, True, 1),
        (True, ["right", "left"], 23, False, 0),
        (True, ["right", "back"], 23, False, 0),
        (True, ["right", "down"], 25, False, 0),
    ],
)
def test_roku_inline_favorite_button_works_without_leaving_title(
    roku_navigation_runtime, mini, keys, index, focused, toggles,
):
    key_json = json.dumps(keys).replace('"', '""')
    result = roku_navigation_runtime(f'''
sub main()
    m.top = {{playerCommand: ""}}
    m.favoriteToggles = 0
    m.plays = 0
    m.aboutVisible = false
    m.webToolsVisible = false
    m.browseMode = "movies"
    m.focusSide = "stream"
    m.favoriteActionFocused = false
    m.streamOffset = 20
    m.streamCursor = 3
    m.streamPageSize = 8
    m.streamCols = 2
    m.viewMode = "list"
    m.filtered = {{count: itemCount}}
    m.miniPlayerActive = {"true" if mini else "false"}
    for each key in ParseJson("{key_json}")
        handled = onKeyEvent(key, true)
    end for
    print FormatJson({{index: m.streamOffset + m.streamCursor, offset: m.streamOffset, focused: m.favoriteActionFocused, toggles: m.favoriteToggles, plays: m.plays, command: m.top.playerCommand, mode: m.browseMode}})
end sub

function itemCount() as Integer
    return 40
end function

sub toggleFavorite()
    m.favoriteToggles = m.favoriteToggles + 1
end sub

sub playChannel(index as Integer)
    m.plays = m.plays + 1
end sub

sub renderStreams()
end sub

function tileHasTmdbAction(channel as Dynamic) as Boolean
    return false
end function
''')
    assert result == {
        "index": index, "offset": 20, "focused": focused,
        "toggles": toggles, "plays": 0, "command": "", "mode": "movies",
    }


@pytest.mark.parametrize(
    "kind,keys,expected",
    [
        ("movies", ["right", "right", "OK"], (20, True, "tmdb", 0, ["https://tv/20"])),
        ("movies", ["right", "right", "left", "OK"], (20, True, "fav", 1, [])),
        ("movies", ["right", "right", "back"], (20, False, "fav", 0, [])),
        ("movies", ["right", "right", "right"], (21, False, "fav", 0, [])),
        ("live", ["right", "right"], (21, False, "fav", 0, [])),
    ],
)
def test_roku_tmdb_button_sits_beside_favorite(brs_runner, kind, keys, expected):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = (
        "onKeyEvent", "pageSelection", "moveGroupSelection", "moveStreamSelection", "renderScrollbar",
        "tileHasTmdbAction", "channelKind", "tmdbEnabled", "textOf", "isTextValue",
    )
    key_json = json.dumps(keys).replace('"', '""')
    result = brs_runner(script, names, f'''
sub main()
    m.top = {{playerCommand: ""}}
    m.favoriteToggles = 0
    m.opened = []
    m.aboutVisible = false
    m.webToolsVisible = false
    m.browseMode = "movies"
    m.focusSide = "stream"
    m.favoriteActionFocused = false
    m.tileAction = "fav"
    m.tmdbApiUrl = "https://mc/api/roku/tmdb/token"
    m.streamOffset = 20
    m.streamCursor = 0
    m.streamPageSize = 8
    m.streamCols = 2
    m.viewMode = "list"
    m.filtered = []
    for i = 0 to 39
        m.filtered.push({{url: "https://tv/" + stri(i).trim(), browse: {{content_type: "{kind}"}}}})
    end for
    m.miniPlayerActive = false
    for each key in ParseJson("{key_json}")
        onKeyEvent(key, true)
    end for
    print FormatJson({{index: m.streamOffset + m.streamCursor, focused: m.favoriteActionFocused, action: m.tileAction, toggles: m.favoriteToggles, opened: m.opened}})
end sub

sub toggleFavorite()
    m.favoriteToggles = m.favoriteToggles + 1
end sub

sub selectTmdbChannel(channel as Dynamic)
    m.tmdbSelected = channel
end sub

sub openTmdbDetails()
    m.opened.push(m.tmdbSelected.url)
end sub

sub renderStreams()
end sub
''')
    index, focused, action, toggles, opened = expected
    assert result == {"index": index, "focused": focused, "action": action, "toggles": toggles, "opened": opened}


@pytest.mark.parametrize(
    "saved,tmdb,expected",
    [
        (False, False, [("+ Fav", "selected", 187, 65, "font:SmallSystemFont")]),
        (True, False, [("- Fav", "selected", 187, 65, "font:SmallSystemFont")]),
        (False, True, [("+ Fav", "selected", 134, 54, "font:SmallestSystemFont"), ("TMDB", "text", 192, 60, "font:SmallestSystemFont")]),
    ],
)
def test_roku_title_renders_inline_favorite_action(brs_runner, saved, tmdb, expected):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = ("renderStreams", "roundBox", "tileHasTmdbAction", "channelKind", "tmdbEnabled", "textOf", "isTextValue")
    result = brs_runner(script, names, f'''
sub main()
    m.top = {{}}
    m.streamList = {{children: [], getChildCount: childCount, removeChildIndex: removeChild, createChild: addChild}}
    m.streamPosition = {{}}
    m.filtered = [{{name: "Movie", group: "Movies", url: "https://tv.example/movie.mp4", logo: "", stream_format: "mp4", http_headers: {{}}, browse: {{content_type: "movies"}}}}]
    m.favorites = {{}}
    if {"true" if saved else "false"} then m.favorites["https://tv.example/movie.mp4"] = true
    m.tmdbApiUrl = "{"https://mc/api/roku/tmdb/token" if tmdb else ""}"
    m.tileAction = "fav"
    m.streamOffset = 0
    m.streamCursor = 0
    m.streamPageSize = 8
    m.streamCols = 2
    m.viewMode = "list"
    m.focusSide = "stream"
    m.favoriteActionFocused = true
    m.cBlue = "blue"
    m.cCard = "card"
    m.cText = "text"
    m.cSelText = "selected"
    renderStreams()
    actions = []
    for each child in m.streamList.children
        if child.kind = "Label" and (child.text = "+ Fav" or child.text = "- Fav" or child.text = "TMDB")
            actions.push({{text: child.text, color: child.color, x: child.translation[0], width: child.width, font: child.font}})
        end if
    end for
    print FormatJson(actions)
end sub

function childCount() as Integer
    return m.children.count()
end function

sub removeChild(index as Integer)
    m.children.delete(index)
end sub

function addChild(kind as String) as Object
    child = {{kind: kind}}
    m.children.push(child)
    return child
end function

function useDefaultPlayback(channel as Object) as Boolean
    return false
end function

function findSlot(url as String) as Integer
    return -1
end function

sub renderScrollbar(parent as Object, x as Integer, height as Integer, offset as Integer, total as Integer, pageSize as Integer)
end sub

sub updateDetails()
end sub

function tileMetaText(channel as Object, extra as Dynamic) as String
    return channel.group
end function
''')
    assert result == [{"text": t, "color": c, "x": x, "width": w, "font": f} for t, c, x, w, f in expected]


@pytest.mark.parametrize(
    "mini,state,action,expected",
    [
        # Back in full screen keeps playback running in the mini player and returns to browsing.
        (False, "playing", "back", {"mini": True, "playerVisible": True, "panelVisible": True, "focus": "panel", "control": "play", "starts": 0, "width": 340}),
        (False, "paused", "back", {"mini": True, "playerVisible": True, "panelVisible": True, "focus": "panel", "control": "play", "starts": 0, "width": 340}),
        (False, "error", "back", {"mini": False, "playerVisible": False, "panelVisible": True, "focus": "panel", "control": "stop", "starts": 0, "width": 1280}),
        (True, "playing", "back", {"mini": False, "playerVisible": False, "panelVisible": True, "focus": "panel", "control": "stop", "starts": 0, "width": 1280}),
        (True, "playing", "stop", {"mini": False, "playerVisible": False, "panelVisible": True, "focus": "panel", "control": "stop", "starts": 0, "width": 1280}),
        (True, "playing", "maximize", {"mini": False, "playerVisible": True, "panelVisible": False, "focus": "player", "control": "play", "starts": 0, "width": 1280}),
        (True, "playing", "select_same", {"mini": False, "playerVisible": True, "panelVisible": False, "focus": "player", "control": "play", "starts": 0, "width": 1280}),
        (True, "playing", "select_other", {"mini": False, "playerVisible": True, "panelVisible": False, "focus": "player", "control": "play", "starts": 1, "width": 1280}),
    ],
)
def test_roku_mini_player_minimizes_maximizes_and_stops(brs_runner, mini, state, action, expected):
    script = (Path(__file__).resolve().parents[1] / "roku" / "components" / "MainScene.brs").read_text(encoding="utf-8")
    names = (
        "onKeyEvent", "setPlayerLayout", "minimizePlayer", "maximizePlayer",
        "closePlayer", "onPlayerCommand", "onChannelSelected", "startChannel", "hideSlotBar",
        "upNextVisible", "hideUpNext",
    )
    result = brs_runner(script, names, f'''
sub main()
    m.player = newNode({{visible: true, state: "{state}", control: "play", translation: [0, 0], width: 1280, height: 720, enableUI: true}})
    m.iptvPanel = newNode({{visible: false, miniPlayerActive: false}})
    m.progressClock = CreateObject("roTimespan")
    m.channelPreview = newNode({{}})
    m.channelPreviewBackground = newNode({{}})
    m.channelPreviewLabel = newNode({{}})
    m.playerStatusBackground = newNode({{visible: false}})
    m.miniPlayerBackground = newNode({{visible: false}})
    m.miniPlayerLabel = newNode({{visible: false, text: ""}})
    m.currentChannel = {{name: "News", url: "http://tv.example/live/1.m3u8"}}
    m.currentStreamFormat = "hls"
    m.playerMini = false
    m.starts = 0
    if {"true" if mini else "false"}
        setPlayerLayout(true)
        m.iptvPanel.visible = true
    end if
    m.player.focused = false
    m.iptvPanel.focused = false

    action = "{action}"
    if action = "back"
        handled = onKeyEvent("back", true)
        if not handled then stop
    else if action = "stop" or action = "maximize"
        onPlayerCommand({{data: action, GetData: messageData}})
    else
        url = m.currentChannel.url
        if action = "select_other" then url = "http://tv.example/live/2.m3u8"
        channel = {{name: "Next", url: url, stream_format: "hls", use_default_playback: false}}
        onChannelSelected({{data: channel, GetData: messageData}})
    end if

    focus = "none"
    if m.iptvPanel.focused then focus = "panel"
    if m.player.focused then focus = "player"
    print FormatJson({{mini: m.playerMini, playerVisible: m.player.visible, panelVisible: m.iptvPanel.visible, focus: focus, control: m.player.control, starts: m.starts, width: m.player.width, panelMini: m.iptvPanel.miniPlayerActive}})
end sub

function newNode(fields as Object) as Object
    fields.focused = false
    fields.setFocus = nodeSetFocus
    return fields
end function

sub nodeSetFocus(focus as Boolean)
    m.focused = focus
end sub

function messageData() as Object
    return m.data
end function

sub reportProgress(finished as Boolean)
end sub

sub startChannelPlayback(streamFormat as String)
    m.starts = m.starts + 1
    m.player.control = "play"
end sub
''')
    assert result == {**expected, "panelMini": expected["mini"]}


@pytest.mark.parametrize(
    "view,count,offset,cursor,save_ok,expected",
    [
        # Favoriting inside a long list keeps the highlighted title and page.
        ("All Channels", 40, 20, 3, True, {"offset": 20, "cursor": 3, "favorites": 1, "filtered": 40}),
        # Removing the last title from Favorites moves to the new last title on the same page.
        ("Favorites", 10, 8, 1, True, {"offset": 8, "cursor": 0, "favorites": 9, "filtered": 9}),
        ("All Channels", 40, 20, 3, False, {"offset": 20, "cursor": 3, "favorites": 0, "filtered": 40}),
        ("Favorites", 10, 8, 1, False, {"offset": 8, "cursor": 1, "favorites": 10, "filtered": 10}),
    ],
)
def test_roku_favorite_toggle_keeps_list_position(brs_runner, view, count, offset, cursor, save_ok, expected):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = ("toggleFavorite", "toggleFavoriteChannel", "restoreStreamPosition", "removeFavoriteChannel")
    result = brs_runner(script, names, f"""
sub main()
    m.favoriteSection = {{store: {{}}, saveOk: {"true" if save_ok else "false"}, GetKeyList: storeKeys, Read: storeRead, Write: storeWrite, Delete: storeDelete, Flush: storeFlush}}
    m.statusLbl = {{text: "", color: ""}}
    m.cGreen = "green"
    m.cRed = "red"
    m.streamPageSize = 8
    m.streamCols = 2
    m.viewMode = "list"
    m.browseMode = "root"
    m.groups = ["{view}"]
    m.groupIdx = 0
    m.favorites = {{}}
    m.favoritesChannels = []
    m.favoriteCount = 0
    channels = []
    for i = 0 to {count} - 1
        channel = {{name: "Title " + stri(i).trim(), url: "http://tv.example/" + stri(i).trim()}}
        channels.push(channel)
        if "{view}" = "Favorites"
            m.favorites[channel.url] = true
            m.favoritesChannels.push(channel)
            m.favoriteCount = m.favoriteCount + 1
            m.favoriteSection.store["favorite_" + stri(i + 1).trim()] = channel.url
        end if
    end for
    m.filtered = channels
    if "{view}" = "Favorites" then m.filtered = m.favoritesChannels
    m.streamOffset = {offset}
    m.streamCursor = {cursor}
    toggleFavorite()
    if not m.favoriteSection.saveOk and m.statusLbl.color <> "red" then stop
    print FormatJson({{offset: m.streamOffset, cursor: m.streamCursor, favorites: m.favoriteCount, filtered: m.filtered.count()}})
end sub

function storeKeys() as Object
    keys = []
    for each key in m.store
        keys.push(key)
    end for
    return keys
end function

function storeRead(key as String) as String
    return m.store[key]
end function

function storeWrite(key as String, value as String) as Boolean
    m.store[key] = value
    return true
end function

function storeDelete(key as String) as Boolean
    m.store.Delete(key)
    return true
end function

function storeFlush() as Boolean
    return m.saveOk
end function

sub filterGroup()
    m.filtered = m.favoritesChannels
    m.streamOffset = 0
    m.streamCursor = 0
end sub

sub renderGroups()
end sub

sub renderStreams()
end sub

sub renderTop10()
end sub
""")
    assert result == expected


def test_roku_top10_strip_switches_lists_and_plays_linked_titles(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = ("handleTop10Key", "top10Items", "nextTop10Mode", "channelForPlayback", "useDefaultPlayback", "accountAllowsPlayback", "accountInfo", "isFalse")
    result = brs_runner(script, names, """
sub main()
    m.useDefaultPlayback = false
    m.miniPlayerActive = false
    m.statusLbl = {text: "", color: ""}
    m.cGreen = "green"
    m.top = {selectedChannel: invalid}
    linked = {name: "Godfather HD", url: "http://tv.example/godfather.mp4", stream_format: "mp4"}
    m.top10 = {
        movies: [{rank: 1, url: "http://tv.example/missing.mp4", channel: invalid}, {rank: 2, url: linked.url, channel: linked}],
        series: [{rank: 1, url: "http://tv.example/wire.ts", channel: {name: "The Wire S01 E01", url: "http://tv.example/wire.ts", stream_format: "mp2ts"}}]
    }
    m.top10Mode = "movies"
    m.top10Idx = 0
    m.top10Offset = 0
    m.left = 0
    handleTop10Key("right")
    handleTop10Key("right")
    afterRight = m.top10Idx
    handleTop10Key("OK")
    played = m.top.selectedChannel.url
    handleTop10Key("left")
    handleTop10Key("OK")
    handleTop10Key("up")
    print FormatJson({afterRight: afterRight, played: played, mode: m.top10Mode, seriesCount: top10Items().count(), left: m.left})
end sub

sub renderTop10()
end sub

function tmdbEnabled() as Boolean
    return true
end function

sub leaveTop10()
    m.left = m.left + 1
end sub

sub openSearchDialog()
end sub

function toggleFavoriteChannel(channel as Object) as Boolean
    return true
end function
""")
    assert result == {
        "afterRight": 1,
        "played": "http://tv.example/godfather.mp4",
        "mode": "series",
        "seriesCount": 1,
        "left": 1,
    }


def test_roku_top10_links_shared_titles_and_cycles_available_lists(brs_runner):
    script = _panel_script()
    result = brs_runner(script, ("rebuildTop10Links", "linkTop10Channel", "onTop10LinkTimer", "nextTop10Mode", "top10Title", "top10Source", "textOf", "isTextValue"), """
sub main()
    shared = {name: "Shared", url: "http://tv/shared"}
    m.allChannels = [shared]
    m.tmdbOn = true
    m.top10LinkTimer = {control: ""}
    m.top10 = {
        movies: [{url: shared.url, imdb_title: "IMDb title"}],
        series: [],
        trending_movies: [{url: shared.url, tmdb_title: "TMDB title"}],
        trending_series: [{url: "http://tv/later", tmdb_title: "Later"}]
    }
    rebuildTop10Links()
    onTop10LinkTimer()
    later = {name: "Later", url: "http://tv/later"}
    linkTop10Channel(later)
    first = nextTop10Mode("movies")
    second = nextTop10Mode("trending_movies")
    wrapped = nextTop10Mode("trending_series")
    m.tmdbOn = false
    print FormatJson({
        movie: m.top10.movies[0].channel.name,
        trending: m.top10.trending_movies[0].channel.name,
        later: m.top10.trending_series[0].channel.name,
        first: first,
        second: second,
        wrapped: wrapped,
        disabled: nextTop10Mode("movies"),
        title: top10Title(m.top10.trending_movies[0]),
        source: top10Source("trending_movies")
    })
end sub

sub renderTop10()
end sub

function tmdbEnabled() as Boolean
    return m.tmdbOn
end function
""")
    assert result == {
        "movie": "Shared", "trending": "Shared", "later": "Later",
        "first": "trending_movies", "second": "trending_series", "wrapped": "movies",
        "disabled": "movies", "title": "TMDB title", "source": "TMDB",
    }


def test_roku_top10_relinking_processes_at_most_500_channels_per_tick(brs_runner):
    script = _panel_script()
    result = brs_runner(script, ("onTop10LinkTimer", "linkTop10Channel"), """
sub main()
    m.allChannels = []
    for i = 1 to 501
        m.allChannels.push({url: "http://tv/" + stri(i).trim()})
    end for
    m.top10LinkCursor = 0
    m.top10LinkTimer = {control: ""}
    m.top10Urls = {}
    m.top10Urls["http://tv/501"] = [{channel: invalid}]
    onTop10LinkTimer()
    first = m.top10LinkCursor
    scheduled = m.top10LinkTimer.control
    onTop10LinkTimer()
    print FormatJson({first: first, scheduled: scheduled, final: m.top10LinkCursor, linked: m.top10Urls["http://tv/501"][0].channel.url})
end sub

sub renderTop10()
end sub
""")
    assert result == {"first": 500, "scheduled": "start", "final": 501, "linked": "http://tv/501"}


def test_roku_tmdb_selection_debounces_and_ignores_live_channels(brs_runner):
    script = _panel_script()
    result = brs_runner(script, ("selectTmdbChannel", "channelKind", "textOf", "isTextValue"), """
sub main()
    m.tmdbApiUrl = "http://server/tmdb"
    m.tmdbSelected = invalid
    m.tmdbPendingOpen = ""
    m.tmdbTimer = {control: ""}
    m.tmdbCache = {}
    movie = {name: "Movie", url: "http://tv/movie", browse: {content_type: "movies"}}
    live = {name: "Live", url: "http://tv/live", browse: {content_type: "live"}}
    selectTmdbChannel(movie)
    scheduled = m.tmdbTimer.control
    m.tmdbTimer.control = ""
    selectTmdbChannel(movie)
    same = m.tmdbTimer.control
    m.tmdbPendingOpen = movie.url
    selectTmdbChannel(live)
    print FormatJson({scheduled: scheduled, same: same, live: m.tmdbTimer.control, pending: m.tmdbPendingOpen})
end sub

function tmdbEnabled() as Boolean
    return true
end function
""")
    assert result == {"scheduled": "start", "same": "", "live": "", "pending": ""}


def test_roku_tmdb_uses_packaged_credentials_and_direct_metadata(brs_runner):
    script = _panel_script()
    result = brs_runner(script, (
        "tmdbAuthParams", "tmdbHeaders", "normalizeTmdbTitle", "tmdbParseTitle", "tmdbTitleRegexes", "findTmdbSearchMatch",
        "normalizeTmdbDetails", "textOf", "isTextValue",
    ), """
sub main()
    m.tmdbApiKey = "public-package-key"
    m.tmdbAccessToken = ""
    keyParams = tmdbAuthParams()
    m.tmdbApiKey = ""
    m.tmdbAccessToken = "private-read-token"
    bearerHeaders = tmdbHeaders()
    match = findTmdbSearchMatch([
        {id: 603, title: "The Matrix", release_date: "1999-03-30"},
        {id: 604, title: "The Matrix Reloaded", release_date: "2003-05-15"}
    ], "The Matrix", "1999")
    details = normalizeTmdbDetails({
        id: 603, title: "The Matrix", release_date: "1999-03-30",
        overview: "A computer hacker learns the truth.", runtime: 136,
        poster_path: "/poster.jpg", backdrop_path: "/backdrop.jpg",
        genres: [{name: "Science Fiction"}], vote_average: 8.2, vote_count: 100,
        credits: {cast: [{name: "Keanu Reeves"}], crew: [{name: "Lana Wachowski", job: "Director"}]},
        videos: {results: [{site: "YouTube", type: "Trailer", key: "Abcdef123"}]}
    }, "movies")
    print FormatJson({
        key: keyParams.api_key, bearer: bearerHeaders.Authorization,
        match: match.id, poster: details.poster, trailer: details.trailer.key,
        director: details.people[0], tmdb_url: details.tmdb_url
    })
end sub
""")
    assert result == {
        "key": "public-package-key",
        "bearer": "Bearer private-read-token",
        "match": 603,
        "poster": "https://image.tmdb.org/t/p/w342/poster.jpg",
        "trailer": "Abcdef123",
        "director": "Lana Wachowski",
        "tmdb_url": "https://www.themoviedb.org/movie/603",
    }


def test_roku_tmdb_matches_provider_titles_with_years_and_tags(brs_runner):
    result = brs_runner(_panel_script(), (
        "normalizeTmdbTitle", "tmdbParseTitle", "tmdbTitleRegexes", "findTmdbSearchMatch", "textOf", "isTextValue",
    ), """
sub main()
    parsed = []
    for each title in ["The Photographer of Mauthausen (2018)", "EN - Dune: Part Two 4K 2024", "Invasion S02 E01", "Inception.2010.1080p"]
        parsed.push(tmdbParseTitle(title))
    end for
    movie = findTmdbSearchMatch([
        {id: 1, title: "Mauthausen", release_date: "2018-01-01"},
        {id: 2, title: "The Photographer of Mauthausen", release_date: "2018-10-26"}
    ], parsed[0].key, parsed[0].year)
    offYear = findTmdbSearchMatch([{id: 3, name: "Invasion", first_air_date: "2021-10-22"}], parsed[2].key, "2023")
    print FormatJson({parsed: parsed, movie: movie.id, off_year: offYear.id})
end sub
""")
    assert result == {
        "parsed": [
            {"key": "photographer of mauthausen", "year": "2018"},
            {"key": "dune part two", "year": "2024"},
            {"key": "invasion", "year": ""},
            {"key": "inception", "year": "2010"},
        ],
        "movie": 2,
        "off_year": 3,
    }


def test_roku_tmdb_response_for_previous_selection_does_not_replace_current_card(brs_runner):
    script = _panel_script()
    result = brs_runner(script, (
        "onTmdbDetails", "cacheTmdbResponse", "normalizeTmdbDetails", "textOf", "isTextValue", "isTrue",
    ), """
sub main()
    m.tmdbDetailTask = {}
    m.tmdbCache = {}
    m.tmdbCacheKeys = []
    m.tmdbTimer = {control: ""}
    m.tmdbSelected = {url: "http://tv/current"}
    m.tmdbPendingOpen = ""
    m.focusSide = "stream"
    m.statusLbl = {text: "", color: ""}
    m.updates = 0
    msg = {GetData: getResponse}
    onTmdbDetails(msg)
    print FormatJson({cached: m.tmdbCache.DoesExist("http://tv/previous"), updates: m.updates, retry: m.tmdbTimer.control})
end sub

function getResponse() as Object
    return {id: "http://tv/previous", phase: "details", ok: true, kind: "movies", data: {
        id: 603, title: "Previous", release_date: "1999-03-30", overview: "Details",
        credits: {cast: [], crew: []}, videos: {results: []}
    }}
end function

function tmdbEnabled() as Boolean
    return true
end function

sub updateDetails()
    m.updates = m.updates + 1
end sub

sub renderTop10()
    m.updates = m.updates + 1
end sub

sub openTmdbDetails()
end sub
""")
    assert result == {"cached": True, "updates": 0, "retry": "start"}


def test_roku_tmdb_card_uses_cached_details_and_preserves_provider_art(brs_runner):
    script = _panel_script()
    result = brs_runner(script, ("showTmdbCard", "textOf", "isTextValue", "isTrue", "formatRating"), """
sub main()
    m.featurePoster = {uri: "http://tv/provider.jpg"}
    m.featureMeta = {text: "Movie"}
    m.featureInfo = {text: "Original"}
    m.featureHint = {text: ""}
    channel = {url: "http://tv/movie", logo: "http://tv/provider.jpg"}
    m.tmdbCache = {}
    m.tmdbCache[channel.url] = {found: true, details: {
        poster: "http://tmdb/poster.jpg", certification: "PG-13", runtime: 120,
        rating: 7.8, genres: ["Drama"], overview: "A story."
    }}
    showTmdbCard(channel)
    print FormatJson({poster: m.featurePoster.uri, meta: m.featureMeta.text.Replace(chr(10), " / "), info: m.featureInfo.text.Replace(chr(10), " / "), hint: m.featureHint.text})
end sub

function tmdbEnabled() as Boolean
    return true
end function
""")
    assert result == {
        "poster": "http://tv/provider.jpg", "meta": "Movie / PG-13 | 120 min",
        "info": "TMDB 7.8/10 / Drama / A story.", "hint": "OK Play   Menu > TMDB details",
    }


def test_roku_settings_menu_and_playback_ignore_expired_subscription_status(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = (
        "accountAllowsPlayback", "accountInfo", "isFalse", "isTrue", "settingsMenuItems", "settingsPageOf",
        "accountShortLabel", "updatesMenuLabel", "updateInfo", "tmdbEnabled", "textOf", "isTextValue",
        "accountBuildLabel", "introMode", "introModeLabel",
    )
    result = brs_runner(script, names, """
sub main()
    m.themeName = "Azure"
    m.settingsSection = invalid
    m.accountApiUrl = "http://10.0.0.160:8080/api/roku/account/token"
    m.shown = ""
    m.account = {account: {status: "expired", can_play: false, trial_days_left: 0}, update: {available: true}}
    blocked = not accountAllowsPlayback()
    labels = []
    for each item in settingsMenuItems()
        labels.push(item.label)
    end for
    m.shown = m.shown + "|"
    m.account.account = {status: "trial", can_play: true, trial_days_left: 12}
    allowed = accountAllowsPlayback()
    print FormatJson({blocked: blocked, allowed: allowed, shown: m.shown, labels: labels, trial: accountShortLabel(), devicePage: settingsPageOf("device"), build: accountBuildLabel("20260102.030405")})
end sub

function backgroundLabel(id as String) as String
    return "Starfield"
end function

function currentBackground() as String
    return "starfield"
end function

sub showSettingsInfo(kind as String, title as String, message as String, buttons as Object)
    m.shown = m.shown + title
end sub
""")
    assert result == {
        "blocked": False,
        "allowed": True,
        "shown": "|",
        "labels": [
            "Color theme: Azure", "Background: Starfield", "Intro animation: On with sound", "EPG / TV Guide", "Playlists",
            "TMDB movie info: On", "Updates: new build ready", "Device info and MAC address",
        ],
        "trial": "Trial, 12 days left",
        "devicePage": 1,
        "build": "2026-01-02 03:04 UTC",
    }


def test_roku_studio_config_applies_branding_and_explore_layout(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = ("loadStudioConfig", "isTextValue", "applyExploreLayout")
    result = brs_runner(script, names, """
sub main()
    m.appTitle = "MASTERCHIEF CINEMA"
    m.appTagline = "ECHO STARLITE EDITION"
    m.studioAccent = ""
    m.cBlue = "theme"
    m.studioBackground = "starfield"
    m.customCategories = []
    m.exploreRows = []
    m.hiddenRows = {}
    loadStudioConfig({title: "JB CINEMA", tagline: "", accent: "0xFF0000FF", background: "plain", custom_categories: ["Marvel", 5], explore_rows: ["Marvel", "Movies", "Ghost"], hidden_rows: ["Help"]})
    layout = applyExploreLayout(["About Me", "Help", "All Channels", "Movies", "Marvel"])
    m.hiddenRows = {"All Channels": true}
    m.exploreRows = []
    empty = applyExploreLayout(["All Channels"])
    print FormatJson({title: m.appTitle, tagline: m.appTagline, accent: m.cBlue, bg: m.studioBackground, cats: m.customCategories, layout: layout, empty: empty})
end sub
""")
    assert result == {
        "title": "JB CINEMA",
        "tagline": "",
        "accent": "0xFF0000FF",
        "bg": "plain",
        "cats": ["Marvel"],
        "layout": ["Marvel", "Movies", "About Me", "All Channels"],
        "empty": ["All Channels"],
    }


def test_roku_details_accept_numeric_fields_from_continue_watching(brs_runner):
    # Continue Watching items store the playback length as a number; this used to halt the app.
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = ("updateDetails", "textOf", "isTextValue", "formatExtinfMetadata")
    result = brs_runner(script, names, """
sub main()
    m.featurePoster = {uri: ""}
    m.featureTitle = {text: ""}
    m.featureMeta = {text: ""}
    m.featureInfo = {text: ""}
    m.featureHint = {text: ""}
    m.streamOffset = 0
    m.streamCursor = 0
    m.filtered = [{name: "Dune (2021)", url: "http://tv.example/dune.mkv", group: "2021 Movies", logo: "", stream_format: "mkv", kind: "movies", position: 1200, duration: 5500, tvg_id: 42, metadata: {tvg_rating: 7}}]
    updateDetails()
    print FormatJson({title: m.featureTitle.text, detail: m.detailText.Replace(chr(10), " / ")})
end sub

sub selectTmdbChannel(channel as Dynamic)
end sub

sub showTmdbCard(channel as Object)
end sub

function channelKindLine(channel as Object) as String
    return ""
end function

function channelInfoText(channel as Object, groupName as String, genre as String) as String
    return groupName
end function

function channelActionHint(channel as Object) as String
    return ""
end function
""")
    assert result["title"] == "Dune (2021)"
    assert "Duration=5500" in result["detail"]
    assert "TVG-ID=42" in result["detail"]
    assert "tvg-rating=7" in result["detail"]


def test_roku_playlist_controls_menu_is_paged_to_fit_the_screen(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    result = brs_runner(script, ("optionsMenuItems", "optionsMenuPage"), """
sub main()
    m.useDefaultPlayback = false
    m.miniPlayerActive = true
    pages = []
    for page = 0 to 9
        pages.push(optionsMenuPage(page))
    end for
    print FormatJson(pages)
end sub
""")
    seen = []
    for page in result:
        assert len(page["buttons"]) <= 8
        seen += [b for b in page["buttons"] if b not in ("More options >", "< Back", "Close")]
    assert result[0]["title"] == "Playlist controls (1/4)"
    assert result[-1]["title"] == "Playlist controls (4/4)"
    assert "Settings" in seen and "Stream details" in seen and "Stop mini player" in seen


def test_roku_never_sorts_registry_key_lists_directly():
    # Real Roku devices return an roList from GetKeyList(), and roList has no sort().
    roku_dir = Path(__file__).resolve().parents[1] / "roku"
    for path in [*roku_dir.glob("components/*.xml"), *roku_dir.glob("components/*.brs"), *roku_dir.glob("source/*.brs")]:
        source = path.read_text(encoding="utf-8")
        key_list_vars = set(re.findall(r"(\w+)\s*=\s*[\w.]+\.GetKeyList\(\)", source))
        for name in key_list_vars:
            assert not re.search(rf"\b{name}\.sort\(", source, re.IGNORECASE), f"{path.name}: {name}.sort()"


def test_roku_saved_playlists_add_replace_and_delete(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = (
        "playlistHost", "validatePlaylistUrl", "ensurePlaylistSource", "addPlaylistSource",
        "usePlaylistOnly", "deletePlaylistSource", "setPlaylistEnabled", "playlistSources",
    )
    result = brs_runner(script, names, """
sub main()
    m.playlistConfig = {builtin: true, lists: []}
    steps = []
    steps.push(addPlaylistSource("", "ftp://bad.example/list.m3u", false))
    steps.push(addPlaylistSource("", "http://user:pw@iptv.example:8080/get.php?type=m3u", false))
    added = FormatJson(playlistSources())
    steps.push(addPlaylistSource("Backup", "https://backup.example/list.m3u", true))
    replaced = FormatJson(playlistSources())
    usePlaylistOnly(0)
    onlyFirst = FormatJson(playlistSources())
    deletePlaylistSource(0)
    setPlaylistEnabled(0, false)
    afterDelete = FormatJson(playlistSources())
    print FormatJson({steps: steps, added: ParseJson(added), replaced: ParseJson(replaced), onlyFirst: ParseJson(onlyFirst), afterDelete: ParseJson(afterDelete), names: [m.playlistConfig.lists[0].name]})
end sub
""")
    assert result["steps"] == ["The URL must start with http:// or https://.", "", ""]
    assert result["added"] == [
        {"type": "pkg", "name": "Built-in playlist"},
        {"type": "url", "name": "iptv.example:8080", "url": "http://user:pw@iptv.example:8080/get.php?type=m3u"},
    ]
    assert result["replaced"] == [{"type": "url", "name": "Backup", "url": "https://backup.example/list.m3u"}]
    assert result["onlyFirst"] == [
        {"type": "url", "name": "iptv.example:8080", "url": "http://user:pw@iptv.example:8080/get.php?type=m3u"},
    ]
    # Deleting the only enabled list and disabling the rest falls back to the built-in playlist.
    assert result["afterDelete"] == [{"type": "pkg", "name": "Built-in playlist"}]
    assert result["names"] == ["Backup"]


def test_roku_device_m3u_parser_reads_extinf_and_rewrites_xtream_live(brs_runner):
    task_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "M3UTask.xml"
    script = textwrap.dedent(ElementTree.parse(task_path).getroot().find("script").text)
    names = ("parseM3UText", "parseExtinfLine", "rewriteXtreamLiveUrls", "splitHttpUrl")
    result = brs_runner(script, names, r"""
sub main()
    q = chr(34)
    nl = chr(13) + chr(10)
    text = "#EXTM3U" + nl
    text = text + "#EXTINF:-1 tvg-id=" + q + "news.us" + q + " tvg-logo=" + q + "http://img/n.png" + q + " group-title=" + q + "News, US" + q + ",CNN HD" + nl
    text = text + "http://tv.example:8080/user/pass/101" + nl
    text = text + "#EXTINF:-1 group-title=" + q + "Radio" + q + ",Jazz FM" + nl
    text = text + "http://tv.example:8080/user/pass/102" + nl
    text = text + "#EXTINF:7200,The Movie" + nl
    text = text + "#EXTGRP:Films" + nl
    text = text + "#EXTVLCOPT:http-user-agent=Kodi" + nl
    text = text + "http://tv.example:8080/movie/user/pass/55.mkv" + nl
    text = text + "#EXTINF:-1,Other Account" + nl
    text = text + "http://tv.example:8080/other/secret/103?token=1" + nl
    text = text + "not-a-url" + nl
    items = parseM3UText(text)
    rewriteXtreamLiveUrls(items)
    out = []
    for each item in items
        out.push({title: item.title, url: item.url, group: item.group, logo: item.logo, tvg_id: item.tvg_id, duration: item.duration, format: item.stream_format, headers: item.http_headers, browse: item.browse})
    end for
    print FormatJson(out)
end sub
""")
    assert [item["title"] for item in result] == ["CNN HD", "Jazz FM", "The Movie", "Other Account"]
    news, radio, movie, other = result
    assert news["url"] == "http://tv.example:8080/live/user/pass/101.m3u8"
    assert news["format"] == "hls" and news["browse"] == {"content_type": "live"}
    assert (news["group"], news["logo"], news["tvg_id"]) == ("News, US", "http://img/n.png", "news.us")
    assert radio["url"] == "http://tv.example:8080/user/pass/102" and radio["format"] is None
    assert movie["group"] == "Films" and movie["duration"] == "7200"
    assert movie["headers"] == {"User-Agent": "Kodi"} and movie["browse"] == {"content_type": "movies"}
    # A bare path for an account that never appears in movie/series/live URLs is left alone.
    assert other["url"] == "http://tv.example:8080/other/secret/103?token=1"


def test_roku_device_playlist_normalization_preserves_epg_channel_mapping(brs_runner):
    task_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "M3UTask.xml"
    script = textwrap.dedent(ElementTree.parse(task_path).getroot().find("script").text)
    result = brs_runner(script, ("normalizeChannels",), """
sub main()
    parsed = [{
        title: "FOX 5",
        url: "https://tv.example/live/1.m3u8",
        group: "Local TV",
        category: "Local TV",
        logo: "",
        stream_format: "hls",
        http_headers: {},
        tvg_id: "foxwnyw.us",
        epg_id: "FOXWNYW.us",
        program_now: {title: "News"},
        program_next: {title: "Weather"},
        duration: "",
        metadata: {},
        browse: {content_type: "live"}
    }]
    channels = normalizeChannels(parsed)
    print FormatJson(channels)
end sub
""")
    assert result[0]["tvg_id"] == "foxwnyw.us"
    assert result[0]["epg_id"] == "FOXWNYW.us"
    assert result[0]["program_now"]["title"] == "News"
    assert result[0]["program_next"]["title"] == "Weather"


def test_roku_guide_received_before_playlist_batches_updates_loaded_channels(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    result = brs_runner(script, ("onGuideData", "onData", "applyGuideToChannel", "applyGuideProgrammes", "isGuideChannel",
                                 "collectGuideId", "guideListingsAt", "isTextValue", "textOf", "isTrue"), r"""
function guideNowSeconds() as Integer
    return 150
end function

function localGuideTime() as String
    return "12:34"
end function

sub renderStreams()
end sub

sub updateDetails()
end sub

sub addChannelToIndex(groupName as String, channel as Object)
end sub

sub addBrowseEntry(groups as Object, groupName as String, channel as Object)
end sub

sub linkTop10Channel(channel as Object)
end sub

sub main()
    m.guideTask = {listingsJson: "{""ok"":true,""programmes"":{""FOXWNYW.us"":[{""start"":100,""end"":200,""title"":""News"",""description"":""Description""}]}}"}
    m.allChannels = []
    m.guideIds = []
    m.guideIdSeen = {}
    m.guideChannelList = []
    m.providerGroups = {}
    m.smartCollections = {}
    m.tolkienChannels = []
    m.browseItems = {live: [], movies: [], series: [], unclassified: []}
    m.browseGroups = {live: {}, movies: {}, series: {}, years: {}, genres: {}, shows: {}, unclassified: {}}
    m.favorites = {}
    m.favoritesChannels = []
    m.lastBatchIndex = 0
    m.loadPanelMs = 0
    m.statusLbl = {}
    m.cSub = 0
    m.task = {
        batchIndex: 1,
        channelsJson: "[{""name"":""FOX 5"",""url"":""https://tv.example/live/1.m3u8"",""group"":""News"",""epg_id"":""FOXWNYW.us"",""browse"":{""search_text"":""fox"",""collections"":[],""content_type"":""live""}}]"
    }
    onGuideData()
    onData()
    print FormatJson({count: m.guideChannelCount, channel: m.allChannels[0], ids: m.guideIds})
end sub
""")
    assert result["count"] == 1
    assert result["channel"]["program_now"]["title"] == "News"
    assert result["ids"] == ["FOXWNYW.us"]


def test_roku_packed_shard_batch_restores_links_and_defers_search_text(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    result = brs_runner(script, ("onData", "unpackChannel", "searchTextOf", "buildSearchText", "collectGuideId",
                                 "applyGuideToChannel", "isGuideChannel", "isTextValue", "textOf", "isTrue"), r"""
sub addChannelToIndex(groupName as String, channel as Object)
    m.indexed.push(groupName)
end sub

sub addBrowseEntry(groups as Object, groupName as String, channel as Object)
end sub

sub linkTop10Channel(channel as Object)
end sub

sub main()
    m.allChannels = []
    m.guideIds = []
    m.guideIdSeen = {}
    m.guideChannelList = []
    m.providerGroups = {}
    m.smartCollections = {"Batman": []}
    m.tolkienChannels = []
    m.browseItems = {live: [], movies: [], series: [], unclassified: []}
    m.browseGroups = {live: {}, movies: {}, series: {}, years: {}, genres: {}, shows: {}, unclassified: {}}
    m.favorites = {}
    m.favoritesChannels = []
    m.indexed = []
    m.lastBatchIndex = 0
    m.loadPanelMs = 0
    m.linkPrefixes = invalid
    m.statusLbl = {}
    m.cSub = 0
    m.task = {
        batchIndex: 1,
        prepared: true,
        prefixes: ["http://tv.example/movie/u/p/", "https://img.example/"],
        channelsJson: "[{""title"":""Batman Begins (2005)"",""url"":""7.mkv"",""up"":0,""logo"":""b.jpg"",""lp"":1,""group"":""Action"",""stream_format"":""mkv"",""browse"":{""content_type"":""movies"",""collections"":[""Batman""],""tolkien"":true}},{""title"":""Plain"",""url"":""https://other.example/a.m3u8"",""group"":""News"",""stream_format"":""hls"",""browse"":{""content_type"":""live""}}]"
    }
    onData()
    first = m.allChannels[0]
    second = m.allChannels[1]
    deferred = first.search_text = invalid
    print FormatJson({
        url: first.url, logo: first.logo, name: first.name, category: first.category,
        plain_url: second.url, plain_logo: second.logo, indexed: m.indexed,
        batman: m.smartCollections["Batman"].count(), tolkien: m.tolkienChannels.count(),
        movies: m.browseItems.movies.count(), deferred: deferred, search: searchTextOf(first), ack: m.task.batchAck
    })
end sub
""")
    assert result == {
        "url": "http://tv.example/movie/u/p/7.mkv",
        "logo": "https://img.example/b.jpg",
        "name": "Batman Begins (2005)",
        "category": "Action",
        "plain_url": "https://other.example/a.m3u8",
        "plain_logo": "",
        "indexed": ["Action", "News"],
        "batman": 1,
        "tolkien": 1,
        "movies": 1,
        "deferred": True,
        "search": "batman begins (2005) action action",
        "ack": 1,
    }


def test_roku_guide_refresh_uses_epg_id_and_clears_stale_now_next(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    result = brs_runner(script, ("onGuideData", "applyGuideToChannel", "applyGuideProgrammes", "isGuideChannel",
                                 "guideListingsAt", "isTextValue", "textOf"), r"""
function guideNowSeconds() as Integer
    return 150
end function

function localGuideTime() as String
    return "12:34"
end function

sub renderStreams()
end sub

sub updateDetails()
end sub

sub main()
    m.guideTask = {listingsJson: "{""ok"":true,""programmes"":{""FOXWNYW.us"":[{""start"":100,""end"":200,""title"":""News"",""description"":""Description""},{""start"":200,""end"":300,""title"":""Weather"",""description"":""Description""}]}}"}
    m.allChannels = [
        {name: "FOX 5", epg_id: "FOXWNYW.us", tvg_id: "foxwnyw.us"},
        {name: "Unmatched", tvg_id: "missing.us", program_now: {title: "Old"}, program_next: {title: "Stale"}},
        {name: "Movie", url: "https://tv.example/movie/1", tvg_id: "FOXWNYW.us", program_now: {title: "Old"}},
        {name: "Radio", category: "Radio", tvg_id: "FOXWNYW.us"},
        {name: "Fallback", epg_id: "missing.us", tvg_id: "FOXWNYW.us"}
    ]
    m.guideChannelList = m.allChannels
    onGuideData()
    print FormatJson({
        matched: m.guideChannelCount,
        now: m.allChannels[0].program_now.title,
        next: m.allChannels[0].program_next.title,
        stale_now: m.allChannels[1].DoesExist("program_now"),
        stale_next: m.allChannels[1].DoesExist("program_next"),
        movie_now: m.allChannels[2].DoesExist("program_now"),
        radio_now: m.allChannels[3].DoesExist("program_now"),
        fallback_now: m.allChannels[4].program_now.title,
        updated: m.guideUpdatedText
    })
end sub
""")
    assert result == {
        "matched": 2,
        "now": "News",
        "next": "Weather",
        "stale_now": False,
        "stale_next": False,
        "movie_now": False,
        "radio_now": False,
        "fallback_now": "News",
        "updated": "12:34",
    }


def test_roku_guide_grid_keeps_duplicate_channels_and_pages_without_changing_playback(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = (
        "isTextValue", "textOf", "guideChannelsForPlaylist", "filterGuideChannels", "channelHasGuide",
        "openGuideGrid", "openGuideGridOptions", "onGuideGridOption", "onGuideGridSearch",
        "applyGuideGridFilter", "startGuideGridRequest", "guideGridIds", "guideGridProgrammes",
        "handleGuideGridKey", "renderGuideGrid", "guideGridTime", "guideGridDay",
    )
    result = brs_runner(script, names, """
sub main()
    channels = [
        {name: "News", group: "TV", url: "http://tv/live/1", epg_id: "build.us", tvg_id: "news.us"},
        {name: "News", group: "TV", url: "http://tv/live/2", epg_id: "build.us", tvg_id: "news.us"},
        {name: "Movie", group: "TV", url: "http://tv/movie/3"},
        {name: "Radio", group: "Radio", url: "http://tv/live/4"}
    ]
    for i = 3 to 9
        channels.push({name: "Channel", group: "TV", url: "http://tv/live/" + stri(i).trim()})
    end for
    m.guideGridChannels = guideChannelsForPlaylist(channels)
    m.guideGridIndex = 0
    m.guideGridOffset = 0
    m.guideGridSlot = 0
    m.guideGridStart = 3600
    m.guideGridMinStart = 3600
    m.guideGridMaxStart = 3600 + 22 * 3600
    m.requests = 0
    m.played = ""
    ids = guideGridIds()
    filtered = filterGuideChannels(m.guideGridChannels, "NEWS", true)
    fallback = guideGridProgrammes(m.guideGridChannels[0], {"build.us": [], "news.us": [{title: "News Now"}]})
    missing = guideGridProgrammes(m.guideGridChannels[0], {})
    handleGuideGridKey("down")
    handleGuideGridKey("OK")
    played = m.played
    m.guideGridIndex = 0
    for i = 1 to 7
        handleGuideGridKey("down")
    end for
    for i = 1 to 4
        handleGuideGridKey("right")
    end for
    print FormatJson({count: m.guideGridChannels.count(), ids: ids, filtered: filtered.count(), fallback: fallback[0].title, missing: missing.count(),
        played: played, index: m.guideGridIndex, offset: m.guideGridOffset,
        start: m.guideGridStart, slot: m.guideGridSlot, requests: m.requests})
end sub

sub queueGuideGridRequest()
    m.requests = m.requests + 1
end sub

sub closeGuideGrid()
end sub

sub playStream(channel as Object)
    m.played = channel.url
end sub

function pageLabel(parent as Object, x as Integer, y as Integer, w as Integer, h as Integer, text as String, font as String, color as String) as Object
    return {}
end function
""")
    assert result == {
        "count": 9,
        "ids": ["build.us", "news.us"],
        "filtered": 2,
        "fallback": "News Now",
        "missing": 0,
        "played": "http://tv/live/2",
        "index": 7,
        "offset": 1,
        "start": 10800,
        "slot": 0,
        "requests": 2,
    }


def test_roku_guide_grid_defaults_to_epg_channels_with_fallback(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = ("isTextValue", "textOf", "filterGuideChannels", "channelHasGuide", "selectGuideGridChannels")
    result = brs_runner(script, names, """
sub main()
    m.guideGridAllChannels = [
        {name: "Matched", group: "TV", epg_id: "a.us"},
        {name: "Matched", group: "TV", epg_id: "a.us"},
        {name: "Live listings", group: "TV", tvg_id: "b.us", program_now: {title: "Now"}},
        {name: "Tvg only", group: "TV", tvg_id: "c.us"},
        {name: "Nothing", group: "TV"}
    ]
    m.guideGridSearch = ""
    m.guideGridOnlyMapped = true
    selectGuideGridChannels()
    epg = [m.guideGridChannels.count(), m.guideGridFallback]
    m.guideGridOnlyMapped = false
    selectGuideGridChannels()
    all = m.guideGridChannels.count()
    m.guideGridOnlyMapped = true
    m.guideGridAllChannels = [{name: "Tvg only", group: "TV", tvg_id: "c.us"}]
    selectGuideGridChannels()
    fallback = [m.guideGridChannels.count(), m.guideGridFallback]
    m.guideGridSearch = "zzz"
    selectGuideGridChannels()
    searched = [m.guideGridChannels.count(), m.guideGridFallback]
    print FormatJson({epg: epg, all: all, fallback: fallback, searched: searched})
end sub
""")
    assert result == {"epg": [3, False], "all": 5, "fallback": [1, True], "searched": [0, False]}


def test_roku_series_lists_group_episodes_by_show_and_season(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = ("groupSeriesFolders", "seriesFolder", "folderChildren", "openShowFolder", "closeShowFolder", "textOf", "isTextValue", "isTrue")
    result = brs_runner(script, names, """
sub main()
    list = [
        ep("Ted Lasso S02E01", "Ted Lasso", 2001, "u1"),
        {name: "A Movie", url: "m1", browse: {content_type: "movies"}},
        ep("Ted Lasso S01E02", "Ted Lasso", 1002, "u2"),
        ep("Ted Lasso S01E01", "Ted Lasso", 1001, "u3"),
        ep("Ted Lasso S01E01", "Ted Lasso", 1001, "u4"),
        ep("Solo S01E01", "Solo", 1001, "u5"),
        ep("Lost S01E01", "Lost", 1001, "u6"),
        ep("lost S01E02", "lost", 1002, "u7")
    ]
    grouped = groupSeriesFolders(list)
    top = []
    for each item in grouped
        top.push(item.name)
    end for
    m.folderStack = []
    m.filtered = grouped
    m.streamOffset = 0
    m.streamCursor = 3
    m.chHdr = {text: "SERIES"}
    m.countLbl = {text: "4 ch"}
    m.statusLbl = {}
    openShowFolder(grouped[0])
    seasons = []
    for each item in m.filtered
        seasons.push(item.name)
    end for
    openShowFolder(m.filtered[0])
    episodes = []
    for each item in m.filtered
        episodes.push(item.url)
    end for
    closeShowFolder()
    closeShowFolder()
    lost = []
    for each item in folderChildren(grouped[3])
        lost.push(item.url)
    end for
    print FormatJson({top: top, seasons: seasons, episodes: episodes, lost: lost, cursor: m.streamCursor, depth: m.folderStack.count(), back: m.filtered.count(), header: m.chHdr.text})
end sub

function ep(name as String, show as String, order as Integer, url as String) as Object
    return {name: name, url: url, browse: {content_type: "series", show: show, episode_order: order}}
end function

sub renderGroups()
end sub

sub renderStreams()
end sub
""")
    assert result == {
        "top": ["Ted Lasso", "A Movie", "Solo S01E01", "Lost"],
        "seasons": ["Ted Lasso - Season 1", "Ted Lasso - Season 2"],
        "episodes": ["u3", "u4", "u2"],
        "lost": ["u6", "u7"],
        "cursor": 3,
        "depth": 0,
        "back": 4,
        "header": "SERIES",
    }


def test_roku_guide_grid_reads_packaged_schedules_without_server_requests(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = ("textOf", "isTextValue", "queueGuideGridRequest", "startGuideGridRequest", "guideGridIds", "loadPackagedSchedules")
    result = brs_runner(script, names, """
sub main()
    m.guideGridSequence = 0
    m.guideGridPending = false
    m.guideGridOffset = 0
    m.guideGridStart = 100
    m.guideGridChannels = [{epg_id: "news.us", tvg_id: ""}]
    m.guideSchedules = {}
    current = {start: 90, title: "Current", description: ""}
    current["end"] = 200
    upcoming = {start: 200, title: "Next", description: ""}
    upcoming["end"] = 300
    outside = {start: 8000, title: "Outside window", description: ""}
    outside["end"] = 9000
    m.guideSchedules["news.us"] = [current, upcoming, outside]
    m.guideGridData = {}
    m.guideGridMessage = ""
    queueGuideGridRequest()
    rows = m.guideGridData["news.us"]
    first = rows[0]
    second = rows[1]
    print FormatJson({sequence: m.guideGridSequence, first: first.title, second: second.title, message: m.guideGridMessage})
end sub

sub renderGuideGrid()
end sub
""")
    assert result == {"sequence": 1, "first": "Current", "second": "Next", "message": ""}


def test_roku_guide_grid_renders_clipped_programmes_and_unmatched_channels(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = ("isTextValue", "textOf", "guideGridProgrammes", "renderGuideGrid")
    result = brs_runner(script, names, """
sub main()
    m.guideGridVisible = true
    m.guideGridChannels = [
        {name: "News", group: "TV", epg_id: "news.us"},
        {name: "Unknown", group: "TV"}
    ]
    m.guideGridData = {"news.us": [
        {start: 9000, end: 11200, title: "First"},
        {start: 11800, end: 19000, title: "Second"}
    ]}
    m.guideGridOffset = 0
    m.guideGridIndex = 0
    m.guideGridSlot = 1
    m.guideGridStart = 10000
    m.guideGridOnlyMapped = false
    m.guideGridSearch = ""
    m.guideGridMessage = ""
    m.guideGridSummary = {}
    m.guideGridDetails = {}
    m.guideGridBody = {children: [], getChildCount: childCount, removeChildIndex: removeChild, createChild: createRectangle}
    m.cText = "text"
    m.cSub = "sub"
    m.cBlue = "blue"
    m.cTile = "tile"
    m.cSel = "selected"
    m.cSelText = "selectedtext"
    m.cCard = "card"
    renderGuideGrid()
    print FormatJson({children: m.guideGridBody.children, summary: m.guideGridSummary.text, detail: m.guideGridDetails.text})
end sub

function childCount() as Integer
    return m.children.count()
end function

sub removeChild(index as Integer)
    m.children.delete(index)
end sub

function createRectangle(nodeType as String) as Object
    child = {}
    m.children.push(child)
    return child
end function

function pageLabel(parent as Object, x as Integer, y as Integer, w as Integer, h as Integer, text as String, font as String, color as String) as Object
    child = {text: text, translation: [x, y], width: w, height: h, color: color}
    parent.children.push(child)
    return child
end function

function guideGridTime(seconds as Integer) as String
    return stri(seconds).trim()
end function

function guideGridDay(seconds as Integer) as String
    return "Day"
end function
""")
    blocks = [item for item in result["children"] if item.get("height") == 50]
    assert [(item["translation"], item["width"], item["color"]) for item in blocks] == [
        ([348, 174], 138, "card"),
        ([558, 174], 628, "selected"),
    ]
    assert any(item.get("text") == "No listings" for item in result["children"])
    assert next(item for item in result["children"] if item.get("text") == "Second")["color"] == "selectedtext"
    assert "Channels 1-2 of 2" in result["summary"]
    assert "Second" in result["detail"]


def test_roku_guide_time_uses_device_local_time(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    result = brs_runner(script, ("guideGridTime", "guideGridDay"), """
sub main()
    print FormatJson({label: guideGridTime(1700000000), day: guideGridDay(1700000000)})
end sub
""")
    local = datetime.fromtimestamp(1700000000)
    assert result["label"] == local.strftime("%I:%M %p").lstrip("0")
    assert result["day"] == f"{local:%a %b} {local.day}"


def test_roku_guide_tab_opens_and_intercepts_remote_keys(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    result = brs_runner(script, ("onKeyEvent", "activateTab"), """
sub main()
    m.tabs = ["Home", "Guide"]
    m.tabIdx = 1
    m.focusSide = "tabs"
    m.opened = false
    m.guideGridVisible = false
    m.tmdbDetailsVisible = false
    m.helpVisible = false
    m.aboutVisible = false
    m.webToolsVisible = false
    onKeyEvent("OK", true)
    m.guideGridVisible = true
    onKeyEvent("down", true)
    print FormatJson({opened: m.opened, key: m.guideKey})
end sub

sub renderTabs()
end sub

sub renderGroups()
end sub

sub openGuideGrid()
    m.opened = true
end sub

function handleGuideGridKey(key as String) as Boolean
    m.guideKey = key
    return true
end function
""")
    assert result == {"opened": True, "key": "down"}


def test_roku_quick_tabs_reached_from_top_and_open_favorites(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = ("onKeyEvent", "focusTabs", "activateTab")
    result = brs_runner(script, names, """
sub main()
    m.helpVisible = false
    m.aboutVisible = false
    m.webToolsVisible = false
    m.miniPlayerActive = false
    m.browseMode = "root"
    m.tabs = ["Home", "Live TV", "Movies", "Series", "Favorites", "Search", "Playlists", "Settings", "Help"]
    m.tabIdx = 0
    m.groups = ["About Me", "Favorites"]
    m.groupIdx = 0
    m.focusSide = "group"
    m.filtered = []
    m.streamOffset = 0
    m.streamCursor = 0
    m.statusLbl = {text: "", color: ""}
    m.selected = ""
    steps = []
    onKeyEvent("up", true)
    steps.push(m.focusSide)
    onKeyEvent("left", true)
    steps.push(m.tabs[m.tabIdx])
    for i = 1 to 4
        onKeyEvent("left", true)
    end for
    steps.push(m.tabs[m.tabIdx])
    onKeyEvent("OK", true)
    steps.push(m.selected)
    steps.push(m.focusSide)
    print FormatJson(steps)
end sub

sub selectGroup(name as String)
    m.selected = name
    m.filtered = [{name: "Saved"}]
end sub

sub renderTabs()
end sub

sub renderGroups()
end sub

sub renderStreams()
end sub
""")
    # Up from the first category opens the tabs; Left wraps from Home to Help; OK on Favorites jumps to its titles.
    assert result == ["tabs", "Help", "Favorites", "Favorites", "stream"]


def test_roku_background_setting_overrides_studio_and_pages_fit_the_dialog(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = ("backgroundChoices", "currentBackground", "backgroundMenuPage")
    result = brs_runner(script, names, """
sub main()
    m.store = {}
    m.settingsSection = {Read: storeRead}
    m.studioBackground = "aurora"
    studio = currentBackground()
    m.store.background = "geometric"
    saved = currentBackground()
    m.store.background = "lava"
    m.studioBackground = "lava"
    fallback = currentBackground()
    m.store.background = "plain"
    pages = [backgroundMenuPage(0), backgroundMenuPage(1)]
    print FormatJson({studio: studio, saved: saved, fallback: fallback, pages: pages})
end sub

function storeRead(key as String) as String
    value = GetGlobalAA().store[key]
    if value = invalid then return ""
    return value
end function
""")
    assert (result["studio"], result["saved"], result["fallback"]) == ("aurora", "geometric", "starfield")
    first, second = result["pages"]
    assert first["title"] == "Background (1/2)"
    assert first["buttons"] == ["Starfield", "Nebula", "Aurora", "Deep ocean", "Sunset", "More backgrounds >", "< Back"]
    assert second["buttons"] == ["Carbon mesh", "Cinema curtain", "Geometric", "Plain  (current)", "< Back"]
    assert first["ids"] + second["ids"] == [
        "starfield", "nebula", "aurora", "ocean", "sunset", "carbon", "curtain", "geometric", "plain",
    ]


def test_roku_intro_animation_tracks_are_valid_for_roku_interpolators(brs_runner):
    intro_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IntroSplash.xml"
    script = ElementTree.parse(intro_path).getroot().find("script").text
    names = ("buildIntroAnimation", "addTrack", "addSteps", "jitter")
    tracks = brs_runner(script, names, """
sub main()
    m.length = 4.2
    m.logoX = 490
    m.logoY = 196
    m.bandCount = 7
    m.top = {createChild: stubCreate, children: []}
    buildIntroAnimation()
    result = []
    for each track in m.anim.children
        result.push({kind: track.kind, target: track.fieldToInterp, key: track.key, count: track.keyValue.count()})
    end for
    print FormatJson(result)
end sub

function stubCreate(kind as String) as Object
    node = {kind: kind, createChild: stubCreate, observeField: stubObserve, children: []}
    m.children.push(node)
    return node
end function

sub stubObserve(field as String, handler as String)
end sub
""")
    node_ids = set(re.findall(r'\.id = "(intro\w+)"', script)) | set(re.findall(r'"(intro\w+)", "pkg:', script))
    node_ids |= {f"introBand{index}" for index in range(7)}
    targets = {track["target"] for track in tracks}
    assert {"introRoot.opacity", "introLogo.scale", "introBand0.translation", "introBand6.translation"} <= targets
    for track in tracks:
        node, field = track["target"].split(".")
        assert node in node_ids, track["target"]
        assert len(track["key"]) == track["count"] >= 2, track["target"]
        assert track["key"][0] == 0 and track["key"][-1] <= 1, track["target"]
        assert track["key"] == sorted(track["key"]), track["target"]


def test_roku_voice_runs_whole_word_command_when_mic_released(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    result = brs_runner(script, ("onVoiceDictation", "isTextValue"), """
sub main()
    m.scene = {dialog: {text: "Play The Matrix"}}
    m.top = {getScene: getSceneStub}
    m.ran = ""
    onVoiceDictation({GetData: dictatingStub})
    still = m.ran
    m.dictating = false
    onVoiceDictation({GetData: dictatingStub})
    print FormatJson({while_talking: still, after: m.ran, closed: m.scene.dialog = invalid})
end sub

function getSceneStub() as Object
    return GetGlobalAA().scene
end function

function dictatingStub() as Boolean
    if GetGlobalAA().dictating = invalid then return true
    return GetGlobalAA().dictating
end function

sub runVoiceCommand(spoken as String)
    m.ran = spoken
end sub
""")
    assert result == {"while_talking": "", "after": "Play The Matrix", "closed": True}


def test_roku_menu_tab_drops_down_and_runs_voice(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = ("onKeyEvent", "activateTab", "focusTabs", "openDropMenu", "closeDropMenu", "handleDropMenuKey", "dropMenuItems", "runMenuChoice")
    result = brs_runner(script, names, """
sub main()
    m.top = {previewChannel: invalid}
    m.helpVisible = false
    m.aboutVisible = false
    m.webToolsVisible = false
    m.miniPlayerActive = false
    m.viewMode = "list"
    m.tabs = ["Home", "Search", "Menu"]
    m.tabIdx = 2
    m.focusSide = "tabs"
    m.filtered = [{name: "A"}]
    m.statusLbl = {text: "", color: ""}
    m.opened = ""
    steps = []
    onKeyEvent("down", true)
    steps.push(m.dropMenu.items[m.dropMenu.idx])
    onKeyEvent("up", true)
    steps.push(m.dropMenu.items[m.dropMenu.idx])
    onKeyEvent("down", true)
    onKeyEvent("OK", true)
    steps.push(m.opened)
    steps.push(m.focusSide)
    steps.push(m.dropMenu = invalid)
    m.focusSide = "tabs"
    onKeyEvent("down", true)
    onKeyEvent("back", true)
    steps.push(m.focusSide)
    steps.push(m.dropMenu = invalid)
    m.focusSide = "tabs"
    onKeyEvent("OK", true)
    onKeyEvent("down", true)
    steps.push(m.dropMenu.items[m.dropMenu.idx])
    onKeyEvent("OK", true)
    steps.push(m.opened)
    print FormatJson(steps)
end sub

sub renderDropMenu()
end sub

sub renderTabs()
end sub

sub renderGroups()
end sub

sub renderStreams()
end sub

sub openVoiceDialog()
    m.opened = "voice"
end sub

sub openLetterJump()
    m.opened = "letters"
end sub
""")
    # DOWN on Menu opens the list, UP wraps to the last item, OK runs the choice and returns to the titles.
    # OK on Menu also opens it; one DOWN reaches the A-Z letter jump.
    assert result == [
        "Voice command", "All controls", "voice", "stream", True, "tabs", True,
        "Jump to letter (A-Z)", "letters",
    ]


def test_roku_theme_falls_back_to_azure_for_unknown_names(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    result = brs_runner(script, ("applyThemeColors",), """
sub main()
    applyThemeColors("High contrast")
    contrast = {name: m.themeName, sel: m.cSel, selText: m.cSelText}
    applyThemeColors("Retro Neon")
    print FormatJson({contrast: contrast, fallback: m.themeName, accent: m.cBlue, bg: m.cBg})
end sub
""")
    assert result == {
        "contrast": {"name": "High contrast", "sel": "0xFFD400FF", "selText": "0x000000FF"},
        "fallback": "Azure", "accent": "0x4FC3F7FF", "bg": "0x0A0F18FF",
    }


def test_roku_slots_pin_unpin_cap_at_eight_and_persist(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = ("toggleSlot", "findSlot", "saveSlots", "loadSlots", "slotSnapshot", "useDefaultPlayback")
    result = brs_runner(script, names, """
sub main()
    m.top = {}
    m.slotSection = {store: {}, Read: storeRead, Write: storeWrite, Flush: storeFlush}
    m.statusLbl = {text: "", color: ""}
    m.cGreen = "green"
    m.cRed = "red"
    m.cSub = "sub"
    m.maxSlots = 8
    m.useDefaultPlayback = false
    m.browseMode = "root"
    m.groups = ["All Channels"]
    m.groupIdx = 0
    loadSlots()
    m.filtered = []
    for i = 0 to 9
        m.filtered.push({name: "Title " + stri(i).trim(), url: "http://tv.example/" + stri(i).trim(), group: "News", stream_format: "hls", logo: "", tvg_id: "", http_headers: {}})
    end for
    m.streamOffset = 0
    for i = 0 to 8
        m.streamCursor = i
        toggleSlot()
    end for
    fullMessage = m.statusLbl.text
    afterFill = m.slots.count()
    m.streamCursor = 2
    toggleSlot()
    unpinMessage = m.statusLbl.text
    stored = m.slotSection.store.slots
    loadSlots()
    urls = []
    for each slot in m.top.slots
        urls.push(slot.url)
    end for
    print FormatJson({afterFill: afterFill, full: Instr(1, fullMessage, "All 8 slots are full") > 0, unpinned: Instr(1, unpinMessage, "slot 3") > 0, urls: urls, keepsHeaders: Instr(1, stored, "http_headers") > 0, cursor: m.streamCursor})
end sub

function storeRead(key as String) as Dynamic
    return m.store[key]
end function

function storeWrite(key as String, value as String) as Boolean
    m.store[key] = value
    return true
end function

function storeFlush() as Boolean
    return true
end function

sub renderGroups()
end sub

sub renderStreams()
end sub
""")
    assert result == {
        "afterFill": 8,
        "full": True,
        "unpinned": True,
        "urls": [f"http://tv.example/{i}" for i in (0, 1, 3, 4, 5, 6, 7)],
        "keepsHeaders": False,
        "cursor": 2,
    }


@pytest.mark.parametrize(
    "slot_count,current,keys,expected_starts,expected_bar",
    [
        (3, "1", ["down", "down", "up"], ["2", "0", "2"], [2, 0, 2]),
        (3, "9", ["down"], ["0"], [0]),
        (3, "9", ["up"], ["2"], [2]),
        (1, "0", ["down"], [], [0]),
        (0, "0", ["down"], [], []),
    ],
)
def test_roku_player_up_down_cycles_multiview_slots(brs_runner, slot_count, current, keys, expected_starts, expected_bar):
    script = (Path(__file__).resolve().parents[1] / "roku" / "components" / "MainScene.brs").read_text(encoding="utf-8")
    names = ("onKeyEvent", "upNextVisible", "slotIndexFor", "stepSlot", "currentSlots", "switchSlot")
    result = brs_runner(script, names, f"""
sub main()
    slots = []
    for i = 0 to {slot_count} - 1
        slots.push({{name: "Slot " + stri(i).trim(), url: "http://tv.example/" + stri(i).trim()}})
    end for
    m.iptvPanel = {{slots: slots}}
    m.player = {{visible: true, state: "playing"}}
    m.playerMini = false
    m.currentChannel = {{name: "Now", url: "http://tv.example/{current}"}}
    m.starts = []
    m.bars = []
    m.status = ""
    for each key in {json.dumps(keys)}
        if not onKeyEvent(key, true) then stop
    end for
    print FormatJson({{starts: m.starts, bars: m.bars, status: Instr(1, m.status, "No Multi-View slots") > 0}})
end sub

sub startChannel(channel as Object)
    m.starts.push(Right(channel.url, 1))
    m.currentChannel = channel
end sub

sub showSlotBar(active as Integer)
    m.bars.push(active)
end sub

sub showPlayerStatus(message as String)
    m.status = message
end sub
""")
    assert result == {"starts": expected_starts, "bars": expected_bar, "status": slot_count == 0}


def test_roku_up_next_picks_following_episode_of_the_same_show(brs_runner):
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    script = ElementTree.parse(panel_path).getroot().find("script").text
    names = ("upNextEpisode", "playUpNext", "sortedEpisodes", "textOf", "isTextValue")
    result = brs_runner(script, names, """
sub main()
    e1 = {name: "Show S01E01", url: "http://tv.example/1", browse: {show: "Show", episode_order: 101}}
    e2 = {name: "Show S01E02", url: "http://tv.example/2", browse: {show: "Show", episode_order: 102}}
    e3 = {name: "Show S02E01", url: "http://tv.example/3", browse: {show: "Show", episode_order: 201}}
    m.showsSorted = {}
    m.browseGroups = {shows: {Show: [e3, e1, e2]}}
    m.started = []
    m.nowPlayingStream = e2
    nextUp = upNextEpisode({url: "http://tv.example/2"})
    played = playUpNext(invalid)
    m.nowPlayingStream = e3
    last = upNextEpisode({url: "http://tv.example/3"})
    m.nowPlayingStream = e1
    otherUrl = upNextEpisode({url: "http://tv.example/remote"})
    m.nowPlayingStream = {name: "Movie", url: "http://tv.example/m", browse: {}}
    movie = upNextEpisode({url: "http://tv.example/m"})
    print FormatJson({next: nextUp.name, played: played, started: m.started, last: last.count(), other: otherUrl.count(), movie: movie.count(), again: playUpNext(invalid)})
end sub

sub startPlayback(stream as Object, position as Integer)
    m.started.push(stream.url)
end sub
""")
    assert result == {"next": "Show S02E01", "played": True, "started": ["http://tv.example/3"],
                      "last": 0, "other": 0, "movie": 0, "again": False}


@pytest.mark.parametrize(
    "has_next,ticks,key,expected",
    [
        (True, 3, "", {"visible": True, "hint": "Starting in 7s", "played": 0, "closed": 0}),
        (True, 10, "", {"visible": False, "hint": "Starting in 1s", "played": 1, "closed": 0}),
        (True, 0, "OK", {"visible": False, "hint": "Starting in 10s", "played": 1, "closed": 0}),
        (True, 0, "back", {"visible": False, "hint": "Starting in 10s", "played": 0, "closed": 1}),
        (False, 0, "", {"visible": False, "hint": "", "played": 0, "closed": 0}),
    ],
)
def test_roku_finished_episode_counts_down_to_up_next(brs_runner, has_next, ticks, key, expected):
    script = (Path(__file__).resolve().parents[1] / "roku" / "components" / "MainScene.brs").read_text(encoding="utf-8")
    names = ("onKeyEvent", "upNextVisible", "showUpNext", "renderUpNext", "onUpNextTick", "playUpNext", "hideUpNext")
    result = brs_runner(script, names, f"""
sub main()
    m.iptvPanel = {{callFunc: panelCall, hasNext: {"true" if has_next else "false"}, played: 0}}
    m.closed = 0
    m.player = {{visible: true, state: "finished", setFocus: noop}}
    m.playerMini = false
    m.currentChannel = {{name: "Show S01E01", url: "http://tv.example/1"}}
    m.upNextBackground = {{visible: false}}
    m.upNextTitle = {{text: ""}}
    m.upNextHint = {{text: ""}}
    m.upNextTimer = {{control: ""}}
    showUpNext()
    for i = 1 to {ticks}
        onUpNextTick()
    end for
    if "{key}" <> "" then onKeyEvent("{key}", true)
    print FormatJson({{visible: m.upNextBackground.visible, hint: Left(m.upNextHint.text, 14), played: m.iptvPanel.played, closed: m.closed}})
end sub

function panelCall(name as String, params as Dynamic) as Dynamic
    if name = "upNextEpisode"
        if m.hasNext then return {{name: "Show S01E02"}}
        return {{}}
    end if
    if name = "playUpNext" then m.played = m.played + 1
    return invalid
end function

function noop(value as Dynamic) as Dynamic
    return invalid
end function

sub closePlayer()
    hideUpNext()
    m.closed = m.closed + 1
end sub
""")
    expected_hint = expected["hint"][:14]
    assert result == {**expected, "hint": expected_hint}


def test_roku_send_to_tv_deep_link_accepts_only_web_stream_urls(brs_runner):
    script = (Path(__file__).resolve().parents[1] / "roku" / "source" / "main.brs").read_text(encoding="utf-8")
    result = brs_runner(script, ("remoteChannelFromParams", "isTextValue"), """
sub main()
    cases = [
        {contentId: " https://tv.example/live/a.m3u8 ", title: "News", format: "HLS", mediaType: "live"},
        {contentId: "http://tv.example/movie/1.mkv", format: "flash"},
        {contentId: "javascript:alert(1)"},
        {contentId: "file:///etc/passwd"},
        {title: "missing url"},
        invalid,
    ]
    results = []
    for each params in cases
        channel = remoteChannelFromParams(params)
        if channel = invalid
            results.push(invalid)
        else
            results.push({name: channel.name, url: channel.url, format: channel.stream_format})
        end if
    end for
    print FormatJson(results)
end sub
""")
    assert result == [
        {"name": "News", "url": "https://tv.example/live/a.m3u8", "format": "hls"},
        {"name": "Sent from MasterChief", "url": "http://tv.example/movie/1.mkv", "format": ""},
        None, None, None, None,
    ]


def _panel_script():
    panel_path = Path(__file__).resolve().parents[1] / "roku" / "components" / "IPTVPanel.xml"
    return ElementTree.parse(panel_path).getroot().find("script").text


def test_roku_sorting_copies_lists_and_orders_episodes(brs_runner):
    names = ("sortedChannels", "sortedEpisodes", "isTextValue")
    result = brs_runner(_panel_script(), names, """
sub main()
    source = [
        {name: "beta", browse: {year: "2001", imdb: {rating: 6.5}}},
        {name: "Alpha", browse: {year: "2019"}},
        {name: "gamma", browse: {year: "", imdb: {rating: 8.1}}},
    ]
    m.sortCache = {}
    m.sortCacheKeys = []
    out = {}
    for each mode in ["az", "rating", "newest"]
        m.sortMode = mode
        names = []
        for each ch in sortedChannels(source, "titles|" + mode)
            names.push(ch.name)
        end for
        out[mode] = names
    end for
    m.sortMode = "az"
    out.cached = sortedChannels(source, "titles|az")[0].name
    out["sourceFirst"] = source[0].name
    for i = 1 to 5
        sortedChannels(source, "extra" + stri(i).trim())
    end for
    out["cacheSize"] = m.sortCacheKeys.count()
    out.evicted = not m.sortCache.DoesExist("az|titles|az")
    m.sortMode = "default"
    out["defaultSame"] = sortedChannels(source, "x")[0].name
    m.showsSorted = {}
    m.browseGroups = {shows: {Lost: [
        {name: "Lost S02 E01", browse: {episode_order: 2001}},
        {name: "Lost S01 E10", browse: {episode_order: 1010}},
        {name: "Lost S01 E02", browse: {episode_order: 1002}},
    ]}}
    episodes = []
    for each ep in sortedEpisodes("Lost")
        episodes.push(ep.name)
    end for
    out.episodes = episodes
    out.missing = sortedEpisodes("Nope").count()
    print FormatJson(out)
end sub
""")
    assert result == {
        "az": ["Alpha", "beta", "gamma"],
        "rating": ["gamma", "beta", "Alpha"],
        "newest": ["Alpha", "beta", "gamma"],
        "cached": "Alpha",
        "sourceFirst": "beta",
        "cacheSize": 4,
        "evicted": True,
        "defaultSame": "beta",
        "episodes": ["Lost S01 E02", "Lost S01 E10", "Lost S02 E01"],
        "missing": 0,
    }


def test_roku_continue_watching_dedupes_caps_and_resumes(brs_runner):
    names = ("recordRecent", "findRecent", "saveRecents", "canResume", "formatClock", "slotSnapshot", "useDefaultPlayback", "isTextValue")
    result = brs_runner(_panel_script(), names, """
sub main()
    m.top = {}
    m.useDefaultPlayback = false
    m.recentSection = invalid
    m.recents = []
    m.maxRecents = 3
    for i = 0 to 4
        recordRecent({name: "Movie " + stri(i).trim(), url: "http://tv.example/" + stri(i).trim(), browse: {content_type: "movie"}}, i * 100)
    end for
    m.recents[1].duration = 900
    recordRecent({name: "Movie 3", url: "http://tv.example/3", browse: {content_type: "movie"}}, 420)
    urls = []
    for each item in m.recents
        urls.push(item.url)
    end for
    first = m.recents[0]
    print FormatJson({
        urls: urls,
        position: first.position,
        duration: first.duration,
        kind: first.kind,
        resume: canResume(first),
        live: canResume({kind: "live", position: 600}),
        early: canResume({kind: "movie", position: 10}),
        nearEnd: canResume({kind: "movie", position: 890, duration: 900}),
        clocks: [formatClock(5), formatClock(754), formatClock(3725), formatClock(invalid)],
    })
end sub
""")
    assert result == {
        "urls": ["http://tv.example/3", "http://tv.example/4", "http://tv.example/2"],
        "position": 420,
        "duration": 900,
        "kind": "movie",
        "resume": True,
        "live": False,
        "early": False,
        "nearEnd": False,
        "clocks": ["0:05", "12:34", "1:02:05", "0:00"],
    }


def test_roku_voice_commands_normalize_and_split_prefixes(brs_runner):
    names = ("normalizeCommand", "commandRest", "letterKey", "isTextValue")
    result = brs_runner(_panel_script(), names, """
sub main()
    text = normalizeCommand("  Play   The Office!! ")
    print FormatJson({
        text: text,
        play: commandRest(text, ["play", "watch"]),
        bare: commandRest("search", ["search", "find"]),
        none: commandRest("playlist", ["play"]),
        letters: [letterKey("zoo"), letterKey("9 Lives"), letterKey(""), letterKey(invalid)],
    })
end sub
""")
    assert result == {
        "text": "play the office",
        "play": "the office",
        "bare": "",
        "none": None,
        "letters": ["Z", "#", "#", "#"],
    }


def test_load_latest_saved_playlist_skips_empty_or_invalid_builds(tmp_path):
    older_data = tmp_path / "older" / "data"
    newer_data = tmp_path / "newer" / "data"
    older_data.mkdir(parents=True)
    newer_data.mkdir(parents=True)
    older_data.joinpath("channels.json").write_text(
        json.dumps([{"title": "Saved Channel", "url": "https://streams.example/live.m3u8"}])
    )
    newer_data.joinpath("channels.json").write_text("[]")

    loaded = load_latest_saved_playlist(tmp_path)

    assert len(loaded) == 1
    assert loaded[0]["title"] == "Saved Channel"


def test_load_latest_saved_playlist_accepts_shard_indices_above_four_digits(tmp_path):
    data_dir = tmp_path / "large-build" / "data"
    data_dir.mkdir(parents=True)
    data_dir.joinpath("channels_index.json").write_text(json.dumps({
        "shards": ["channels_10000.json"], "count": 1,
    }))
    data_dir.joinpath("channels_10000.json").write_text(json.dumps([
        {"title": "Late shard", "url": "https://streams.example/late.m3u8"},
    ]))
    assert load_latest_saved_playlist(tmp_path)[0]["title"] == "Late shard"


def test_build_roku_project_rejects_empty_playlists(tmp_path):
    with pytest.raises(ValueError, match="at least one playable playlist channel"):
        build_roku_project(
            tmp_path / "empty-build",
            {
                "channel_name": "MasterChief TV",
                "bundle_id": "com.masterchief.tv",
                "theme": "dark",
            },
            [],
        )


@pytest.mark.parametrize(
    "render_url",
    [
        "http://masterchief.example",
        "https://user:password@masterchief.example",
        "https://masterchief.example/?token=secret",
    ],
)
def test_build_roku_project_rejects_unsafe_render_urls(tmp_path, render_url):
    with pytest.raises(ValueError, match="HTTPS base URL"):
        build_roku_project(
            tmp_path / "invalid-build",
            {
                "channel_name": "MasterChief TV",
                "bundle_id": "com.masterchief.tv",
                "theme": "dark",
                "render_url": render_url,
            },
            [],
        )


@pytest.mark.parametrize(
    ("web_app_url", "link_base_url", "expected_base"),
    [
        ("", "http://10.0.0.160:8080", "http://10.0.0.160:8080"),
        ("http://192.168.1.20:8080", "http://10.0.0.160:8080", "http://192.168.1.20:8080"),
        ("", "", ""),
    ],
)
def test_build_roku_project_adds_qr_codes_for_web_tool_links(tmp_path, web_app_url, link_base_url, expected_base):
    project = tmp_path / "qr-build"
    archive = build_roku_project(
        project,
        {
            "channel_name": "MasterChief TV",
            "bundle_id": "com.masterchief.tv",
            "theme": "dark",
            "web_app_url": web_app_url,
            "link_base_url": link_base_url,
        },
        [{"title": "News", "url": "https://streams.example/news.m3u8"}],
    )

    config = json.loads((project / "data" / "app_config.json").read_text(encoding="utf-8"))
    # The LAN fallback only feeds the QR codes; it must not turn on the web-app features.
    assert config["web_app_url"] == web_app_url
    links = config["web_links"]
    assert links[0]["name"] == "MasterChief Home"
    with zipfile.ZipFile(archive) as package:
        names = set(package.namelist())
        for index, link in enumerate(links):
            if expected_base:
                assert link["url"] == expected_base + link["path"]
                assert link["qr"] == f"pkg:/images/qr_{index}.png"
                with Image.open(BytesIO(package.read(f"images/qr_{index}.png"))) as code:
                    assert code.width == code.height >= 200
            else:
                assert link["url"] == link["qr"] == ""
                assert f"images/qr_{index}.png" not in names


def test_build_roku_project_records_build_id_without_subscription_link(tmp_path):
    base = {"channel_name": "MasterChief TV", "bundle_id": "com.masterchief.tv", "theme": "dark"}
    entries = [{"title": "News", "url": "https://streams.example/news.m3u8"}]
    build_roku_project(tmp_path / "a", {**base, "account_api_url": "http://10.0.0.160:8080/api/roku/account/tok/", "build_id": "20260102.030405"}, entries)
    build_roku_project(tmp_path / "b", base, entries)

    config = json.loads((tmp_path / "a" / "data" / "app_config.json").read_text(encoding="utf-8"))
    assert config["account_api_url"] == ""
    assert config["build_id"] == "20260102.030405" and config["app_version"] == ROKU_APP_VERSION
    assert re.fullmatch(r"\d{8}\.\d{6}", json.loads((tmp_path / "b" / "data" / "app_config.json").read_text(encoding="utf-8"))["build_id"])
    for bad in ({"build_id": "latest"},):
        with pytest.raises(ValueError):
            build_roku_project(tmp_path / "c", {**base, **bad}, entries)


@pytest.mark.parametrize(
    "web_app_url",
    [
        "ftp://masterchief.example",
        "http://localhost:8080",
        "https://masterchief.example/web_ide",
        "https://user:password@masterchief.example",
        "https://masterchief.example/?token=secret",
    ],
)
def test_build_roku_project_rejects_unreachable_or_non_base_web_app_urls(
    tmp_path, web_app_url
):
    with pytest.raises(ValueError, match="Web app URL must be an HTTP"):
        build_roku_project(
            tmp_path / "invalid-build",
            {
                "channel_name": "MasterChief TV",
                "bundle_id": "com.masterchief.tv",
                "theme": "dark",
                "web_app_url": web_app_url,
            },
            [],
        )
