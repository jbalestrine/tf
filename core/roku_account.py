"""Roku app accounts: subscription mode, trial length, registration keys, checked-in devices, and build updates.

Everything is stored as JSON under ``data/roku_account`` (git-ignored). Subscription mode starts switched off,
so every Roku has open access until an administrator turns it on in the web app.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import secrets
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ACCOUNT_DATA_DIR = PROJECT_ROOT / "data" / "roku_account"
MAX_TRIAL_DAYS = 999999
DEFAULT_SETTINGS = {"subscription_mode": False, "trial_days": MAX_TRIAL_DAYS, "guide_url": ""}
KEY_PREFIX = "MCTV"
_KEY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_KEY_PATTERN = re.compile(rf"{KEY_PREFIX}-[{_KEY_ALPHABET}]{{4}}-[{_KEY_ALPHABET}]{{4}}-[{_KEY_ALPHABET}]{{4}}")
_DEVICE_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{8,64}")
_BUILD_ID_PATTERN = re.compile(r"\d{8}\.\d{6}")
_UNSAFE_XML = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
MAX_DEVICES = 200
MAX_KEYS = 1000
DEVICE_INFO_TTL_SECONDS = 24 * 3600
DEVICE_INFO_FIELDS = {
    "wifi-mac": "wifi_mac",
    "ethernet-mac": "ethernet_mac",
    "serial-number": "serial",
    "model-name": "model_name",
    "model-number": "model_number",
    "friendly-device-name": "friendly_name",
    "software-version": "software_version",
    "network-type": "network_type",
}
_lock = threading.Lock()


def _read(path: Path, default):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


def _write(path: Path, data) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
    if os.name != "nt":
        os.chmod(temporary, 0o600)
    temporary.replace(path)


# ── Settings ──
def load_settings(data_dir: Path = ACCOUNT_DATA_DIR) -> dict:
    saved = _read(Path(data_dir) / "settings.json", {})
    settings = dict(DEFAULT_SETTINGS)
    if isinstance(saved.get("subscription_mode"), bool):
        settings["subscription_mode"] = saved["subscription_mode"]
    if isinstance(saved.get("trial_days"), int) and 1 <= saved["trial_days"] <= MAX_TRIAL_DAYS:
        settings["trial_days"] = saved["trial_days"]
    if isinstance(saved.get("guide_url"), str):
        settings["guide_url"] = saved["guide_url"]
    return settings


def validate_guide_url(url: str) -> str:
    url = str(url or "").strip()
    if url and (not re.match(r"https?://[^\s/@]+(?:/\S*)?$", url, re.IGNORECASE) or len(url) > 2048):
        raise ValueError("The guide URL must be an http:// or https:// XMLTV address without spaces or sign-in details.")
    return url


def save_settings(changes: dict, data_dir: Path = ACCOUNT_DATA_DIR) -> dict:
    """Apply validated changes; omitted fields keep their saved values."""
    if not isinstance(changes, dict):
        raise ValueError("Settings must be an object.")
    with _lock:
        settings = load_settings(data_dir)
        if "subscription_mode" in changes:
            if not isinstance(changes["subscription_mode"], bool):
                raise ValueError("subscription_mode must be true or false.")
            settings["subscription_mode"] = changes["subscription_mode"]
        if "trial_days" in changes:
            days = changes["trial_days"]
            if isinstance(days, str) and days.strip().isdigit():
                days = int(days.strip())
            if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= MAX_TRIAL_DAYS:
                raise ValueError(f"Trial length must be a whole number of days from 1 to {MAX_TRIAL_DAYS}.")
            settings["trial_days"] = days
        if "guide_url" in changes:
            settings["guide_url"] = validate_guide_url(changes["guide_url"])
        _write(Path(data_dir) / "settings.json", settings)
    return settings


# ── Registration keys ──
def normalize_key(value: str) -> str:
    """Accept keys typed with any case, spaces, or missing dashes."""
    compact = re.sub(r"[^A-Za-z0-9]", "", str(value or "")).upper()
    if compact.startswith(KEY_PREFIX):
        compact = compact[len(KEY_PREFIX):]
    if len(compact) != 12:
        return ""
    key = f"{KEY_PREFIX}-{compact[0:4]}-{compact[4:8]}-{compact[8:12]}"
    return key if _KEY_PATTERN.fullmatch(key) else ""


def generate_key() -> str:
    parts = ["".join(secrets.choice(_KEY_ALPHABET) for _ in range(4)) for _ in range(3)]
    return f"{KEY_PREFIX}-" + "-".join(parts)


def mask_key(key: str) -> str:
    return f"{KEY_PREFIX}-****-****-{key[-4:]}" if key else ""


def load_keys(data_dir: Path = ACCOUNT_DATA_DIR) -> dict:
    keys = _read(Path(data_dir) / "keys.json", {})
    return {k: v for k, v in keys.items() if _KEY_PATTERN.fullmatch(k) and isinstance(v, dict)}


def create_keys(count: int, note: str = "", data_dir: Path = ACCOUNT_DATA_DIR, now: Optional[float] = None) -> list[str]:
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 50:
        raise ValueError("Create between 1 and 50 keys at a time.")
    note = str(note or "").strip()[:80]
    now = time.time() if now is None else now
    with _lock:
        keys = load_keys(data_dir)
        if len(keys) + count > MAX_KEYS:
            raise ValueError(f"At most {MAX_KEYS} registration keys can be stored; delete unused keys first.")
        created = []
        while len(created) < count:
            key = generate_key()
            if key not in keys:
                keys[key] = {"created": int(now), "note": note, "revoked": False, "device": "", "activated": 0}
                created.append(key)
        _write(Path(data_dir) / "keys.json", keys)
    return created


def update_key(key: str, action: str, data_dir: Path = ACCOUNT_DATA_DIR) -> Optional[dict]:
    """revoke / restore / release (unbind its device) / delete. Returns the updated record, or None if deleted."""
    key = normalize_key(key)
    if action not in {"revoke", "restore", "release", "delete"}:
        raise ValueError("Unknown key action.")
    with _lock:
        keys = load_keys(data_dir)
        if key not in keys:
            raise KeyError("Registration key was not found.")
        record = keys[key]
        devices = _read(Path(data_dir) / "devices.json", {})
        if action in {"release", "delete"} and record.get("device") in devices:
            devices[record["device"]]["key"] = ""
            _write(Path(data_dir) / "devices.json", devices)
        if action == "delete":
            del keys[key]
            record = None
        elif action == "release":
            record.update(device="", activated=0)
        else:
            record["revoked"] = action == "revoke"
        _write(Path(data_dir) / "keys.json", keys)
    return record


# ── Devices ──
def valid_device_id(device_id: str) -> bool:
    return bool(_DEVICE_ID_PATTERN.fullmatch(str(device_id or "")))


def load_devices(data_dir: Path = ACCOUNT_DATA_DIR) -> dict:
    devices = _read(Path(data_dir) / "devices.json", {})
    return {k: v for k, v in devices.items() if valid_device_id(k) and isinstance(v, dict)}


def private_lan_address(address: str) -> str:
    try:
        ip = ipaddress.ip_address(str(address or "").strip())
    except ValueError:
        return ""
    if ip.version != 4 or not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified:
        return ""
    return str(ip)


def parse_device_info(content: bytes) -> dict:
    if not content or len(content) > 65536 or _UNSAFE_XML.search(content):
        raise ValueError("The Roku returned unusable device information.")
    root = ET.fromstring(content)
    info = {}
    for tag, name in DEVICE_INFO_FIELDS.items():
        node = root.find(tag)
        if node is not None and node.text and node.text.strip():
            info[name] = node.text.strip()[:80]
    return info


def fetch_device_info(address: str, session=None, timeout: float = 2.0) -> dict:
    """Read MAC addresses and serial number from the Roku's ECP device-info query (a read-only GET)."""
    address = private_lan_address(address)
    if not address:
        raise ValueError("Device details can only be read from a Roku on a private LAN address.")
    import requests

    session = session or requests
    response = session.get(f"http://{address}:8060/query/device-info", timeout=timeout, allow_redirects=False)
    if response.status_code == 403:
        raise PermissionError(
            "The Roku refused the request. Set Settings > System > Advanced system settings > "
            "Control by mobile apps > Network access to Default or Permissive."
        )
    response.raise_for_status()
    return parse_device_info(response.content[:65537])


def _clean(value, limit: int = 80) -> str:
    return re.sub(r"[\x00-\x1f]", "", str(value or "")).strip()[:limit]


def record_checkin(
    device_id: str,
    report: dict,
    address: str,
    data_dir: Path = ACCOUNT_DATA_DIR,
    now: Optional[float] = None,
    lookup: Optional[Callable[[str], dict]] = None,
) -> dict:
    """Save a Roku check-in; refresh its MAC/serial over ECP when new, moved, or older than a day."""
    if not valid_device_id(device_id):
        raise ValueError("Device ID is invalid.")
    now = time.time() if now is None else now
    address = private_lan_address(address)
    with _lock:
        existing = load_devices(data_dir).get(device_id, {})
    needs_lookup = lookup is not None and address and (
        address != existing.get("ip")
        or not existing.get("hardware")
        or now - existing.get("hardware_checked", 0) > DEVICE_INFO_TTL_SECONDS
    )
    hardware, hardware_error = None, None
    if needs_lookup:
        try:
            hardware = lookup(address)
        except Exception as exc:  # A missing MAC never blocks the check-in.
            hardware_error = str(exc) if isinstance(exc, (PermissionError, ValueError)) else "The Roku did not answer the device-info request."
    with _lock:
        devices = load_devices(data_dir)
        device = devices.get(device_id) or {"first_seen": int(now), "key": ""}
        device.update(
            last_seen=int(now),
            ip=address or device.get("ip", ""),
            model=_clean(report.get("model")),
            os=_clean(report.get("os")),
            name=_clean(report.get("name")),
            build=_clean(report.get("build"), 20),
            channel=_clean(report.get("channel")),
        )
        if hardware is not None:
            device.update(hardware=hardware, hardware_checked=int(now), hardware_error="")
        elif hardware_error:
            device.update(hardware_checked=int(now), hardware_error=hardware_error)
        devices[device_id] = device
        if len(devices) > MAX_DEVICES:
            oldest = sorted(devices, key=lambda k: devices[k].get("last_seen", 0))[: len(devices) - MAX_DEVICES]
            for stale in oldest:
                devices.pop(stale, None)
        _write(Path(data_dir) / "devices.json", devices)
    return device


def forget_device(device_id: str, data_dir: Path = ACCOUNT_DATA_DIR) -> bool:
    with _lock:
        devices = load_devices(data_dir)
        device = devices.pop(device_id, None)
        if device is None:
            return False
        keys = load_keys(data_dir)
        if device.get("key") in keys and keys[device["key"]].get("device") == device_id:
            keys[device["key"]].update(device="", activated=0)
            _write(Path(data_dir) / "keys.json", keys)
        _write(Path(data_dir) / "devices.json", devices)
    return True


def register_device(device_id: str, key: str, data_dir: Path = ACCOUNT_DATA_DIR, now: Optional[float] = None) -> str:
    """Bind a registration key to a checked-in device. Returns the normalized key or raises ValueError."""
    now = time.time() if now is None else now
    key = normalize_key(key)
    if not key:
        raise ValueError(f"Registration keys look like {KEY_PREFIX}-XXXX-XXXX-XXXX.")
    with _lock:
        devices = load_devices(data_dir)
        if device_id not in devices:
            raise ValueError("This Roku has not checked in yet. Restart the app and try again.")
        keys = load_keys(data_dir)
        record = keys.get(key)
        if record is None:
            raise ValueError("That registration key was not found.")
        if record.get("revoked"):
            raise ValueError("That registration key has been turned off.")
        if record.get("device") and record["device"] != device_id:
            raise ValueError("That registration key is already used by another Roku.")
        previous = devices[device_id].get("key")
        if previous and previous != key and previous in keys and keys[previous].get("device") == device_id:
            keys[previous].update(device="", activated=0)
        record.update(device=device_id, activated=record.get("activated") or int(now))
        devices[device_id]["key"] = key
        _write(Path(data_dir) / "keys.json", keys)
        _write(Path(data_dir) / "devices.json", devices)
    return key


def device_status(device_id: str, device: dict, settings: dict, keys: dict, now: Optional[float] = None) -> dict:
    """Access state for one Roku: registered, open (subscriptions off), trial, or expired."""
    now = time.time() if now is None else now
    key = device.get("key") or ""
    record = keys.get(key)
    registered = bool(record and not record.get("revoked") and record.get("device") == device_id)
    trial_days = settings["trial_days"]
    days_used = max(0, int((now - device.get("first_seen", now)) // 86400))
    trial_left = max(0, trial_days - days_used)
    if registered:
        status, label = "registered", "Registered"
    elif not settings["subscription_mode"]:
        status, label = "open", "Open access (subscriptions are off)"
    elif trial_left > 0:
        status, label = "trial", f"Trial: {trial_left} day{'s' if trial_left != 1 else ''} left"
    else:
        status, label = "expired", "Trial ended"
    return {
        "status": status,
        "label": label,
        "subscription_mode": settings["subscription_mode"],
        "trial_days": trial_days,
        "trial_days_left": trial_left,
        "key": mask_key(key) if registered else "",
        "can_play": status != "expired",
    }


# ── Builds and updates ──
def new_build_id(now: Optional[float] = None) -> str:
    return time.strftime("%Y%m%d.%H%M%S", time.gmtime(time.time() if now is None else now))


def record_build(project_dir: Path, data_dir: Path = ACCOUNT_DATA_DIR) -> dict:
    """Remember the newest Roku package so checked-in apps can tell whether an update exists."""
    config = _read(Path(project_dir) / "data" / "app_config.json", {})
    build_id = str(config.get("build_id") or "")
    if not _BUILD_ID_PATTERN.fullmatch(build_id):
        return {}
    latest = {
        "build_id": build_id,
        "version": str(config.get("app_version") or ""),
        "channel_name": str(config.get("channel_name") or ""),
        "slug": Path(project_dir).name,
    }
    with _lock:
        current = _read(Path(data_dir) / "latest_build.json", {})
        if str(current.get("build_id") or "") <= build_id:
            _write(Path(data_dir) / "latest_build.json", latest)
            return latest
    return current


def latest_build(data_dir: Path = ACCOUNT_DATA_DIR) -> dict:
    return _read(Path(data_dir) / "latest_build.json", {})


def update_status(installed_build: str, data_dir: Path = ACCOUNT_DATA_DIR) -> dict:
    latest = latest_build(data_dir)
    newest = str(latest.get("build_id") or "")
    installed = installed_build if _BUILD_ID_PATTERN.fullmatch(str(installed_build or "")) else ""
    return {
        "installed": installed,
        "latest": newest,
        "available": bool(newest and installed and newest > installed),
    }
