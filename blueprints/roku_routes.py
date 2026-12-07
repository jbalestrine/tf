from __future__ import annotations

import base64
import hmac
import ipaddress
import hashlib
import json
import re
import secrets
import socket
from pathlib import Path
import threading
import time
from urllib.parse import urljoin, urlsplit

import requests
from flask import Blueprint, Response, current_app, jsonify, request, send_file, stream_with_context, url_for
from werkzeug.utils import secure_filename

from core.roku_settings import get_roku_settings, set_roku_enabled
from core.roku_epg import (
    MAX_XMLTV_STREAM_BYTES,
    _is_live_entry,
    listings_at,
    load_guide_cache,
    load_guide_config,
    scan_xmltv,
    save_guide_cache,
    schedule_in_window,
)
from core.roku_app import load_latest_saved_playlist


roku_bp = Blueprint("roku_tools", __name__)
_GUIDE_CACHE = {}
_GUIDE_CACHE_TTL_SECONDS = 6 * 60 * 60
_GUIDE_REFRESH_LOCK = threading.Lock()
_GUIDE_REFRESHING = set()
_GUIDE_INITIAL_LOCKS = {}
_MULTIVIEW_CACHE = {"key": None, "entries": []}
_PROXY_FALLBACK_KEY = secrets.token_bytes(32)
_STREAM_FORMATS = {"hls", "mp2ts", "mp4", "mkv", "mov", "dash", "mp3"}
_MAX_MANIFEST_BYTES = 2 * 1024 * 1024
_MAX_PROXY_REDIRECTS = 5
_GUIDE_GRID_MAX_IDS = 50
_GUIDE_GRID_MAX_WINDOW = 4 * 60 * 60


def _admin_response():
    if getattr(current_app, "login_manager", None) is None:
        return jsonify({
            "ok": False,
            "error": "RBAC authentication is unavailable; Roku administration is disabled.",
        }), 503

    from flask_login import current_user

    if not current_user.is_authenticated:
        return jsonify({"ok": False, "error": "Sign in is required."}), 401
    permissions = getattr(current_user, "permissions", [])
    if "*" not in permissions and "rbac" not in permissions:
        return jsonify({"ok": False, "error": "Roku administration requires RBAC administrator permission."}), 403
    return None


class _DeviceAddressError(ValueError):
    pass


def _private_device_address(value, default_port: int, purpose: str):
    """Return (address, port) for a Roku on the LAN, or raise _DeviceAddressError."""
    host = str(value or "").strip()
    parsed = urlsplit(host if "://" in host else f"http://{host}")
    if parsed.scheme != "http" or parsed.path not in ("", "/") or parsed.username or parsed.password:
        raise _DeviceAddressError("Enter the Roku device's private IPv4 address, optionally followed by a port.")
    try:
        address = ipaddress.ip_address(parsed.hostname or "")
        port = parsed.port or default_port
    except ValueError:
        raise _DeviceAddressError("Roku address or port is invalid.") from None
    if address.version != 4 or not address.is_private or address.is_loopback or address.is_link_local or not 1 <= port <= 65535:
        raise _DeviceAddressError(f"{purpose} is restricted to a private IPv4 Roku device on your LAN.")
    return address, port


@roku_bp.route("/api/roku/settings", methods=["GET", "POST"])
def api_roku_settings():
    denied = _admin_response()
    if denied:
        return denied
    if request.method == "GET":
        try:
            return jsonify({"ok": True, "settings": get_roku_settings()})
        except (OSError, ValueError) as exc:
            current_app.logger.exception("Could not load Roku feature settings")
            return jsonify({"ok": False, "error": str(exc)}), 500

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("enabled"), bool):
        return jsonify({"ok": False, "error": "Provide enabled as a boolean."}), 400
    try:
        settings = set_roku_enabled(payload["enabled"])
    except OSError as exc:
        current_app.logger.exception("Could not save Roku feature settings")
        return jsonify({"ok": False, "error": str(exc)}), 500
    return jsonify({"ok": True, "settings": settings})


@roku_bp.route("/api/roku/download/<slug>", methods=["GET"])
def api_roku_download(slug):
    denied = _admin_response()
    if denied:
        return denied
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        return jsonify({"ok": False, "error": "Invalid project name."}), 400
    root = Path(current_app.root_path).resolve() / "data" / "roku_builds"
    package = (root / slug / f"{slug}.zip").resolve()
    if root not in package.parents or not package.is_file():
        return jsonify({"ok": False, "error": "Roku project package was not found."}), 404
    return send_file(package, as_attachment=True, download_name=f"{slug}.zip", mimetype="application/zip")


@roku_bp.route("/api/roku/guide/<token>", methods=["GET"])
def api_roku_guide(token):
    """Return current/next listings to the packaged Roku app using its private token."""
    guide_dir = Path(current_app.root_path) / "data" / "roku_guides"
    config = load_guide_config(guide_dir, token)
    if config is None:
        return jsonify({"ok": False, "error": "Roku guide token is invalid or expired."}), 404
    return _guide_listings_response(
        hashlib.sha256(token.encode("utf-8")).hexdigest(),
        config["url"],
        channel_ids=config["channel_ids"],
        guide_dir=guide_dir,
        guide_token=token,
    )


@roku_bp.route("/api/roku/guide/<token>/schedule", methods=["GET"])
def api_roku_guide_schedule(token):
    guide_dir = Path(current_app.root_path) / "data" / "roku_guides"
    config = load_guide_config(guide_dir, token)
    if config is None:
        return jsonify({"ok": False, "error": "Roku guide token is invalid or expired."}), 404
    try:
        window = _guide_grid_request(request.args)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return _guide_listings_response(
        hashlib.sha256(token.encode("utf-8")).hexdigest(),
        config["url"],
        channel_ids=config["channel_ids"],
        guide_dir=guide_dir,
        guide_token=token,
        window=window,
    )


class _GuideError(ValueError):
    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


def _fetch_guide_programmes(source: str, channel_ids: list[str] | None = None) -> tuple[dict, int]:
    """Stream an XMLTV guide, optionally retaining only selected channels."""
    parsed = urlsplit(source)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise _GuideError("The configured XMLTV guide URL is invalid.", 400)
    with requests.get(
        source,
        headers={"User-Agent": "MasterChief-Roku/1.0", "Accept": "application/xml,text/xml,*/*"},
        timeout=(5, 120),
        allow_redirects=True,
        stream=True,
        verify=True,
    ) as response:
        response.raise_for_status()
        length = response.headers.get("Content-Length")
        if length and int(length) > MAX_XMLTV_STREAM_BYTES:
            raise _GuideError("XMLTV guide exceeds the 1,536 MiB streaming limit.", 413)
        response.raw.decode_content = True
        selector = (lambda channels: set(channel_ids).intersection(channels)) if channel_ids is not None else None
        scanned = scan_xmltv(response.raw, select=selector)
    return scanned["programmes"], len(scanned["channels"])


def _fetch_guide_listings(source: str) -> dict:
    """Download an XMLTV guide as a stream and return current/next entries."""
    programmes, _ = _fetch_guide_programmes(source)
    return listings_at(programmes)


def _guide_cache_entry(cache_key, source, channel_ids, guide_dir, guide_token):
    channels_key = tuple(sorted(channel_ids)) if channel_ids is not None else None
    cached = _GUIDE_CACHE.get(cache_key)
    if cached and cached.get("source") == source and cached.get("channel_ids") == channels_key:
        return cached
    if guide_dir is not None and guide_token:
        saved = load_guide_cache(guide_dir, guide_token)
        if saved:
            entry = {
                "source": source,
                "channel_ids": channels_key,
                "programmes": saved["programmes"],
                "updated_at": saved.get("updated_at") or "",
                "saved_at": float(saved["saved_at"]),
            }
            _GUIDE_CACHE[cache_key] = entry
            return entry
    return None


def _store_guide_cache(cache_key, source, channel_ids, programmes, guide_dir, guide_token):
    channels_key = tuple(sorted(channel_ids)) if channel_ids is not None else None
    entry = {
        "source": source,
        "channel_ids": channels_key,
        "programmes": programmes,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "saved_at": time.time(),
    }
    if guide_dir is not None and guide_token:
        save_guide_cache(guide_dir, guide_token, programmes, entry["updated_at"])
    _GUIDE_CACHE[cache_key] = entry
    return entry


def _refresh_guide_in_background(cache_key, source, channel_ids, guide_dir, guide_token):
    with _GUIDE_REFRESH_LOCK:
        if cache_key in _GUIDE_REFRESHING:
            return
        _GUIDE_REFRESHING.add(cache_key)
    app = current_app._get_current_object()

    def refresh():
        try:
            with app.app_context():
                programmes, _ = _fetch_guide_programmes(source, channel_ids)
                _store_guide_cache(cache_key, source, channel_ids, programmes, guide_dir, guide_token)
        except (requests.RequestException, _GuideError, ValueError, OSError) as exc:
            app.logger.warning("Could not refresh Roku XMLTV guide in background (%s)", type(exc).__name__)
        finally:
            with _GUIDE_REFRESH_LOCK:
                _GUIDE_REFRESHING.discard(cache_key)

    threading.Thread(target=refresh, name="roku-epg-refresh", daemon=True).start()


def _guide_grid_request(args, *, with_ids=True):
    try:
        start = int(args.get("start", ""))
        end = int(args.get("end", ""))
    except (TypeError, ValueError):
        raise ValueError("Provide valid start and end times in Unix seconds.") from None
    if start < 0 or end <= start or end - start > _GUIDE_GRID_MAX_WINDOW:
        raise ValueError("Guide windows must be positive and no longer than four hours.")
    ids = []
    if with_ids:
        raw_ids = args.get("ids", "")
        if len(raw_ids) > _GUIDE_GRID_MAX_IDS * 270:
            raise ValueError("The channel ID list is too long.")
        try:
            ids = json.loads(raw_ids)
        except (TypeError, ValueError):
            raise ValueError("Provide the channel IDs as a JSON array.") from None
        if (
            not isinstance(ids, list)
            or len(ids) > _GUIDE_GRID_MAX_IDS
            or any(
                not isinstance(item, str) or not item or len(item) > 256
                or any(ord(char) < 32 for char in item)
                for item in ids
            )
        ):
            raise ValueError("Provide at most 50 valid channel IDs.")
        ids = list(dict.fromkeys(ids))
    return {"start": start, "end": end, "ids": ids}


def _guide_listings_response(
    cache_key: str, source: str, channel_ids=None, guide_dir=None, guide_token=None,
    *, window=None, extra=None,
):
    def response_for(entry, stale):
        result = {
            "ok": True,
            "updated_at": entry["updated_at"],
            "refreshing": stale,
        }
        if window is None:
            result["programmes"] = listings_at(entry["programmes"])
        else:
            programmes, truncated = schedule_in_window(
                entry["programmes"], window["ids"], window["start"], window["end"]
            )
            result.update({
                "start": window["start"], "end": window["end"],
                "programmes": programmes, "truncated": truncated,
            })
        if extra:
            result.update(extra)
        return jsonify(result)

    def cached_response(entry):
        stale = time.time() - entry["saved_at"] >= _GUIDE_CACHE_TTL_SECONDS
        if stale:
            _refresh_guide_in_background(cache_key, source, channel_ids, guide_dir, guide_token)
        return response_for(entry, stale)

    entry = _guide_cache_entry(cache_key, source, channel_ids, guide_dir, guide_token)
    if entry:
        return cached_response(entry)
    with _GUIDE_REFRESH_LOCK:
        initial_lock = _GUIDE_INITIAL_LOCKS.setdefault(cache_key, threading.Lock())
    with initial_lock:
        entry = _guide_cache_entry(cache_key, source, channel_ids, guide_dir, guide_token)
        if entry:
            return cached_response(entry)
        try:
            programmes, _ = _fetch_guide_programmes(source, channel_ids)
        except requests.RequestException as exc:
            current_app.logger.warning("Could not fetch Roku XMLTV guide (%s)", type(exc).__name__)
            return jsonify({"ok": False, "error": "Could not refresh the XMLTV guide. Check its URL and server connection."}), 502
        except _GuideError as exc:
            return jsonify({"ok": False, "error": str(exc)}), exc.status
        except (ValueError, OSError) as exc:
            current_app.logger.warning("Could not parse Roku XMLTV guide (%s)", type(exc).__name__)
            return jsonify({"ok": False, "error": str(exc)}), 502

        try:
            entry = _store_guide_cache(cache_key, source, channel_ids, programmes, guide_dir, guide_token)
        except OSError:
            current_app.logger.exception("Could not save Roku XMLTV guide cache")
            return jsonify({"ok": False, "error": "Guide loaded, but the server could not save its cache."}), 500
        return response_for(entry, False)


@roku_bp.route("/api/roku/guide/preview", methods=["GET"])
def api_roku_guide_preview():
    """Show an administrator a page of the saved playlist's guide without exposing stream URLs."""
    denied = _admin_response()
    if denied:
        return denied
    try:
        window = _guide_grid_request(request.args, with_ids=False)
        offset = int(request.args.get("offset", "0"))
        limit = int(request.args.get("limit", "12"))
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    if offset < 0 or not 1 <= limit <= 25:
        return jsonify({"ok": False, "error": "Provide a non-negative offset and a page size from 1 to 25."}), 400
    query = str(request.args.get("q") or "").strip().casefold()
    if len(query) > 200:
        return jsonify({"ok": False, "error": "The channel search is too long."}), 400
    mapped = request.args.get("mapped", "0")
    if mapped not in {"0", "1"}:
        return jsonify({"ok": False, "error": "The guide-ID filter must be 0 or 1."}), 400

    from core.roku_account import load_settings
    from core.roku_studio import latest_build_config

    root = Path(current_app.root_path) / "data" / "roku_builds"
    try:
        entries = _multiview_entries(root)
    except (FileNotFoundError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    except OSError:
        current_app.logger.exception("Could not read the saved Roku playlist for the guide")
        return jsonify({"ok": False, "error": "Could not read the saved Roku playlist."}), 500
    matching = [
        (index, entry) for index, entry in enumerate(entries)
        if _is_live_entry(entry)
        and (mapped == "0" or entry.get("epg_id") or entry.get("tvg_id"))
        and (not query or query in str(entry.get("title") or "").casefold()
             or query in str(entry.get("group") or "").casefold())
    ]
    rows = []
    for index, entry in matching[offset:offset + limit]:
        row = {
            "index": index,
            "title": str(entry.get("title") or entry.get("name") or "Untitled"),
            "group": str(entry.get("group") or ""),
            "epg_id": str(entry.get("epg_id") or ""),
            "tvg_id": str(entry.get("tvg_id") or ""),
        }
        rows.append(row)
        for channel_id in (row["epg_id"], row["tvg_id"]):
            if channel_id and channel_id not in window["ids"]:
                window["ids"].append(channel_id)

    extra = {"channels": rows, "total": len(matching), "offset": offset, "limit": limit}
    account_source = load_settings(_account_dir())["guide_url"]
    if account_source:
        return _guide_listings_response("account-guide", account_source, window=window, extra=extra)
    try:
        config, _ = latest_build_config(root)
    except FileNotFoundError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    except OSError:
        current_app.logger.exception("Could not read the Roku build settings for the guide")
        return jsonify({"ok": False, "error": "Could not read the latest Roku build settings."}), 500
    path = urlsplit(str(config.get("guide_api_url") or "")).path
    match = re.fullmatch(r"/api/roku/guide/([A-Za-z0-9_-]{32,64})", path)
    guide_dir = Path(current_app.root_path) / "data" / "roku_guides"
    token = match.group(1) if match else ""
    source = load_guide_config(guide_dir, token)
    if source is None:
        return jsonify({
            "ok": False,
            "error": "No refreshable guide is configured. Build the Roku app with an XMLTV URL or set one in Roku account settings.",
        }), 404
    return _guide_listings_response(
        hashlib.sha256(token.encode("utf-8")).hexdigest(), source["url"],
        channel_ids=source["channel_ids"], guide_dir=guide_dir, guide_token=token,
        window=window, extra=extra,
    )


@roku_bp.route("/api/roku/deploy", methods=["POST"])
def api_roku_deploy():
    denied = _admin_response()
    if denied:
        return denied
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "A deployment request object is required."}), 400
    try:
        if not get_roku_settings()["enabled"]:
            return jsonify({"ok": False, "error": "The private Roku feature is switched off."}), 409
    except (OSError, ValueError) as exc:
        current_app.logger.exception("Could not read Roku feature settings")
        return jsonify({"ok": False, "error": str(exc)}), 500

    slug = str(payload.get("slug") or "")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        return jsonify({"ok": False, "error": "Invalid project name."}), 400
    password = payload.get("password")
    if not isinstance(password, str) or not password:
        return jsonify({"ok": False, "error": "Enter the Roku Developer Mode password for this install."}), 400

    try:
        address, port = _private_device_address(payload.get("device"), 80, "Deployment")
    except _DeviceAddressError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    root = Path(current_app.root_path).resolve() / "data" / "roku_builds"
    package = (root / slug / f"{slug}.zip").resolve()
    if root not in package.parents or not package.is_file():
        return jsonify({"ok": False, "error": "Build the Roku app package before deploying."}), 404
    try:
        with package.open("rb") as archive:
            with requests.Session() as session:
                session.trust_env = False
                response = session.post(
                    f"http://{address}:{port}/plugin_install",
                    auth=requests.auth.HTTPDigestAuth("rokudev", password),
                    data={"mysubmit": "Install"},
                    files={"archive": (package.name, archive, "application/zip")},
                    timeout=(5, 90),
                    allow_redirects=False,
                )
    except requests.Timeout as exc:
        current_app.logger.warning("Roku install timed out for device %s:%s (%s)", address, port, type(exc).__name__)
        return jsonify({
            "ok": False,
            "error": "The Roku install timed out while waiting for the device. Confirm the Roku is awake on the same LAN and try again.",
        }), 504
    except requests.ConnectionError as exc:
        current_app.logger.warning("Could not connect to Roku device %s:%s (%s)", address, port, type(exc).__name__)
        detail = re.sub(r"\s+", " ", str(exc)).strip()[:240]
        return jsonify({
            "ok": False,
            "error": "Could not reach Roku Developer Mode. Confirm the device IP, same Wi-Fi/LAN, Developer Mode, and that the server is not isolated from the Roku."
                    + (f" Network detail: {detail}" if detail else ""),
        }), 502
    except requests.RequestException as exc:
        current_app.logger.exception("Roku device deployment request failed")
        detail = re.sub(r"\s+", " ", str(exc)).strip()[:240]
        return jsonify({
            "ok": False,
            "error": "Roku Developer Mode request failed."
                    + (f" Request detail: {detail}" if detail else ""),
        }), 502
    if response.status_code in (401, 403):
        return jsonify({
            "ok": False,
            "error": "Roku rejected the Developer Mode credentials. Recheck the device IP and the Developer Mode password.",
        }), 502
    if response.status_code not in (200, 201, 302, 303):
        detail = re.sub(r"\s+", " ", response.text or "").strip()[:240]
        return jsonify({
            "ok": False,
            "error": f"Roku Developer Mode rejected the package (HTTP {response.status_code})."
                    + (f" Roku response: {detail}" if detail else " Check the package size, device storage, and Developer Mode status."),
        }), 502
    return jsonify({
        "ok": True,
        "message": "Package uploaded to the Roku device. Check the TV for the install confirmation.",
        "http_status": response.status_code,
    })


@roku_bp.route("/api/roku/send-to-tv", methods=["POST"])
def api_roku_send_to_tv():
    """Start a stream in the sideloaded Roku app through ECP (launch or input deep link)."""
    denied = _admin_response()
    if denied:
        return denied
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "A Send to TV request object is required."}), 400
    try:
        if not get_roku_settings()["enabled"]:
            return jsonify({"ok": False, "error": "The private Roku feature is switched off."}), 409
    except (OSError, ValueError) as exc:
        current_app.logger.exception("Could not read Roku feature settings")
        return jsonify({"ok": False, "error": str(exc)}), 500

    stream_url = str(payload.get("url") or "").strip()
    parsed_stream = urlsplit(stream_url)
    if parsed_stream.scheme not in {"http", "https"} or not parsed_stream.hostname or len(stream_url) > 4096:
        return jsonify({"ok": False, "error": "Send to TV needs an http:// or https:// stream URL."}), 400
    try:
        address, _ = _private_device_address(payload.get("device"), 8060, "Send to TV")
    except _DeviceAddressError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    params = {"contentId": stream_url, "mediaType": "live"}
    title = re.sub(r"\s+", " ", str(payload.get("title") or "")).strip()[:120]
    if title:
        params["title"] = title
    stream_format = str(payload.get("stream_format") or "").strip().lower()
    if stream_format in _STREAM_FORMATS:
        params["format"] = stream_format

    base = f"http://{address}:8060"
    try:
        with requests.Session() as session:
            session.trust_env = False
            active = session.get(f"{base}/query/active-app", timeout=(3, 5), allow_redirects=False)
            running = active.status_code == 200 and re.search(r'<app\b[^>]*\bid="dev"', active.text or "") is not None
            action = "input" if running else "launch/dev"
            response = session.post(f"{base}/{action}", params=params, timeout=(3, 10), allow_redirects=False)
    except requests.Timeout:
        return jsonify({"ok": False, "error": "The Roku did not answer in time. Confirm it is on and on the same network."}), 504
    except requests.RequestException as exc:
        current_app.logger.warning("Send to TV could not reach Roku %s (%s)", address, type(exc).__name__)
        return jsonify({"ok": False, "error": "Could not reach the Roku on port 8060. Check the IP address and that the Roku is on the same network."}), 502

    if active.status_code == 403 or response.status_code == 403:
        return jsonify({
            "ok": False,
            "error": "The Roku blocked remote control. On the Roku open Settings > System > Advanced system settings > Control by mobile apps and set Network access to Default or Permissive.",
        }), 502
    if response.status_code == 404 and action == "launch/dev":
        return jsonify({"ok": False, "error": "The MasterChief Roku app is not installed on that Roku. Install it from the Builder first."}), 502
    if response.status_code not in (200, 202, 204):
        return jsonify({"ok": False, "error": f"The Roku rejected the request (HTTP {response.status_code})."}), 502
    return jsonify({
        "ok": True,
        "mode": "input" if running else "launch",
        "message": "Sent to the TV." if running else "Opening the MasterChief app on the TV with this stream.",
    })


def _multiview_entries(build_root: Path) -> list[dict]:
    root = build_root.resolve()
    key = None
    if root.is_dir():
        stamps = []
        for name in ("channels_index.json", "channels.json"):
            for path in root.glob(f"*/data/{name}"):
                try:
                    stamps.append((str(path), path.stat().st_mtime_ns))
                except OSError:
                    continue
        key = tuple(sorted(stamps))
    if key is not None and _MULTIVIEW_CACHE["key"] == key:
        return _MULTIVIEW_CACHE["entries"]
    entries = load_latest_saved_playlist(root)
    _MULTIVIEW_CACHE.update({"key": key, "entries": entries})
    return entries


def _proxy_key() -> bytes:
    secret = current_app.secret_key
    if isinstance(secret, str) and secret:
        return secret.encode("utf-8")
    if isinstance(secret, bytes) and secret:
        return secret
    return _PROXY_FALLBACK_KEY


def _proxy_signature(url: str, headers_token: str) -> str:
    message = f"{url}\n{headers_token}".encode("utf-8")
    return hmac.new(_proxy_key(), message, hashlib.sha256).hexdigest()


def _headers_token(headers) -> str:
    if not isinstance(headers, dict):
        return ""
    clean = {
        str(name): str(value)
        for name, value in headers.items()
        if re.fullmatch(r"[A-Za-z0-9-]{1,64}", str(name)) and "\n" not in str(value) and "\r" not in str(value)
    }
    if not clean:
        return ""
    return base64.urlsafe_b64encode(json.dumps(clean, sort_keys=True).encode("utf-8")).decode("ascii")


def _proxy_url(url: str, headers_token: str = "") -> str:
    params = {"u": url, "s": _proxy_signature(url, headers_token)}
    if headers_token:
        params["h"] = headers_token
    return url_for("roku_tools.api_roku_multiview_stream", **params)


@roku_bp.route("/api/roku/multiview/channels", methods=["GET"])
def api_roku_multiview_channels():
    """Search the latest saved Roku playlist for the web multiview grid."""
    denied = _admin_response()
    if denied:
        return denied
    query = str(request.args.get("q") or "").strip().lower()
    exact_url = str(request.args.get("url") or "")
    try:
        limit = max(1, min(int(request.args.get("limit") or 60), 200))
    except ValueError:
        limit = 60
    try:
        entries = _multiview_entries(Path(current_app.root_path) / "data" / "roku_builds")
    except FileNotFoundError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    except (OSError, ValueError) as exc:
        current_app.logger.exception("Could not load the saved Roku playlist for multiview")
        return jsonify({"ok": False, "error": str(exc)}), 500

    terms = query.split()
    results = []
    matched = 0
    for entry in entries:
        url = str(entry.get("url") or "")
        if not url.lower().startswith(("http://", "https://")) or (exact_url and url != exact_url):
            continue
        title = str(entry.get("title") or entry.get("name") or "")
        group = str(entry.get("group") or "")
        haystack = f"{title} {group} {entry.get('category') or ''}".lower()
        if any(term not in haystack for term in terms):
            continue
        matched += 1
        if len(results) >= limit:
            continue
        headers = entry.get("http_headers") if isinstance(entry.get("http_headers"), dict) else {}
        results.append({
            "title": title,
            "group": group,
            "logo": str(entry.get("logo") or ""),
            "url": url,
            "stream_format": str(entry.get("stream_format") or ""),
            "has_headers": bool(headers),
            "proxy_url": _proxy_url(url, _headers_token(headers)),
        })
    return jsonify({"ok": True, "total": len(entries), "matched": matched, "channels": results})


def _blocked_proxy_target(url: str) -> str | None:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        return "Only plain http:// or https:// stream URLs can be proxied."
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        infos = socket.getaddrinfo(parsed.hostname, port, proto=socket.IPPROTO_TCP)
    except (OSError, ValueError):
        return "The stream host could not be resolved."
    for info in infos:
        address = ipaddress.ip_address(info[4][0].split("%", 1)[0])
        if address.is_loopback or address.is_link_local or address.is_unspecified or address.is_multicast:
            return "The stream host points at this server or a reserved address."
    return None


_URI_ATTRIBUTE = re.compile(r'URI="([^"]+)"')


def _rewrite_manifest(text: str, base_url: str, headers_token: str) -> str:
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            lines.append(line)
        elif stripped.startswith("#"):
            lines.append(_URI_ATTRIBUTE.sub(
                lambda match: f'URI="{_proxy_url(urljoin(base_url, match.group(1)), headers_token)}"',
                line,
            ))
        else:
            lines.append(_proxy_url(urljoin(base_url, stripped), headers_token))
    return "\n".join(lines) + "\n"


@roku_bp.route("/api/roku/multiview/stream", methods=["GET"])
def api_roku_multiview_stream():
    """Same-origin relay for streams the browser cannot load directly (CORS or mixed content)."""
    denied = _admin_response()
    if denied:
        return denied
    url = str(request.args.get("u") or "")
    headers_token = str(request.args.get("h") or "")
    signature = str(request.args.get("s") or "")
    if not url or not hmac.compare_digest(signature, _proxy_signature(url, headers_token)):
        return jsonify({"ok": False, "error": "This stream link is not signed by MasterChief."}), 403
    upstream_headers = {"User-Agent": request.headers.get("User-Agent") or "MasterChief-Multiview/1.0"}
    if headers_token:
        try:
            upstream_headers.update(json.loads(base64.urlsafe_b64decode(headers_token.encode("ascii"))))
        except (ValueError, UnicodeError):
            return jsonify({"ok": False, "error": "Stream headers are invalid."}), 400
    if request.headers.get("Range"):
        upstream_headers["Range"] = request.headers["Range"]

    session = requests.Session()
    session.trust_env = False
    current = url
    response = None
    try:
        for _ in range(_MAX_PROXY_REDIRECTS + 1):
            blocked = _blocked_proxy_target(current)
            if blocked:
                session.close()
                return jsonify({"ok": False, "error": blocked}), 400
            response = session.get(current, headers=upstream_headers, stream=True, timeout=(5, 30), allow_redirects=False)
            if response.status_code in (301, 302, 303, 307, 308) and response.headers.get("Location"):
                current = urljoin(current, response.headers["Location"])
                response.close()
                response = None
                continue
            break
    except requests.RequestException as exc:
        session.close()
        current_app.logger.info("Multiview proxy could not fetch stream (%s)", type(exc).__name__)
        return jsonify({"ok": False, "error": "The stream server did not respond."}), 502
    if response is None:
        session.close()
        return jsonify({"ok": False, "error": "The stream redirected too many times."}), 502
    if response.status_code >= 400:
        status = response.status_code
        response.close()
        session.close()
        return jsonify({"ok": False, "error": f"The stream server answered HTTP {status}."}), 502

    content_type = response.headers.get("Content-Type", "")
    chunks = response.iter_content(chunk_size=64 * 1024)
    first = b""
    try:
        for chunk in chunks:
            if chunk:
                first = chunk
                break
    except requests.RequestException:
        response.close()
        session.close()
        return jsonify({"ok": False, "error": "The stream ended before any data arrived."}), 502
    looks_like_manifest = (
        "mpegurl" in content_type.lower()
        or urlsplit(current).path.lower().endswith(".m3u8")
        or first.lstrip().startswith(b"#EXTM3U")
    )
    if looks_like_manifest:
        body = bytearray(first)
        try:
            for chunk in chunks:
                body.extend(chunk)
                if len(body) > _MAX_MANIFEST_BYTES:
                    return jsonify({"ok": False, "error": "The playlist manifest is too large."}), 502
        except requests.RequestException:
            return jsonify({"ok": False, "error": "The playlist manifest download failed."}), 502
        finally:
            response.close()
            session.close()
        if not body.strip():
            return jsonify({"ok": False, "error": "The stream server returned an empty playlist; the channel may be offline."}), 502
        text = _rewrite_manifest(body.decode("utf-8", errors="replace"), current, headers_token)
        return Response(text, status=200, headers={
            "Content-Type": "application/vnd.apple.mpegurl",
            "Cache-Control": "no-store",
        })

    def relay():
        try:
            if first:
                yield first
            for chunk in chunks:
                if chunk:
                    yield chunk
        except requests.RequestException:
            return
        finally:
            response.close()
            session.close()

    passthrough = {"Cache-Control": "no-store"}
    for name in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
        # requests decompresses gzip bodies, so the upstream length would be wrong.
        if name == "Content-Length" and response.headers.get("Content-Encoding"):
            continue
        if response.headers.get(name):
            passthrough[name] = response.headers[name]
    return Response(stream_with_context(relay()), status=response.status_code, headers=passthrough)


# -- TMDB metadata --
_TMDB_TRENDING_CACHE = {"key": None, "expires": 0.0, "data": None}


def _tmdb_dir() -> Path:
    return Path(current_app.root_path) / "data" / "tmdb"


def _tmdb_client():
    from core.roku_tmdb import shared_client

    return shared_client(_tmdb_dir())


def _tmdb_status() -> dict:
    from core.roku_tmdb import TMDB_ATTRIBUTION, mask_secret, resolve_credentials

    token, api_key, source = resolve_credentials(_tmdb_dir())
    return {
        "configured": bool(token or api_key),
        "source": source,
        "token_hint": mask_secret(token),
        "api_key_hint": mask_secret(api_key),
        "cache_entries": _tmdb_client().cache_size(),
        "attribution": TMDB_ATTRIBUTION,
    }


def _tmdb_lookup_response():
    from core.roku_tmdb import TMDBError

    title = str(request.args.get("title") or "").strip()[:200]
    content_type = str(request.args.get("type") or "").strip()
    try:
        year = int(request.args.get("year") or 0)
    except ValueError:
        year = 0
    if not title:
        return jsonify({"ok": False, "error": "Provide a title."}), 400
    client = _tmdb_client()
    if not client.configured:
        return jsonify({"ok": False, "configured": False, "error": "TMDB is not configured."}), 503
    try:
        details = client.lookup(title, content_type, year)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except TMDBError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502
    return jsonify({"ok": True, "found": bool(details), "details": details})


def _tmdb_trending_lists() -> dict:
    from core.roku_tmdb import TRENDING_TTL_SECONDS, fetch_trending, match_trending

    entries = _multiview_entries(Path(current_app.root_path) / "data" / "roku_builds")
    key = (id(entries), len(entries))
    if _TMDB_TRENDING_CACHE["key"] == key and _TMDB_TRENDING_CACHE["expires"] > time.time():
        return _TMDB_TRENDING_CACHE["data"]
    data = match_trending(entries, fetch_trending(_tmdb_client()))
    data["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    _TMDB_TRENDING_CACHE.update({"key": key, "expires": time.time() + TRENDING_TTL_SECONDS, "data": data})
    return data


def _tmdb_trending_response():
    from core.roku_tmdb import TMDBError

    if not _tmdb_client().configured:
        return jsonify({"ok": False, "configured": False, "error": "TMDB is not configured."}), 503
    try:
        data = _tmdb_trending_lists()
    except FileNotFoundError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    except TMDBError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502
    return jsonify({"ok": True, **data})


@roku_bp.route("/api/roku/tmdb/settings", methods=["GET", "POST"])
def api_roku_tmdb_settings():
    """Show (masked) or edit the TMDB credential used by the Roku app and web tools."""
    denied = _admin_response()
    if denied:
        return denied
    if request.method == "POST":
        from core.roku_tmdb import TMDBClient, TMDBError, load_saved_credentials, save_credentials, validate_credentials

        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"ok": False, "error": "Send the TMDB settings as JSON."}), 400
        saved_token, saved_key = load_saved_credentials(_tmdb_dir())
        if payload.get("clear"):
            token = api_key = ""
        else:
            # Blank fields keep the saved value so the masked form can be re-saved safely.
            token = str(payload.get("token") or "").strip() or saved_token
            api_key = str(payload.get("api_key") or "").strip() or saved_key
            if payload.get("remove_api_key"):
                api_key = ""
            try:
                validate_credentials(token, api_key)
            except ValueError as exc:
                return jsonify({"ok": False, "error": str(exc)}), 400
            if not token and not api_key:
                return jsonify({"ok": False, "error": "Enter a TMDB API Read Access Token or API key."}), 400
            try:
                TMDBClient(token=token, api_key=api_key, cache_dir=_tmdb_dir()).verify()
            except TMDBError as exc:
                return jsonify({"ok": False, "error": str(exc)}), 400
        try:
            save_credentials(token, api_key, _tmdb_dir())
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except OSError:
            current_app.logger.exception("Could not save TMDB settings")
            return jsonify({"ok": False, "error": "Could not save the TMDB settings."}), 500
        _TMDB_TRENDING_CACHE.update({"key": None, "data": None})
    return jsonify({"ok": True, "tmdb": _tmdb_status()})


@roku_bp.route("/api/roku/tmdb/test", methods=["POST"])
def api_roku_tmdb_test():
    denied = _admin_response()
    if denied:
        return denied
    from core.roku_tmdb import TMDBError

    client = _tmdb_client()
    if not client.configured:
        return jsonify({"ok": False, "error": "TMDB is not configured."}), 400
    try:
        client.verify()
    except TMDBError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 502
    return jsonify({"ok": True, "message": "TMDB accepted the credential."})


@roku_bp.route("/api/roku/tmdb/lookup", methods=["GET"])
def api_roku_tmdb_lookup():
    denied = _admin_response()
    if denied:
        return denied
    return _tmdb_lookup_response()


@roku_bp.route("/api/roku/tmdb/trending", methods=["GET"])
def api_roku_tmdb_trending():
    denied = _admin_response()
    if denied:
        return denied
    return _tmdb_trending_response()


def _roku_tmdb_denied(token: str):
    from core.roku_tmdb import verify_roku_token

    if not verify_roku_token(token, _tmdb_dir()):
        return jsonify({"ok": False, "error": "Roku TMDB token is invalid or expired."}), 404
    return None


@roku_bp.route("/api/roku/tmdb/<token>/details", methods=["GET"])
def api_roku_tmdb_app_details(token):
    """Title details for the packaged Roku app (authorised by its private build token)."""
    return _roku_tmdb_denied(token) or _tmdb_lookup_response()


@roku_bp.route("/api/roku/tmdb/<token>/trending", methods=["GET"])
def api_roku_tmdb_app_trending(token):
    return _roku_tmdb_denied(token) or _tmdb_trending_response()


@roku_bp.route("/api/roku/tmdb/<token>/qr/<key>.png", methods=["GET"])
def api_roku_tmdb_app_trailer_qr(token, key):
    """QR code that opens a YouTube trailer on a phone; the Roku itself cannot play YouTube links."""
    denied = _roku_tmdb_denied(token)
    if denied:
        return denied
    from core.roku_qr import write_qr_png
    from core.roku_tmdb import YOUTUBE_KEY_PATTERN

    if not YOUTUBE_KEY_PATTERN.fullmatch(key):
        return jsonify({"ok": False, "error": "Invalid trailer."}), 400
    target = _tmdb_dir() / "qr" / f"{key}.png"
    if not target.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        write_qr_png(target, f"https://www.youtube.com/watch?v={key}", scale=6, border=2)
    return send_file(target, mimetype="image/png", max_age=86400)


# -- Accounts: subscription mode, registration keys, devices, updates, and the web-edited guide --
def _account_dir() -> Path:
    return Path(current_app.root_path) / "data" / "roku_account"


def _latest_playlist_summary() -> dict:
    from core.roku_account import latest_build

    slug = str(latest_build(_account_dir()).get("slug") or "")
    root = Path(current_app.root_path) / "data" / "roku_builds"
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        return {}
    try:
        index = json.loads((root / slug / "data" / "channels_index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {"slug": slug, "entries": int(index.get("count") or 0), "shards": len(index.get("shards") or [])}


def _account_overview() -> dict:
    from core.roku_account import MAX_TRIAL_DAYS, latest_build, load_devices, load_keys, load_settings

    keys = load_keys(_account_dir())
    return {
        "settings": load_settings(_account_dir()),
        "max_trial_days": MAX_TRIAL_DAYS,
        "latest_build": latest_build(_account_dir()),
        "playlist": _latest_playlist_summary(),
        "device_count": len(load_devices(_account_dir())),
        "key_count": len(keys),
        "keys_in_use": sum(1 for record in keys.values() if record.get("device")),
    }


def _device_payload(device_id: str, device: dict, settings: dict, keys: dict) -> dict:
    from core.roku_account import device_status, update_status

    return {
        "id": device_id,
        "name": device.get("name", ""),
        "model": device.get("model", ""),
        "os": device.get("os", ""),
        "ip": device.get("ip", ""),
        "channel": device.get("channel", ""),
        "first_seen": device.get("first_seen", 0),
        "last_seen": device.get("last_seen", 0),
        "hardware": device.get("hardware") or {},
        "hardware_error": device.get("hardware_error", ""),
        "account": device_status(device_id, device, settings, keys),
        "update": update_status(device.get("build", ""), _account_dir()),
    }


@roku_bp.route("/api/roku/account/settings", methods=["GET", "POST"])
def api_roku_account_settings():
    """Subscription mode, trial length, and the guide URL shared by every installed Roku app."""
    denied = _admin_response()
    if denied:
        return denied
    if request.method == "POST":
        from core.roku_account import save_settings

        try:
            save_settings(request.get_json(silent=True), _account_dir())
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except OSError:
            current_app.logger.exception("Could not save Roku account settings")
            return jsonify({"ok": False, "error": "Could not save the Roku account settings."}), 500
    return jsonify({"ok": True, **_account_overview()})


@roku_bp.route("/api/roku/account/guide/test", methods=["POST"])
def api_roku_account_guide_test():
    denied = _admin_response()
    if denied:
        return denied
    from core.roku_account import load_settings, validate_guide_url

    payload = request.get_json(silent=True) or {}
    try:
        url = validate_guide_url(payload.get("guide_url") or load_settings(_account_dir())["guide_url"])
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    if not url:
        return jsonify({"ok": False, "error": "Enter a guide URL first."}), 400
    try:
        programmes = _fetch_guide_listings(url)
    except _GuideError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except requests.RequestException:
        return jsonify({"ok": False, "error": "Could not download the guide. Check its URL."}), 502
    except (ValueError, OSError) as exc:
        return jsonify({"ok": False, "error": f"The guide could not be read: {exc}"}), 502
    return jsonify({
        "ok": True,
        "channels": len(programmes),
        "message": f"Guide loaded: current listings for {len(programmes):,} channels.",
    })


@roku_bp.route("/api/roku/account/devices", methods=["GET"])
def api_roku_account_devices():
    denied = _admin_response()
    if denied:
        return denied
    from core.roku_account import load_devices, load_keys, load_settings

    settings, keys = load_settings(_account_dir()), load_keys(_account_dir())
    devices = load_devices(_account_dir())
    items = [_device_payload(device_id, device, settings, keys) for device_id, device in devices.items()]
    items.sort(key=lambda item: item["last_seen"], reverse=True)
    return jsonify({"ok": True, "devices": items})


@roku_bp.route("/api/roku/account/devices/<device_id>", methods=["POST", "DELETE"])
def api_roku_account_device(device_id):
    """POST re-reads the Roku's MAC addresses over ECP; DELETE forgets the device (and frees its key)."""
    denied = _admin_response()
    if denied:
        return denied
    from core.roku_account import fetch_device_info, forget_device, load_devices, load_keys, load_settings, record_checkin

    devices = load_devices(_account_dir())
    if device_id not in devices:
        return jsonify({"ok": False, "error": "Roku device was not found."}), 404
    if request.method == "DELETE":
        forget_device(device_id, _account_dir())
        return jsonify({"ok": True})
    device = devices[device_id]
    try:
        hardware = fetch_device_info(device.get("ip", ""))
    except (PermissionError, ValueError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except requests.RequestException:
        return jsonify({"ok": False, "error": "The Roku did not answer. Make sure it is on and on the same network."}), 502
    report = {name: device.get(name, "") for name in ("model", "os", "name", "build", "channel")}
    device = record_checkin(device_id, report, device.get("ip", ""), _account_dir(), lookup=lambda _: hardware)
    return jsonify({"ok": True, "device": _device_payload(device_id, device, load_settings(_account_dir()), load_keys(_account_dir()))})


@roku_bp.route("/api/roku/account/keys", methods=["GET", "POST"])
def api_roku_account_keys():
    denied = _admin_response()
    if denied:
        return denied
    from core.roku_account import create_keys, load_devices, load_keys

    created = []
    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        try:
            count = int(payload.get("count") or 1)
            created = create_keys(count, payload.get("note", ""), _account_dir())
        except (TypeError, ValueError) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except OSError:
            current_app.logger.exception("Could not save Roku registration keys")
            return jsonify({"ok": False, "error": "Could not save the registration keys."}), 500
    devices = load_devices(_account_dir())
    keys = [
        {
            "key": key,
            "note": record.get("note", ""),
            "created": record.get("created", 0),
            "revoked": bool(record.get("revoked")),
            "device": record.get("device", ""),
            "device_name": (devices.get(record.get("device")) or {}).get("name", ""),
            "activated": record.get("activated", 0),
        }
        for key, record in load_keys(_account_dir()).items()
    ]
    keys.sort(key=lambda item: item["created"], reverse=True)
    return jsonify({"ok": True, "keys": keys, "created": created})


@roku_bp.route("/api/roku/account/keys/<key>", methods=["POST"])
def api_roku_account_key(key):
    denied = _admin_response()
    if denied:
        return denied
    from core.roku_account import update_key

    action = str((request.get_json(silent=True) or {}).get("action") or "")
    try:
        record = update_key(key, action, _account_dir())
    except KeyError as exc:
        return jsonify({"ok": False, "error": exc.args[0]}), 404
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "key": record})


def _roku_account_denied(token: str):
    from core.roku_tmdb import verify_roku_token

    if not verify_roku_token(token, _account_dir()):
        return jsonify({"ok": False, "error": "Roku account token is invalid or expired."}), 404
    return None


def _roku_status_payload(token: str, device_id: str, device: dict) -> dict:
    from core.roku_account import latest_build, load_keys, load_settings

    settings = load_settings(_account_dir())
    payload = _device_payload(device_id, device, settings, load_keys(_account_dir()))
    payload["guide_api_url"] = (
        f"{request.host_url.rstrip('/')}/api/roku/account/{token}/guide" if settings["guide_url"] else ""
    )
    payload["tmdb_configured"] = _tmdb_client().configured
    payload["latest_version"] = str(latest_build(_account_dir()).get("version") or "")
    return payload


@roku_bp.route("/api/roku/account/<token>/status", methods=["GET"])
def api_roku_account_app_status(token):
    """Roku check-in: records the device (MAC read over ECP from its LAN address) and returns its access state."""
    denied = _roku_account_denied(token)
    if denied:
        return denied
    from core.roku_account import fetch_device_info, record_checkin, valid_device_id

    device_id = str(request.args.get("device") or "")
    if not valid_device_id(device_id):
        return jsonify({"ok": False, "error": "Device ID is invalid."}), 400
    report = {name: request.args.get(name, "") for name in ("model", "os", "name", "build", "channel")}
    try:
        device = record_checkin(device_id, report, request.remote_addr or "", _account_dir(), lookup=fetch_device_info)
    except OSError:
        current_app.logger.exception("Could not save a Roku check-in")
        return jsonify({"ok": False, "error": "The server could not save this check-in."}), 500
    return jsonify({"ok": True, **_roku_status_payload(token, device_id, device)})


@roku_bp.route("/api/roku/account/<token>/register", methods=["GET"])
def api_roku_account_app_register(token):
    denied = _roku_account_denied(token)
    if denied:
        return denied
    from core.roku_account import load_devices, register_device, valid_device_id

    device_id = str(request.args.get("device") or "")
    if not valid_device_id(device_id):
        return jsonify({"ok": False, "error": "Device ID is invalid."}), 400
    try:
        register_device(device_id, request.args.get("key", ""), _account_dir())
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    device = load_devices(_account_dir())[device_id]
    return jsonify({"ok": True, **_roku_status_payload(token, device_id, device)})


@roku_bp.route("/api/roku/account/<token>/guide", methods=["GET"])
def api_roku_account_app_guide(token):
    """Current/next listings from the guide URL edited in the web app's Settings > EPG / TV Guide."""
    denied = _roku_account_denied(token)
    if denied:
        return denied
    from core.roku_account import load_settings

    source = load_settings(_account_dir())["guide_url"]
    if not source:
        return jsonify({"ok": False, "error": "No guide URL is set in MasterChief."}), 404
    return _guide_listings_response("account-guide", source)


@roku_bp.route("/api/roku/account/<token>/guide/schedule", methods=["GET"])
def api_roku_account_app_guide_schedule(token):
    denied = _roku_account_denied(token)
    if denied:
        return denied
    from core.roku_account import load_settings

    source = load_settings(_account_dir())["guide_url"]
    if not source:
        return jsonify({"ok": False, "error": "No guide URL is set in MasterChief."}), 404
    try:
        window = _guide_grid_request(request.args)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return _guide_listings_response("account-guide", source, window=window)


# -- Live TV view: Developer Mode screenshots and a web remote (only runs while the web page asks) --
def _mirror_dir() -> Path:
    return Path(current_app.root_path) / "data" / "roku_mirror"


def _suggested_mirror_device() -> str:
    from core.roku_account import load_devices

    devices = sorted(load_devices(_account_dir()).values(), key=lambda d: d.get("last_seen", 0), reverse=True)
    return next((str(d.get("ip")) for d in devices if d.get("ip")), "")


def _mirror_target():
    """Return (address, password) for the saved Roku, or a ready error response."""
    from core.roku_mirror import load_settings

    try:
        if not get_roku_settings()["enabled"]:
            return None, (jsonify({"ok": False, "error": "The private Roku feature is switched off."}), 409)
    except (OSError, ValueError) as exc:
        return None, (jsonify({"ok": False, "error": str(exc)}), 500)
    saved = load_settings(_mirror_dir())
    if not saved["device"]:
        return None, (jsonify({"ok": False, "error": "Save the Roku IP address for the Live TV view first."}), 400)
    try:
        address, _ = _private_device_address(saved["device"], 80, "Live TV view")
    except _DeviceAddressError as exc:
        return None, (jsonify({"ok": False, "error": str(exc)}), 400)
    return (str(address), saved["password"]), None


@roku_bp.route("/api/roku/mirror/settings", methods=["GET", "POST"])
def api_roku_mirror_settings():
    """Show or save the Roku IP and Developer Mode password used by the Live TV view (password is never returned)."""
    denied = _admin_response()
    if denied:
        return denied
    from core.roku_mirror import load_settings, save_settings

    saved = load_settings(_mirror_dir())
    if request.method == "POST":
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"ok": False, "error": "Send the Live TV view settings as JSON."}), 400
        try:
            address, _ = _private_device_address(payload.get("device"), 80, "Live TV view")
        except _DeviceAddressError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        password = payload.get("password")
        password = password if isinstance(password, str) and password else saved["password"]
        if payload.get("forget_password"):
            password = ""
        if len(password) > 128:
            return jsonify({"ok": False, "error": "That password is too long."}), 400
        try:
            saved = save_settings(str(address), password, _mirror_dir())
        except OSError:
            current_app.logger.exception("Could not save Live TV view settings")
            return jsonify({"ok": False, "error": "Could not save the Live TV view settings."}), 500
    return jsonify({
        "ok": True,
        "device": saved["device"],
        "password_saved": bool(saved["password"]),
        "suggested_device": _suggested_mirror_device(),
    })


@roku_bp.route("/api/roku/mirror/screenshot", methods=["GET"])
def api_roku_mirror_screenshot():
    denied = _admin_response()
    if denied:
        return denied
    from core.roku_mirror import MirrorError, shared_client

    target, error = _mirror_target()
    if error:
        return error
    address, password = target
    if not password:
        return jsonify({"ok": False, "error": "Save the Roku Developer Mode password for the Live TV view first."}), 400
    try:
        data, content_type, captured = shared_client().screenshot(address, password)
    except MirrorError as exc:
        return jsonify({"ok": False, "error": str(exc)}), exc.status
    response = Response(data, mimetype=content_type)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Captured-At"] = str(int(captured * 1000))
    return response


@roku_bp.route("/api/roku/mirror/launch", methods=["POST"])
def api_roku_mirror_launch():
    """Launch the installed sideloaded app without starting the live screenshot loop."""
    denied = _admin_response()
    if denied:
        return denied
    from core.roku_mirror import MirrorError, shared_client

    target, error = _mirror_target()
    if error:
        return error
    try:
        shared_client().launch(target[0])
    except MirrorError as exc:
        return jsonify({"ok": False, "error": str(exc)}), exc.status
    return jsonify({"ok": True, "message": "Launch requested. Allow the app to load, then press Start live view."})


@roku_bp.route("/api/roku/mirror/key", methods=["POST"])
def api_roku_mirror_key():
    """Press one remote button, or type text, on the saved Roku through ECP."""
    denied = _admin_response()
    if denied:
        return denied
    from core.roku_mirror import MirrorError, key_paths, shared_client

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "Send the remote button as JSON."}), 400
    try:
        paths = key_paths(str(payload.get("key") or ""), str(payload.get("text") or ""))
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    target, error = _mirror_target()
    if error:
        return error
    try:
        shared_client().press(target[0], paths)
    except MirrorError as exc:
        return jsonify({"ok": False, "error": str(exc)}), exc.status
    return jsonify({"ok": True})
