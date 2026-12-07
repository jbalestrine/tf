import hashlib
import io
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from flask import Flask
from flask_login import LoginManager

import blueprints.roku_routes as roku_routes
from blueprints.roku_routes import roku_bp


def create_app(with_login_manager=False):
    app = Flask(__name__)
    app.config["TESTING"] = True
    if with_login_manager:
        login_manager = LoginManager()
        login_manager.user_loader(lambda user_id: None)
        login_manager.init_app(app)
    app.register_blueprint(roku_bp)
    return app


def test_roku_admin_route_fails_closed_without_rbac_initialization():
    response = create_app().test_client().get("/api/roku/settings")

    assert response.status_code == 503
    assert response.get_json()["ok"] is False
    assert create_app().test_client().get("/api/roku/guide/preview").status_code == 503


def test_roku_admin_route_requires_authenticated_session():
    response = create_app(with_login_manager=True).test_client().get("/api/roku/settings")

    assert response.status_code == 401
    assert response.get_json()["ok"] is False


@pytest.mark.parametrize("password, expected_status", [("correct password", 200), ("wrong password", 502)])
def test_roku_deploy_uses_digest_and_sends_install_command(tmp_path, monkeypatch, password, expected_status):
    app = create_app()
    app.root_path = str(tmp_path)
    package_dir = tmp_path / "data" / "roku_builds" / "test-app"
    package_dir.mkdir(parents=True)
    (package_dir / "test-app.zip").write_bytes(b"test package")
    monkeypatch.setattr(roku_routes, "_admin_response", lambda: None)
    monkeypatch.setattr(roku_routes, "get_roku_settings", lambda: {"enabled": True})
    sent = []

    def send(adapter, request, **kwargs):
        sent.append(request)
        authorization = request.headers.get("Authorization", "")
        fields = requests.utils.parse_dict_header(authorization.removeprefix("Digest "))

        def digest(value):
            return hashlib.md5(value.encode()).hexdigest()
        ha1 = digest("rokudev:roku:correct password")
        ha2 = digest("POST:/plugin_install")
        expected = digest(f'{ha1}:nonce:{fields.get("nc")}:{fields.get("cnonce")}:auth:{ha2}')
        authenticated = (
            authorization.startswith("Digest ")
            and fields.get("username") == "rokudev"
            and fields.get("response") == expected
        )
        response = requests.Response()
        response.status_code = 200 if authenticated else 401
        response.headers["WWW-Authenticate"] = 'Digest realm="roku", nonce="nonce", qop="auth"'
        response._content = b""
        response._content_consumed = True
        response.request = request
        response.connection = adapter
        return response

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    response = app.test_client().post("/api/roku/deploy", json={
        "slug": "test-app", "device": "192.168.1.25", "password": password,
    })

    assert response.status_code == expected_status
    assert len(sent) == 2
    assert b'name="mysubmit"\r\n\r\nInstall' in sent[-1].body
    assert b'name="archive"; filename="test-app.zip"' in sent[-1].body
    assert b"test package" in sent[-1].body


def fake_response(request, status=200, body=b"", headers=None):
    response = requests.Response()
    response.status_code = status
    response.headers.update(headers or {})
    response.raw = io.BytesIO(body)
    response.request = request
    response.url = request.url
    return response


def admin_app(tmp_path, monkeypatch):
    app = create_app()
    app.root_path = str(tmp_path)
    app.secret_key = "test-secret"
    monkeypatch.setattr(roku_routes, "_admin_response", lambda: None)
    monkeypatch.setattr(roku_routes, "get_roku_settings", lambda: {"enabled": True})
    return app


@pytest.mark.parametrize("active_app, expected_path, expected_mode", [
    ('<active-app><app id="dev" type="appl" version="1.0.4">MasterChief</app></active-app>', "/input", "input"),
    ('<active-app><app>Roku</app></active-app>', "/launch/dev", "launch"),
])
def test_roku_send_to_tv_uses_input_when_app_is_running(tmp_path, monkeypatch, active_app, expected_path, expected_mode):
    app = admin_app(tmp_path, monkeypatch)
    sent = []

    def send(adapter, request, **kwargs):
        sent.append(request)
        body = active_app.encode() if request.method == "GET" else b""
        return fake_response(request, 200, body)

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    response = app.test_client().post("/api/roku/send-to-tv", json={
        "device": "192.168.1.25", "url": "http://tv.example/live/u/p/1.m3u8?x=1&y=2",
        "title": "News  Now", "stream_format": "hls",
    })

    assert response.status_code == 200
    assert response.get_json()["mode"] == expected_mode
    assert [request.method for request in sent] == ["GET", "POST"]
    target = urlsplit(sent[1].url)
    assert (target.netloc, target.path) == ("192.168.1.25:8060", expected_path)
    assert parse_qs(target.query) == {
        "contentId": ["http://tv.example/live/u/p/1.m3u8?x=1&y=2"],
        "mediaType": ["live"], "title": ["News Now"], "format": ["hls"],
    }


@pytest.mark.parametrize("payload, status, ecp_status, message", [
    ({"device": "8.8.8.8", "url": "http://tv.example/1.ts"}, 400, None, "private IPv4"),
    ({"device": "192.168.1.25", "url": "file:///etc/passwd"}, 400, None, "http://"),
    ({"device": "192.168.1.25", "url": "http://tv.example/1.ts"}, 502, 403, "Control by mobile apps"),
    ({"device": "192.168.1.25", "url": "http://tv.example/1.ts"}, 502, 404, "not installed"),
])
def test_roku_send_to_tv_rejects_bad_input_and_explains_roku_errors(tmp_path, monkeypatch, payload, status, ecp_status, message):
    app = admin_app(tmp_path, monkeypatch)
    sent = []

    def send(adapter, request, **kwargs):
        sent.append(request)
        return fake_response(request, 200 if request.method == "GET" else ecp_status, b"<active-app/>")

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    response = app.test_client().post("/api/roku/send-to-tv", json=payload)

    assert response.status_code == status
    assert message in response.get_json()["error"]
    assert bool(sent) == (ecp_status is not None)


def test_roku_multiview_channels_searches_saved_playlist_and_signs_links(tmp_path, monkeypatch):
    app = admin_app(tmp_path, monkeypatch)
    monkeypatch.setattr(roku_routes, "_MULTIVIEW_CACHE", {"key": None, "entries": []})
    monkeypatch.setattr(roku_routes, "load_latest_saved_playlist", lambda root: [
        {"title": "CNN HD", "group": "US News", "url": "http://tv.example/live/u/p/1.m3u8", "stream_format": "hls"},
        {"title": "Bloomberg", "group": "US News", "url": "http://tv.example/live/u/p/2.m3u8", "http_headers": {"Referer": "http://tv.example/"}},
        {"title": "Local file", "group": "US News", "url": "file:///tmp/a.ts"},
        {"title": "Movie", "group": "Action", "url": "http://tv.example/movie/u/p/3.mkv"},
    ])
    client = app.test_client()

    body = client.get("/api/roku/multiview/channels?q=us%20news").get_json()
    exact = client.get("/api/roku/multiview/channels?url=http://tv.example/movie/u/p/3.mkv").get_json()

    assert [channel["title"] for channel in body["channels"]] == ["CNN HD", "Bloomberg"]
    assert body["matched"] == 2 and body["total"] == 4
    assert body["channels"][1]["has_headers"] is True
    proxy = parse_qs(urlsplit(body["channels"][1]["proxy_url"]).query)
    assert proxy["u"] == ["http://tv.example/live/u/p/2.m3u8"] and proxy["h"] and proxy["s"]
    assert [channel["title"] for channel in exact["channels"]] == ["Movie"]


def test_roku_multiview_proxy_requires_signature_and_rewrites_hls(tmp_path, monkeypatch):
    app = admin_app(tmp_path, monkeypatch)
    monkeypatch.setattr(roku_routes.socket, "getaddrinfo", lambda *args, **kwargs: [(2, 1, 6, "", ("93.184.216.34", 80))])
    manifest = b"#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI=\"key.bin\"\n#EXTINF:6,\nseg/1.ts\nhttps://cdn.example/abs.ts\n"
    sent = []

    def send(adapter, request, **kwargs):
        sent.append(request)
        if request.url.endswith("/live.m3u8"):
            return fake_response(request, 302, headers={"Location": "/path/index.m3u8"})
        return fake_response(request, 200, manifest, {"Content-Type": "application/octet-stream"})

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    client = app.test_client()
    url = "http://tv.example/live.m3u8"
    with app.test_request_context():
        signed = roku_routes._proxy_url(url, roku_routes._headers_token({"Referer": "http://tv.example/"}))

    forged = client.get("/api/roku/multiview/stream?u=http://tv.example/other.m3u8&s=" + parse_qs(urlsplit(signed).query)["s"][0])
    response = client.get(signed)

    assert forged.status_code == 403
    assert response.status_code == 200
    assert response.headers["Content-Type"] == "application/vnd.apple.mpegurl"
    assert sent[-1].headers["Referer"] == "http://tv.example/"
    lines = response.get_data(as_text=True).splitlines()
    key_url = lines[1].split('URI="', 1)[1].rstrip('"')
    targets = [parse_qs(urlsplit(link).query)["u"][0] for link in (key_url, lines[3], lines[4])]
    assert targets == ["http://tv.example/path/key.bin", "http://tv.example/path/seg/1.ts", "https://cdn.example/abs.ts"]
    segment = client.get(lines[3])
    assert segment.status_code == 200


@pytest.mark.parametrize("resolved", ["127.0.0.1", "169.254.169.254"])
def test_roku_multiview_proxy_blocks_local_targets(tmp_path, monkeypatch, resolved):
    app = admin_app(tmp_path, monkeypatch)
    monkeypatch.setattr(roku_routes.socket, "getaddrinfo", lambda *args, **kwargs: [(2, 1, 6, "", (resolved, 80))])
    sent = []
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", lambda adapter, request, **kwargs: sent.append(request))
    with app.test_request_context():
        signed = roku_routes._proxy_url("http://internal.example/admin")

    response = app.test_client().get(signed)

    assert response.status_code == 400
    assert sent == []



def test_roku_account_admin_settings_keys_and_device_checkin(tmp_path, monkeypatch):
    from core import roku_account
    from core.roku_tmdb import create_roku_token

    client = admin_app(tmp_path, monkeypatch).test_client()
    assert client.post("/api/roku/account/settings", json={"trial_days": 0}).status_code == 400
    settings = client.post("/api/roku/account/settings", json={"subscription_mode": True, "trial_days": "14"}).get_json()
    assert settings["settings"]["trial_days"] == 14 and settings["settings"]["subscription_mode"] is True

    key = client.post("/api/roku/account/keys", json={"count": 1, "note": "Den"}).get_json()["created"][0]
    token = create_roku_token(tmp_path / "data" / "roku_account")
    lookups = []
    monkeypatch.setattr(roku_account, "fetch_device_info", lambda address: lookups.append(address) or {"wifi_mac": "aa:bb:cc:dd:ee:ff"})
    roku = {"REMOTE_ADDR": "10.0.0.220"}

    assert client.get("/api/roku/account/not-a-token/status?device=abcdef0123456789").status_code == 404
    assert client.get(f"/api/roku/account/{token}/status?device=bad", environ_base=roku).status_code == 400
    status = client.get(f"/api/roku/account/{token}/status?device=abcdef0123456789&build=20260101.000000", environ_base=roku).get_json()
    assert status["account"]["status"] == "trial" and status["account"]["trial_days_left"] == 14
    assert status["hardware"]["wifi_mac"] == "aa:bb:cc:dd:ee:ff" and lookups == ["10.0.0.220"]
    assert status["guide_api_url"] == ""

    rejected = client.get(f"/api/roku/account/{token}/register?device=abcdef0123456789&key=MCTV-2222-2222-2222")
    assert rejected.status_code == 400
    registered = client.get(f"/api/roku/account/{token}/register?device=abcdef0123456789&key={key.lower()}").get_json()
    assert registered["account"]["status"] == "registered"

    keys = client.get("/api/roku/account/keys").get_json()["keys"]
    assert keys[0]["device"] == "abcdef0123456789" and keys[0]["note"] == "Den"
    devices = client.get("/api/roku/account/devices").get_json()["devices"]
    assert devices[0]["account"]["label"] == "Registered" and devices[0]["ip"] == "10.0.0.220"
    assert client.delete("/api/roku/account/devices/abcdef0123456789").get_json()["ok"] is True
    assert client.get("/api/roku/account/keys").get_json()["keys"][0]["device"] == ""


def test_roku_account_status_points_rokus_at_the_web_app_guide(tmp_path, monkeypatch):
    from core.roku_tmdb import create_roku_token

    client = admin_app(tmp_path, monkeypatch).test_client()
    client.post("/api/roku/account/settings", json={"guide_url": "http://epg.example/guide.xml"})
    token = create_roku_token(tmp_path / "data" / "roku_account")
    monkeypatch.setattr(roku_routes, "_GUIDE_CACHE", {})
    monkeypatch.setattr(
        roku_routes, "_fetch_guide_programmes",
        lambda source, channel_ids=None: (
            {"cnn.us": [[int(time.time()) - 60, int(time.time()) + 3600, source, ""]]},
            1,
        ),
    )

    status = client.get(f"/api/roku/account/{token}/status?device=abcdef0123456789").get_json()
    guide = client.get(status["guide_api_url"].removeprefix("http://localhost")).get_json()

    assert status["account"]["status"] == "open"
    assert guide["programmes"]["cnn.us"]["now"]["title"] == "http://epg.example/guide.xml"


def test_account_guide_schedule_and_web_preview_use_account_override(tmp_path, monkeypatch):
    from core.roku_tmdb import create_roku_token

    client = admin_app(tmp_path, monkeypatch).test_client()
    client.post("/api/roku/account/settings", json={"guide_url": "https://epg.example/account.xml"})
    token = create_roku_token(tmp_path / "data" / "roku_account")
    start = int(time.time()) // 1800 * 1800
    sources = []

    def fetch(source, channel_ids=None):
        sources.append(source)
        return {"cnn.us": [[start, start + 3600, "Account guide", ""]]}, 1

    monkeypatch.setattr(roku_routes, "_GUIDE_CACHE", {})
    monkeypatch.setattr(roku_routes, "_fetch_guide_programmes", fetch)
    monkeypatch.setattr(roku_routes, "_multiview_entries", lambda root: [{
        "title": "CNN", "group": "TV", "url": "https://streams.example/live/1",
        "epg_id": "build.us", "tvg_id": "cnn.us",
    }])
    query = {"start": start, "end": start + 7200}
    schedule = client.get(f"/api/roku/account/{token}/guide/schedule", query_string={
        **query, "ids": json.dumps(["cnn.us"]),
    })
    preview = client.get("/api/roku/guide/preview", query_string=query)

    assert schedule.status_code == preview.status_code == 200
    assert schedule.get_json()["programmes"]["cnn.us"][0]["title"] == "Account guide"
    assert preview.get_json()["programmes"]["build.us"] == []
    assert preview.get_json()["programmes"]["cnn.us"][0]["title"] == "Account guide"
    assert sources == ["https://epg.example/account.xml"]
    assert client.get("/api/roku/account/invalid/guide/schedule", query_string={
        **query, "ids": "[]",
    }).status_code == 404


def test_roku_guide_fetch_streams_files_larger_than_legacy_limit(monkeypatch):
    class FakeStream:
        def __init__(self):
            self.decode_content = False
            now = datetime.now(timezone.utc)
            start = (now - timedelta(minutes=10)).strftime("%Y%m%d%H%M%S +0000")
            stop = (now + timedelta(minutes=20)).strftime("%Y%m%d%H%M%S +0000")
            self.content = io.BytesIO(
                f"""<tv>
                  <channel id="news.us"><display-name>News</display-name></channel>
                  <channel id="other.us"><display-name>Other</display-name></channel>
                  <programme start="{start}" stop="{stop}" channel="news.us"><title>News Now</title></programme>
                  <programme start="{start}" stop="{stop}" channel="other.us"><title>Other Now</title></programme>
                </tv>""".encode()
            )

        def read(self, size=-1):
            return self.content.read(size)

    class FakeResponse:
        def __init__(self, content_length):
            self.headers = {"Content-Length": str(content_length)}
            self.raw = FakeStream()
            self.url = "https://epg.example/guide.xml"

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def raise_for_status(self):
            return None

    response = FakeResponse(80 * 1024 * 1024)
    monkeypatch.setattr(roku_routes.requests, "get", lambda *args, **kwargs: response)

    programmes, channel_count = roku_routes._fetch_guide_programmes(
        "https://epg.example/guide.xml", ["news.us"],
    )

    assert response.raw.decode_content is True
    assert channel_count == 2
    assert set(programmes) == {"news.us"}


def test_roku_guide_serves_persisted_cache_without_redownloading(tmp_path, monkeypatch):
    from core.roku_epg import create_guide_token, save_guide_cache, save_guide_source

    client = admin_app(tmp_path, monkeypatch).test_client()
    guide_dir = tmp_path / "data" / "roku_guides"
    token = create_guide_token()
    now = int(time.time())
    save_guide_source(guide_dir, token, "https://epg.example/guide.xml", ["news.us"])
    save_guide_cache(
        guide_dir,
        token,
        {"news.us": [[now - 60, now + 3600, "Cached News", "from disk"]]},
    )
    monkeypatch.setattr(roku_routes, "_GUIDE_CACHE", {})

    def unexpected_download(*args, **kwargs):
        raise AssertionError("fresh guide cache should be served without downloading XMLTV")

    monkeypatch.setattr(roku_routes.requests, "get", unexpected_download)
    response = client.get(f"/api/roku/guide/{token}")

    assert response.status_code == 200
    assert response.get_json()["programmes"]["news.us"]["now"]["title"] == "Cached News"
    assert response.get_json()["refreshing"] is False


def test_roku_guide_schedule_returns_requested_channels_in_the_time_window(tmp_path, monkeypatch):
    from core.roku_epg import create_guide_token, save_guide_cache, save_guide_source

    client = admin_app(tmp_path, monkeypatch).test_client()
    guide_dir = tmp_path / "data" / "roku_guides"
    token = create_guide_token()
    start = int(time.time()) // 1800 * 1800
    save_guide_source(guide_dir, token, "https://epg.example/guide.xml", ["News.us", "other.us"])
    save_guide_cache(guide_dir, token, {
        "News.us": [
            [start - 1800, start, "Before", ""],
            [start - 60, start + 1800, "In progress", "Details"],
            [start + 1800, start + 5400, "Next", ""],
            [start + 7200, start + 9000, "After", ""],
        ],
        "other.us": [[start, start + 1800, "Other", ""]],
    })
    monkeypatch.setattr(roku_routes, "_GUIDE_CACHE", {})
    response = client.get(f"/api/roku/guide/{token}/schedule", query_string={
        "ids": json.dumps(["news.us", "missing.us"]),
        "start": start,
        "end": start + 7200,
    })

    assert response.status_code == 200
    result = response.get_json()
    assert result["start"] == start and result["end"] == start + 7200
    assert set(result["programmes"]) == {"news.us", "missing.us"}
    assert [item["title"] for item in result["programmes"]["news.us"]] == ["In progress", "Next"]
    assert result["programmes"]["news.us"][0]["description"] == "Details"
    assert result["programmes"]["missing.us"] == []


def test_now_next_and_schedule_share_the_first_guide_download(tmp_path, monkeypatch):
    from core.roku_epg import create_guide_token, save_guide_source

    app = admin_app(tmp_path, monkeypatch)
    token = create_guide_token()
    save_guide_source(tmp_path / "data" / "roku_guides", token, "https://epg.example/guide.xml", ["news.us"])
    start = int(time.time()) // 1800 * 1800
    started = threading.Event()
    second_checked = threading.Event()
    release = threading.Event()
    calls = []
    lookups = []
    original_lookup = roku_routes._guide_cache_entry

    def fetch(source, channel_ids=None):
        calls.append(source)
        started.set()
        assert release.wait(5)
        return {"news.us": [[start, start + 3600, "News", ""]]}, 1

    def lookup(*args):
        entry = original_lookup(*args)
        lookups.append(True)
        if len(lookups) >= 3:
            second_checked.set()
        return entry

    monkeypatch.setattr(roku_routes, "_GUIDE_CACHE", {})
    monkeypatch.setattr(roku_routes, "_GUIDE_INITIAL_LOCKS", {})
    monkeypatch.setattr(roku_routes, "_fetch_guide_programmes", fetch)
    monkeypatch.setattr(roku_routes, "_guide_cache_entry", lookup)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(lambda: app.test_client().get(f"/api/roku/guide/{token}"))
        try:
            assert started.wait(3)
            second = pool.submit(lambda: app.test_client().get(f"/api/roku/guide/{token}/schedule", query_string={
                "ids": '["news.us"]', "start": start, "end": start + 7200,
            }))
            assert second_checked.wait(3)
        finally:
            release.set()
        assert first.result().status_code == 200
        assert second.result().status_code == 200
    assert calls == ["https://epg.example/guide.xml"]


@pytest.mark.parametrize("ids,start,end", [
    ("not-json", "100", "200"),
    (json.dumps(["news.us"] * 51), "100", "200"),
    (json.dumps([123]), "100", "200"),
    ("[]", "200", "100"),
    ("[]", "100", str(100 + 4 * 3600 + 1)),
])
def test_roku_guide_schedule_rejects_invalid_or_unbounded_requests(tmp_path, monkeypatch, ids, start, end):
    from core.roku_epg import create_guide_token, save_guide_source

    client = admin_app(tmp_path, monkeypatch).test_client()
    token = create_guide_token()
    save_guide_source(tmp_path / "data" / "roku_guides", token, "https://epg.example/guide.xml", ["news.us"])
    response = client.get(f"/api/roku/guide/{token}/schedule", query_string={
        "ids": ids, "start": start, "end": end,
    })
    assert response.status_code == 400
    assert response.get_json()["ok"] is False


def test_web_guide_preview_preserves_duplicate_titles_and_excludes_radio_and_vod(tmp_path, monkeypatch):
    from core.roku_epg import create_guide_token, save_guide_cache, save_guide_source

    app = admin_app(tmp_path, monkeypatch)
    client = app.test_client()
    token = create_guide_token()
    guide_dir = tmp_path / "data" / "roku_guides"
    start = int(time.time()) // 1800 * 1800
    save_guide_source(guide_dir, token, "https://epg.example/guide.xml", ["news.us"])
    save_guide_cache(guide_dir, token, {"news.us": [[start, start + 3600, "News", ""]]})
    project = tmp_path / "data" / "roku_builds" / "test" / "data"
    project.mkdir(parents=True)
    (project / "app_config.json").write_text(json.dumps({
        "bundle_id": "com.example.tv",
        "guide_api_url": f"http://masterchief.local/api/roku/guide/{token}",
    }), encoding="utf-8")
    entries = [
        {"title": "News", "group": "TV", "url": f"https://streams.example/live/{number}", "epg_id": "news.us"}
        for number in (1, 2)
    ] + [
        {"title": "Radio", "group": "Radio", "url": "https://streams.example/live/3", "epg_id": "news.us"},
        {"title": "Movie", "group": "Films", "url": "https://streams.example/movie/4", "epg_id": "news.us"},
        {"title": "No guide", "group": "TV", "url": "https://streams.example/live/5"},
    ]
    monkeypatch.setattr(roku_routes, "_multiview_entries", lambda root: entries)
    monkeypatch.setattr(roku_routes, "_GUIDE_CACHE", {})

    response = client.get("/api/roku/guide/preview", query_string={
        "start": start, "end": start + 7200, "offset": 0, "limit": 10,
    })
    assert response.status_code == 200
    result = response.get_json()
    assert result["total"] == 3
    assert [item["title"] for item in result["channels"][:2]] == ["News", "News"]
    assert [item["index"] for item in result["channels"][:2]] == [0, 1]
    assert all("url" not in item for item in result["channels"])
    assert result["programmes"]["news.us"][0]["title"] == "News"
    filtered = client.get("/api/roku/guide/preview", query_string={
        "start": start, "end": start + 7200, "offset": 1, "limit": 1, "mapped": 1,
    }).get_json()
    assert filtered["total"] == 2
    assert filtered["channels"][0]["index"] == 1


def test_web_guide_reports_saved_playlist_read_errors(tmp_path, monkeypatch):
    client = admin_app(tmp_path, monkeypatch).test_client()

    def unreadable(_root):
        raise PermissionError("test")

    monkeypatch.setattr(roku_routes, "_multiview_entries", unreadable)
    response = client.get("/api/roku/guide/preview", query_string={"start": 100, "end": 200})
    assert response.status_code == 500
    assert response.get_json()["error"] == "Could not read the saved Roku playlist."


def test_roku_guide_returns_stale_cache_and_starts_one_background_refresh(tmp_path, monkeypatch):
    from core.roku_epg import create_guide_token, save_guide_source

    client = admin_app(tmp_path, monkeypatch).test_client()
    guide_dir = tmp_path / "data" / "roku_guides"
    token = create_guide_token()
    save_guide_source(guide_dir, token, "https://epg.example/guide.xml", ["news.us"])
    programmes = {"news.us": [[int(time.time()) - 60, int(time.time()) + 3600, "Stale News", ""]]}
    monkeypatch.setattr(roku_routes, "_GUIDE_CACHE", {})
    monkeypatch.setattr(
        roku_routes,
        "load_guide_cache",
        lambda _directory, _token: {
            "saved_at": 0,
            "updated_at": "2026-01-01T00:00:00Z",
            "programmes": programmes,
        },
    )
    refreshes = []
    monkeypatch.setattr(
        roku_routes,
        "_refresh_guide_in_background",
        lambda *args: refreshes.append(args),
    )

    response = client.get(f"/api/roku/guide/{token}")

    assert response.status_code == 200
    assert response.get_json()["refreshing"] is True
    assert response.get_json()["programmes"]["news.us"]["now"]["title"] == "Stale News"
    assert len(refreshes) == 1
    assert refreshes[0][2] == ["news.us"]


@pytest.mark.parametrize("active_app, expected_message", [
    (b'<active-app><app id="dev">MasterChief TV</app><screensaver id="55545">Roku City</screensaver></active-app>', "screensaver is active"),
    (b'<active-app><app id="dev">MasterChief TV</app></active-app>', "already open"),
    (b'<active-app><app id="11">Other app</app></active-app>', "Open the sideloaded MasterChief app"),
    (b'not XML', "active app could not be checked"),
])
def test_roku_mirror_diagnoses_missing_screenshot(tmp_path, monkeypatch, active_app, expected_message):
    from core import roku_mirror

    monkeypatch.setattr(roku_mirror, "_shared", roku_mirror.MirrorClient())
    client = admin_app(tmp_path, monkeypatch).test_client()
    client.post("/api/roku/mirror/settings", json={"device": "10.0.0.220", "password": "test-password"})
    sent = []

    def send(adapter, request, **kwargs):
        sent.append(request)
        if urlsplit(request.url).path == "/plugin_inspect":
            return fake_response(request, body=b"Screenshot not ok")
        assert request.url == "http://10.0.0.220:8060/query/active-app"
        return fake_response(request, body=active_app)

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    response = client.get("/api/roku/mirror/screenshot")

    assert response.status_code == 409
    assert expected_message in response.get_json()["error"]
    assert [(r.method, urlsplit(r.url).path) for r in sent] == [
        ("POST", "/plugin_inspect"), ("GET", "/query/active-app"),
    ]


@pytest.mark.parametrize("roku_status, expected_status, message", [
    (200, 200, "Launch requested"),
    (403, 502, "Network access"),
    (404, 404, "No sideloaded app"),
    (500, 502, "HTTP 500"),
])
def test_roku_mirror_launch_uses_saved_ip_and_reports_device_errors(
    tmp_path, monkeypatch, roku_status, expected_status, message,
):
    from core import roku_mirror

    monkeypatch.setattr(roku_mirror, "_shared", roku_mirror.MirrorClient())
    client = admin_app(tmp_path, monkeypatch).test_client()
    assert client.post("/api/roku/mirror/launch").status_code == 400
    client.post("/api/roku/mirror/settings", json={"device": "10.0.0.220"})
    sent = []

    def send(adapter, request, **kwargs):
        sent.append(request)
        return fake_response(request, status=roku_status)

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    response = client.post("/api/roku/mirror/launch")

    assert response.status_code == expected_status
    assert message in (response.get_json().get("message") or response.get_json()["error"])
    assert [(r.method, r.url) for r in sent] == [("POST", "http://10.0.0.220:8060/launch/dev")]
    assert "Authorization" not in sent[0].headers


def test_roku_mirror_launch_requires_admin_and_enabled_feature(tmp_path, monkeypatch):
    response = create_app(with_login_manager=True).test_client().post("/api/roku/mirror/launch")
    assert response.status_code == 401
    client = admin_app(tmp_path, monkeypatch).test_client()
    monkeypatch.setattr(roku_routes, "get_roku_settings", lambda: {"enabled": False})
    assert client.post("/api/roku/mirror/launch").status_code == 409


@pytest.mark.parametrize("roku_status, expected_status", [(200, 200), (403, 502), (500, 502)])
def test_roku_mirror_power_on_sends_only_power_on_key(tmp_path, monkeypatch, roku_status, expected_status):
    from core import roku_mirror

    monkeypatch.setattr(roku_mirror, "_shared", roku_mirror.MirrorClient())
    client = admin_app(tmp_path, monkeypatch).test_client()
    assert client.post("/api/roku/mirror/key", json={"key": "PowerOn"}).status_code == 400
    client.post("/api/roku/mirror/settings", json={"device": "10.0.0.220"})
    sent = []

    def send(adapter, request, **kwargs):
        sent.append(request)
        return fake_response(request, status=roku_status)

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    response = client.post("/api/roku/mirror/key", json={"key": "PowerOn"})

    assert response.status_code == expected_status
    assert [(r.method, r.url) for r in sent] == [("POST", "http://10.0.0.220:8060/keypress/PowerOn")]
    if roku_status == 403:
        assert "Network access" in response.get_json()["error"]
    elif roku_status == 500:
        assert "HTTP 500" in response.get_json()["error"]


def test_roku_mirror_power_on_requires_admin_and_enabled_feature(tmp_path, monkeypatch):
    response = create_app(with_login_manager=True).test_client().post(
        "/api/roku/mirror/key", json={"key": "PowerOn"},
    )
    assert response.status_code == 401
    client = admin_app(tmp_path, monkeypatch).test_client()
    monkeypatch.setattr(roku_routes, "get_roku_settings", lambda: {"enabled": False})
    assert client.post("/api/roku/mirror/key", json={"key": "PowerOn"}).status_code == 409


def test_roku_mirror_power_on_reports_unreachable_tv(tmp_path, monkeypatch):
    from core import roku_mirror

    monkeypatch.setattr(roku_mirror, "_shared", roku_mirror.MirrorClient())
    client = admin_app(tmp_path, monkeypatch).test_client()
    client.post("/api/roku/mirror/settings", json={"device": "10.0.0.220"})

    def send(adapter, request, **kwargs):
        raise requests.Timeout()

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    response = client.post("/api/roku/mirror/key", json={"key": "PowerOn"})
    assert response.status_code == 504
    assert "did not answer" in response.get_json()["error"]


def test_roku_mirror_saves_password_privately_shares_screenshots_and_sends_remote_keys(tmp_path, monkeypatch):
    from core import roku_mirror

    monkeypatch.setattr(roku_mirror, "_shared", roku_mirror.MirrorClient())
    client = admin_app(tmp_path, monkeypatch).test_client()
    sent = []

    def send(adapter, request, **kwargs):
        sent.append(request)
        path = urlsplit(request.url).path
        if path == "/plugin_inspect" and not request.headers.get("Authorization"):
            challenge = fake_response(request, 401, headers={"WWW-Authenticate": 'Digest realm="roku", nonce="n", qop="auth"'})
            challenge.connection = adapter
            return challenge
        if path == "/plugin_inspect":
            return fake_response(request, body=b'<img src="pkgs/dev.jpg?time=1">')
        if path == "/pkgs/dev.jpg":
            return fake_response(request, body=b"\xff\xd8frame")
        return fake_response(request)

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    assert client.get("/api/roku/mirror/screenshot").status_code == 400
    assert client.post("/api/roku/mirror/settings", json={"device": "8.8.8.8", "password": "pw"}).status_code == 400
    saved = client.post("/api/roku/mirror/settings", json={"device": "10.0.0.220", "password": "dev-secret"})
    assert saved.get_json()["password_saved"] is True and b"dev-secret" not in saved.data
    assert client.post("/api/roku/mirror/settings", json={"device": "10.0.0.220"}).get_json()["password_saved"] is True

    first = client.get("/api/roku/mirror/screenshot")
    second = client.get("/api/roku/mirror/screenshot")
    assert first.status_code == second.status_code == 200 and first.mimetype == "image/jpeg"
    assert second.data == b"\xff\xd8frame" and first.headers["Cache-Control"] == "no-store"
    inspects = [r for r in sent if r.url.endswith("/plugin_inspect")]
    assert len(inspects) == 2 and b'name="mysubmit"\r\n\r\nScreenshot' in inspects[-1].body

    sent.clear()
    assert client.post("/api/roku/mirror/key", json={"key": "PowerOff"}).status_code == 400
    assert client.post("/api/roku/mirror/key", json={"key": "Select"}).get_json()["ok"] is True
    assert client.post("/api/roku/mirror/key", json={"text": "a b"}).get_json()["ok"] is True
    assert [r.url for r in sent] == [
        "http://10.0.0.220:8060/keypress/Select",
        "http://10.0.0.220:8060/keypress/Lit_a",
        "http://10.0.0.220:8060/keypress/Lit_%20",
        "http://10.0.0.220:8060/keypress/Lit_b",
    ]
