"""Roku Studio: user-editable branding, Explore panel layout, and custom categories.

Settings live in ``data/roku_studio.json`` and are applied every time the Roku
package is (re)built. Custom category rules are evaluated here at build time;
the device only receives category names and the titles tagged with them.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

BUILTIN_ROWS = [
    "About Me", "Help", "Web Tools Links", "Search", "Continue Watching", "All Channels", "Favorites",
    "Multi-View Slots", "Favorite Categories", "Playlists", "Controls", "Live TV",
    "Movies", "Series", "TV Shows", "All Categories", "Other / Unclassified", "Networks", "Years", "Genres",
]
CONTENT_TYPES = ("live", "movies", "series")
BACKGROUNDS = ("starfield", "nebula", "aurora", "ocean", "sunset", "carbon", "curtain", "geometric", "plain")
MAX_CATEGORIES = 40
MAX_RULE_ITEMS = 200
MAX_PICKED_URLS = 2000
_HEX = re.compile(r"#?([0-9A-Fa-f]{6})")
# Intro animation: canvas scenes for the web splash (static/js/mc_splash.js); the TV keeps its glitch intro unless an MP4 is uploaded.
WEB_SPLASH_STYLES = ("none", "random", "cinema", "hyperspace", "matrix", "neon", "particles",
                     "lightning", "shatter", "vortex", "forge", "synthwave", "hologram")
_LEGACY_SPLASH_STYLES = {"glitch": "cinema", "fade": "neon", "zoom": "hyperspace", "slide": "hyperspace", "typewriter": "matrix"}
WEB_SPLASH_TARGETS = ("roku_web", "masterchief")
WEB_SPLASH_EFFECTS = ("letterbox", "vignette", "grain", "scanlines")
WEB_SPLASH_FREQUENCIES = ("session", "daily", "always")
WEB_SPLASH_SPEEDS = (0.5, 2.0)
INTRO_VIDEO_DIR = Path(__file__).resolve().parents[1] / "data" / "roku_intro"
INTRO_VIDEO_MAX_BYTES = 20 * 1024 * 1024
_INTRO_VIDEO_NAME = re.compile(r"[0-9a-f]{16}\.mp4")


def default_intro() -> dict:
    return {
        "web_style": "none", "web_targets": [], "roku_video": "",
        # Blank text/colours fall back to the Studio title, tagline, accent and the scene's own background.
        "web_title": "", "web_tagline": "", "web_accent": "", "web_background": "",
        "web_speed": 1.0, "web_sound": True, "web_effects": [], "web_frequency": "session",
    }


def _optional_hex(value, label: str) -> str:
    value = str(value or "").strip()
    if not value:
        return ""
    match = _HEX.fullmatch(value)
    if not match:
        raise ValueError(f"{label} must be a hex color such as #4FC3F7.")
    return "#" + match.group(1).upper()


def normalize_intro(raw) -> dict:
    if raw is None:
        return default_intro()
    if not isinstance(raw, dict):
        raise ValueError("Intro animation settings must be an object.")
    try:
        speed = round(float(raw.get("web_speed", 1.0)), 2)
    except (TypeError, ValueError):
        raise ValueError("Splash speed must be a number.") from None
    if not WEB_SPLASH_SPEEDS[0] <= speed <= WEB_SPLASH_SPEEDS[1]:
        raise ValueError(f"Splash speed must be between {WEB_SPLASH_SPEEDS[0]}x and {WEB_SPLASH_SPEEDS[1]}x.")
    effects = raw.get("web_effects") or []
    if not isinstance(effects, list):
        raise ValueError("Splash effects must be a list.")
    frequency = str(raw.get("web_frequency") or "session").strip().lower()
    if frequency not in WEB_SPLASH_FREQUENCIES:
        raise ValueError(f"Splash frequency must be one of: {', '.join(WEB_SPLASH_FREQUENCIES)}.")
    options = {
        "web_title": _text(raw.get("web_title", ""), 40, "Splash title"),
        "web_tagline": _text(raw.get("web_tagline", ""), 60, "Splash tagline"),
        "web_accent": _optional_hex(raw.get("web_accent"), "Splash accent"),
        "web_background": _optional_hex(raw.get("web_background"), "Splash background"),
        "web_speed": speed,
        "web_sound": raw.get("web_sound", True) is not False,
        "web_effects": [e for e in WEB_SPLASH_EFFECTS if e in effects],
        "web_frequency": frequency,
    }
    style = str(raw.get("web_style") or "none").strip().lower()
    style = _LEGACY_SPLASH_STYLES.get(style, style)
    if style not in WEB_SPLASH_STYLES:
        raise ValueError(f"Web splash style must be one of: {', '.join(WEB_SPLASH_STYLES)}.")
    targets = raw.get("web_targets") or []
    if not isinstance(targets, list):
        raise ValueError("Web splash targets must be a list.")
    targets = [t for t in WEB_SPLASH_TARGETS if t in targets]
    video = str(raw.get("roku_video") or "").strip()
    if video and not _INTRO_VIDEO_NAME.fullmatch(video):
        raise ValueError("Unknown Roku intro video.")
    return {"web_style": style, "web_targets": targets, "roku_video": video, **options}


def is_mp4(head: bytes) -> bool:
    return len(head) >= 12 and head[4:8] == b"ftyp"


def intro_video_file(studio: dict | None, video_dir: Path | None = None) -> Path | None:
    """The uploaded TV intro video, or None when the built-in intro should play."""
    name = ((studio or {}).get("intro") or {}).get("roku_video") or ""
    if not _INTRO_VIDEO_NAME.fullmatch(name):
        return None
    path = Path(video_dir or INTRO_VIDEO_DIR) / name
    return path if path.is_file() else None


def save_intro_video(data: bytes, video_dir: Path | None = None, keep: str = "") -> str:
    """Store an uploaded MP4 and delete older uploads other than ``keep`` (the saved one)."""
    import secrets

    if not data:
        raise ValueError("Choose an MP4 video to upload.")
    if len(data) > INTRO_VIDEO_MAX_BYTES:
        raise ValueError("Intro videos must be 20 MiB or smaller so the Roku package stays installable.")
    if not is_mp4(data[:12]):
        raise ValueError("The intro video must be an MP4 file (H.264 video with AAC audio plays on every Roku).")
    directory = Path(video_dir or INTRO_VIDEO_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    for old in directory.glob("*.mp4"):
        if old.name != keep:
            old.unlink(missing_ok=True)
    name = secrets.token_hex(8) + ".mp4"
    (directory / name).write_bytes(data)
    return name


def default_studio() -> dict:
    return {
        "title": "MASTERCHIEF CINEMA",
        "tagline": "ECHO STARLITE EDITION",
        "accent": "",
        "background": "starfield",
        "explore_rows": [],
        "hidden_rows": [],
        "categories": [],
        "intro": default_intro(),
    }


def _text(value, limit: int, field: str) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) > limit:
        raise ValueError(f"{field} must be {limit} characters or fewer.")
    return text


def _string_list(value, limit: int, field: str, item_limit: int = 200) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{field} must be a list.")
    items = []
    for item in value:
        text = str(item or "").strip()
        if text and text not in items:
            if len(text) > item_limit:
                raise ValueError(f"{field} entries must be {item_limit} characters or fewer.")
            items.append(text)
    if len(items) > limit:
        raise ValueError(f"{field} can hold at most {limit} entries.")
    return items


def normalize_category(raw) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("Each custom category must be an object.")
    name = _text(raw.get("name"), 40, "Category name")
    if not name:
        raise ValueError("Every custom category needs a name.")
    if name in BUILTIN_ROWS:
        raise ValueError(f'"{name}" is a built-in Explore row. Pick another category name.')
    types = [t for t in _string_list(raw.get("types"), 3, "Content types") if t in CONTENT_TYPES]
    category = {
        "name": name,
        "groups": _string_list(raw.get("groups"), MAX_RULE_ITEMS, "Groups", 300),
        "keywords": list(dict.fromkeys(k.lower() for k in _string_list(raw.get("keywords"), MAX_RULE_ITEMS, "Keywords", 80))),
        "types": types,
        "urls": _string_list(raw.get("urls"), MAX_PICKED_URLS, "Picked titles", 2048),
    }
    return category


def normalize_studio(raw) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("Studio settings must be a JSON object.")
    studio = default_studio()
    studio["title"] = _text(raw.get("title", studio["title"]), 40, "Title") or default_studio()["title"]
    studio["tagline"] = _text(raw.get("tagline", studio["tagline"]), 60, "Tagline")
    accent = str(raw.get("accent") or "").strip()
    if accent:
        match = _HEX.fullmatch(accent)
        if not match:
            raise ValueError("Accent color must be a hex color such as #4FC3F7.")
        accent = "#" + match.group(1).upper()
    studio["accent"] = accent
    background = str(raw.get("background") or "starfield").strip().lower()
    if background not in BACKGROUNDS:
        raise ValueError("Background must be starfield or plain.")
    studio["background"] = background
    categories_raw = raw.get("categories") or []
    if not isinstance(categories_raw, list):
        raise ValueError("Custom categories must be a list.")
    if len(categories_raw) > MAX_CATEGORIES:
        raise ValueError(f"You can create at most {MAX_CATEGORIES} custom categories.")
    categories, names = [], set()
    for item in categories_raw:
        category = normalize_category(item)
        if category["name"].lower() in names:
            raise ValueError(f'Two custom categories are named "{category["name"]}".')
        names.add(category["name"].lower())
        categories.append(category)
    studio["categories"] = categories
    studio["explore_rows"] = _string_list(raw.get("explore_rows"), 400, "Explore rows", 300)
    studio["hidden_rows"] = _string_list(raw.get("hidden_rows"), 400, "Hidden rows", 300)
    studio["intro"] = normalize_intro(raw.get("intro"))
    return studio


def load_studio(path: Path) -> dict:
    path = Path(path)
    if not path.is_file():
        return default_studio()
    try:
        return normalize_studio(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, json.JSONDecodeError):
        return default_studio()


def save_studio(path: Path, raw) -> dict:
    studio = normalize_studio(raw)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(studio, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)
    return studio


def category_matches(entry: dict, content_type: str, category: dict) -> bool:
    """Hand-picked URLs always match; otherwise every rule that is set must match."""
    if entry.get("url") in category.get("_url_set", category.get("urls") or ()):
        return True
    groups, keywords, types = category.get("groups"), category.get("keywords"), category.get("types")
    if not (groups or keywords or types):
        return False
    if groups and entry.get("group") not in groups and entry.get("category") not in groups:
        return False
    if types and content_type not in types:
        return False
    if keywords:
        title = str(entry.get("title") or "").lower()
        if not any(keyword in title for keyword in keywords):
            return False
    return True


def prepare_categories(studio: dict | None) -> list[dict]:
    """Return categories with set-based lookups for fast matching over large playlists."""
    prepared = []
    for category in (studio or {}).get("categories") or []:
        prepared.append({
            **category,
            "groups": set(category.get("groups") or ()),
            "_url_set": set(category.get("urls") or ()),
        })
    return prepared


def device_config(studio: dict | None) -> dict:
    """The subset of Studio settings the Roku app reads from app_config.json."""
    studio = studio or default_studio()
    accent = studio.get("accent") or ""
    return {
        "title": studio.get("title") or default_studio()["title"],
        "tagline": studio.get("tagline") or "",
        "accent": f"0x{accent.lstrip('#')}FF" if accent else "",
        "background": studio.get("background") or "starfield",
        "custom_categories": [c["name"] for c in studio.get("categories") or []],
        "explore_rows": list(studio.get("explore_rows") or []),
        "hidden_rows": list(studio.get("hidden_rows") or []),
    }


class LibraryCache:
    """Caches the parsed saved playlist (with browse + IMDb data) for the Studio browser."""

    def __init__(self, ttl_seconds: int = 600):
        self.ttl = ttl_seconds
        self._lock = threading.Lock()
        self._items: list[dict] | None = None
        self._groups: list[dict] = []
        self._loaded_at = 0.0

    def invalidate(self) -> None:
        with self._lock:
            self._items = None

    def get(self, build_root: Path) -> tuple[list[dict], list[dict]]:
        with self._lock:
            if self._items is not None and time.time() - self._loaded_at < self.ttl:
                return self._items, self._groups
            from core.roku_app import load_latest_saved_playlist
            from core.roku_playlist import roku_browse_metadata

            entries = load_latest_saved_playlist(build_root)
            try:
                from core.roku_imdb import load_imdb_index, match_imdb
                imdb_index = load_imdb_index()
            except Exception:
                imdb_index = None
            items, counts = [], {}
            for index, entry in enumerate(entries):
                meta = roku_browse_metadata(entry)
                content_type = meta.get("content_type") or ""
                imdb = match_imdb(entry, content_type, imdb_index) if imdb_index else None
                group = entry.get("group") or "Uncategorized"
                counts[group] = counts.get(group, 0) + 1
                items.append({
                    "id": index,
                    "title": entry.get("title") or "",
                    "group": group,
                    "category": entry.get("category") or "",
                    "type": content_type,
                    "year": meta.get("year") or "",
                    "rating": imdb["rating"] if imdb else None,
                    "imdb_id": imdb["id"] if imdb else "",
                    "logo": entry.get("logo") or "",
                    "url": entry.get("url") or "",
                    "_search": (entry.get("title") or "").lower(),
                    "_entry": entry,
                })
            self._items = items
            self._groups = sorted(
                ({"name": name, "count": count} for name, count in counts.items()),
                key=lambda g: g["name"].lower(),
            )
            self._loaded_at = time.time()
            return self._items, self._groups


def latest_build_config(build_root: Path) -> tuple[dict, bytes]:
    """Return the newest build's app_config.json and custom logo so Studio can rebuild without the wizard."""
    root = Path(build_root)
    candidates = []
    if root.is_dir():
        for project_dir in root.iterdir():
            config_path = project_dir / "data" / "app_config.json"
            if project_dir.is_dir() and not project_dir.is_symlink() and config_path.is_file():
                candidates.append((config_path.stat().st_mtime_ns, project_dir, config_path))
    for _, project_dir, config_path in sorted(candidates, reverse=True):
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if not isinstance(config, dict) or not config.get("bundle_id"):
            continue
        logo = b""
        logo_path = project_dir / "images" / "custom_logo.png"
        if config.get("custom_logo") and logo_path.is_file():
            logo = logo_path.read_bytes()
        return config, logo
    raise FileNotFoundError("No previous Roku build was found. Build the app once in the Builder first.")


def public_item(item: dict) -> dict:
    return {key: value for key, value in item.items() if not key.startswith("_")}


def search_library(items: list[dict], query: str = "", group: str = "", content_type: str = "",
                   sort: str = "", offset: int = 0, limit: int = 100) -> tuple[int, list[dict]]:
    query = (query or "").strip().lower()
    results = [
        item for item in items
        if (not query or query in item["_search"])
        and (not group or item["group"] == group)
        and (not content_type or item["type"] == content_type)
    ]
    if sort == "title":
        results.sort(key=lambda item: item["_search"])
    elif sort == "rating":
        results.sort(key=lambda item: (item["rating"] is None, -(item["rating"] or 0)))
    elif sort == "year":
        results.sort(key=lambda item: str(item["year"] or "0"), reverse=True)
    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))
    return len(results), [public_item(item) for item in results[offset:offset + limit]]


def preview_category(items: list[dict], raw_category: dict, limit: int = 24) -> tuple[int, list[dict]]:
    category = prepare_categories({"categories": [normalize_category(raw_category)]})[0]
    matched = [item for item in items if category_matches(item["_entry"], item["type"], category)]
    return len(matched), [public_item(item) for item in matched[:limit]]
