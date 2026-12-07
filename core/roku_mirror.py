"""Live TV view for the Roku web tools: Developer Mode screenshots plus ECP remote keys.

The Roku's IP and Developer Mode password are saved under ``data/roku_mirror`` (git-ignored) so the web
mirror can refresh without asking each time. Screenshots are shared and rate limited: however many
browsers watch, the TV is asked for at most one screenshot per ``MIN_CAPTURE_INTERVAL`` seconds.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Optional
from urllib.parse import quote
from xml.etree import ElementTree

import requests

PROJECT_ROOT = Path(__file__).resolve().parents[1]
MIRROR_DATA_DIR = PROJECT_ROOT / "data" / "roku_mirror"
MIN_CAPTURE_INTERVAL = 0.9
MAX_SCREENSHOT_BYTES = 8 * 1024 * 1024
MAX_TEXT_LENGTH = 64
REMOTE_KEYS = {
    "Home", "Back", "Up", "Down", "Left", "Right", "Select", "Info", "Rev", "Fwd", "Play",
    "InstantReplay", "Backspace", "Search", "Enter", "VolumeUp", "VolumeDown", "VolumeMute", "PowerOn",
}
_IMAGE_PATH = re.compile(r"""(/?pkgs/dev\.(?:jpg|png)[^"'\s<>]*)""", re.IGNORECASE)
logger = logging.getLogger(__name__)


class MirrorError(RuntimeError):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def _settings_file(data_dir: Path) -> Path:
    return Path(data_dir) / "settings.json"


def load_settings(data_dir: Path = MIRROR_DATA_DIR) -> dict:
    try:
        saved = json.loads(_settings_file(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    if not isinstance(saved, dict):
        saved = {}
    return {"device": str(saved.get("device") or ""), "password": str(saved.get("password") or "")}


def save_settings(device: str, password: str, data_dir: Path = MIRROR_DATA_DIR) -> dict:
    path = _settings_file(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"device": device, "password": password}), encoding="utf-8")
    if os.name != "nt":
        os.chmod(temporary, 0o600)
    temporary.replace(path)
    return load_settings(data_dir)


def key_paths(key: str = "", text: str = "") -> list[str]:
    """ECP keypress paths for one remote button or for typing text (one Lit_ press per character)."""
    if text:
        if len(text) > MAX_TEXT_LENGTH:
            raise ValueError(f"Send at most {MAX_TEXT_LENGTH} characters at a time.")
        return [f"keypress/Lit_{quote(char, safe='')}" for char in text]
    if key not in REMOTE_KEYS:
        raise ValueError("Unknown remote button.")
    return [f"keypress/{key}"]


class MirrorClient:
    """Shares one rate-limited screenshot between all viewers and reuses the Digest-authenticated session."""

    def __init__(self, session: Optional[requests.Session] = None, clock=time.monotonic):
        self._session = session
        self._clock = clock
        self._lock = threading.Lock()
        self._auth_key = None
        self._auth = None
        self._frame = None

    def _client(self) -> requests.Session:
        if self._session is None:
            self._session = requests.Session()
            self._session.trust_env = False
        return self._session

    def _digest(self, address: str, password: str):
        if self._auth_key != (address, password):
            self._auth_key = (address, password)
            self._auth = requests.auth.HTTPDigestAuth("rokudev", password)
        return self._auth

    def screenshot(self, address: str, password: str) -> tuple[bytes, str, float]:
        """Return (image bytes, content type, wall-clock capture time), capturing a new frame only when due."""
        with self._lock:
            now = self._clock()
            frame = self._frame
            if frame and frame["key"] == (address, password) and now - frame["at"] < MIN_CAPTURE_INTERVAL:
                return frame["data"], frame["type"], frame["captured"]
            data, content_type = self._capture(address, password)
            self._frame = {"key": (address, password), "at": self._clock(), "data": data,
                           "type": content_type, "captured": time.time()}
            return data, content_type, self._frame["captured"]

    def _capture(self, address: str, password: str) -> tuple[bytes, str]:
        session, auth = self._client(), self._digest(address, password)
        base = f"http://{address}"
        try:
            inspect = session.post(
                f"{base}/plugin_inspect", auth=auth, timeout=(3, 15), allow_redirects=False,
                files={"mysubmit": (None, "Screenshot"), "archive": ("", b"")},
            )
            if inspect.status_code in (401, 403):
                raise MirrorError("The Roku rejected the Developer Mode password.", 401)
            if inspect.status_code != 200:
                raise MirrorError(f"The Roku could not take a screenshot (HTTP {inspect.status_code}).")
            match = _IMAGE_PATH.search(inspect.text or "")
            if not match:
                raise MirrorError(self._screenshot_unavailable(session, address), 409)
            image = session.get(f"{base}/{match.group(1).lstrip('/')}", auth=auth, timeout=(3, 15),
                                allow_redirects=False)
        except requests.Timeout:
            raise MirrorError("The Roku did not answer in time. Confirm it is on and awake.", 504) from None
        except requests.RequestException:
            raise MirrorError("Could not reach the Roku Developer page. Check the IP address and Developer Mode.") from None
        if image.status_code != 200 or not image.content:
            raise MirrorError(f"The Roku screenshot could not be downloaded (HTTP {image.status_code}).")
        if len(image.content) > MAX_SCREENSHOT_BYTES:
            raise MirrorError("The Roku screenshot was unexpectedly large.")
        content_type = "image/png" if image.content[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
        return image.content, content_type

    def _screenshot_unavailable(self, session: requests.Session, address: str) -> str:
        try:
            response = session.get(f"http://{address}:8060/query/active-app", timeout=(3, 3), allow_redirects=False)
            response.raise_for_status()
            active = ElementTree.fromstring(response.content)
        except (requests.RequestException, ElementTree.ParseError) as exc:
            logger.warning("Could not check Roku state after screenshot failure (%s)", type(exc).__name__)
            return ("The Roku did not return a screenshot, and its active app could not be checked. "
                    "Confirm the sideloaded MasterChief app is open and dismiss any screensaver, then try again.")
        if active.find("screensaver") is not None:
            return ("The Roku screensaver is active. Click Open app on Roku or dismiss it with the physical remote, "
                    "then press Start live view again.")
        app = active.find("app")
        if app is not None and app.get("id") == "dev":
            return ("The sideloaded app is already open, but Roku could not capture its screen. "
                    "Return to the app's browsing screen and try Start live view again.")
        return ("Open the sideloaded MasterChief app using Open app on Roku, then press Start live view again. "
                "Roku Developer Mode only captures sideloaded apps.")

    def press(self, address: str, paths: list[str], session: Optional[requests.Session] = None) -> None:
        self._send_ecp(address, paths, session)

    def launch(self, address: str) -> None:
        self._send_ecp(address, ["launch/dev"])

    def _send_ecp(self, address: str, paths: list[str], session: Optional[requests.Session] = None) -> None:
        # Remote commands must not wait behind a screenshot in progress.
        owns_session = session is None
        if session is None:
            session = requests.Session()
            session.trust_env = False
        try:
            for path in paths:
                response = session.post(f"http://{address}:8060/{path}", timeout=(3, 5), allow_redirects=False)
                if response.status_code == 403:
                    raise MirrorError("The Roku blocked remote control. On the Roku set Settings > System > Advanced "
                                      "system settings > Control by mobile apps > Network access to Default or Permissive.")
                if path == "launch/dev" and response.status_code == 404:
                    raise MirrorError("No sideloaded app is installed on this Roku. Install MasterChief from the Builder first.", 404)
                if response.status_code not in (200, 202, 204):
                    raise MirrorError(f"The Roku rejected the remote command (HTTP {response.status_code}).")
        except requests.Timeout:
            raise MirrorError("The Roku did not answer in time.", 504) from None
        except requests.RequestException:
            raise MirrorError("Could not reach the Roku on port 8060.") from None
        finally:
            if owns_session:
                session.close()


_shared = MirrorClient()


def shared_client() -> MirrorClient:
    return _shared
