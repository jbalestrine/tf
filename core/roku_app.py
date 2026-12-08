"""Package a complete SceneGraph Roku app from normalized playlist entries."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
import re
import shutil
import zipfile

from PIL import Image, ImageDraw, ImageFont


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ROKU_ROOT = PROJECT_ROOT / "roku"
ROKU_PLAYLIST_SHARD_SIZE = 500
ROKU_APP_VERSION = "1.1"
# The Roku reads guide.json into memory at startup, so keep the earliest listings within a fixed budget.
ROKU_GUIDE_MAX_BYTES = 4 * 1024 * 1024
ROKU_GUIDE_DESCRIPTION_CHARS = 160
ROKU_COLLECTIONS = (
    "XXX",
    "Sports",
    "UFC",
    "WWE",
    "Boxing",
    "NFL",
    "NBA",
    "MLB",
    "NHL",
    "Soccer",
    "Motorsports",
    "Tennis",
    "Cricket",
    "Rugby",
    "Golf",
    "Olympics",
    "Jackie Chan Films",
    "Transporter",
    "Two and a Half Men",
    "Lord of the Rings",
    "Batman",
    "The Big Bang Theory",
    "Curb Your Enthusiasm",
    "BBC Earth",
    "24/7 Channels",
    "HBO",
    "CINEMAX",
    "SHOWTIME",
    "STARZ",
    "NETFLIX",
    "NEWS CHANNELS",
    "Series",
)
ROKU_LOGO_COLORS = {
    "green": (35, 134, 54, 255),
    "blue": (31, 111, 235, 255),
    "red": (218, 54, 51, 255),
    "purple": (137, 87, 229, 255),
    "gold": (187, 128, 9, 255),
}


def project_slug(channel_name: str, build_id: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", channel_name.casefold()).strip("-") or "masterchief-roku"
    return f"{base[:45]}-{build_id[:8]}"


def _safe_manifest_text(value: str, field: str, limit: int = 80) -> str:
    value = re.sub(r"[\r\n=]", " ", str(value or "")).strip()
    if not value or len(value) > limit:
        raise ValueError(f"{field} must be between 1 and {limit} characters.")
    return value


def _validate_render_url(value: str) -> str:
    value = str(value or "").strip().rstrip("/")
    if not value:
        return ""
    from urllib.parse import urlsplit

    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Render app URL must be an HTTPS base URL without credentials, query, or fragment.")
    return value


def _validate_web_app_url(value: str) -> str:
    value = str(value or "").strip().rstrip("/")
    if not value:
        return ""
    from urllib.parse import urlsplit

    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
        or parsed.hostname.casefold() in {"localhost", "127.0.0.1", "::1"}
    ):
        raise ValueError(
            "Web app URL must be an HTTP(S) base URL reachable from the Roku, "
            "without credentials, path, query, or fragment. Use the computer's "
            "LAN address instead of localhost for a local server."
        )
    return value


def _logo_font(size: int) -> ImageFont.ImageFont:
    font_candidates = (
        Path(r"C:\Windows\Fonts\segoeuib.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    )
    for font_path in font_candidates:
        if font_path.is_file():
            return ImageFont.truetype(str(font_path), size)
    return ImageFont.load_default(size=size)


def _write_roku_logo(path: Path, size: tuple[int, int], text: str, color: tuple[int, int, int, int]) -> None:
    width, height = size
    image = Image.new("RGBA", size, (13, 17, 23, 255))
    draw = ImageDraw.Draw(image)
    inset_x = max(4, round(width * 0.04))
    inset_y = max(4, round(height * 0.08))
    draw.rounded_rectangle(
        (inset_x, inset_y, width - inset_x - 1, height - inset_y - 1),
        radius=round(height * 0.2),
        fill=color,
    )

    font_size = max(8, round(height * 0.46))
    font = _logo_font(font_size)
    bounds = draw.textbbox((0, 0), text, font=font)
    available_width = width - inset_x * 4
    while bounds[2] - bounds[0] > available_width and font_size > 8:
        font_size -= 1
        font = _logo_font(font_size)
        bounds = draw.textbbox((0, 0), text, font=font)
    text_width = bounds[2] - bounds[0]
    text_height = bounds[3] - bounds[1]
    x = (width - text_width) / 2 - bounds[0]
    y = (height - text_height) / 2 - bounds[1]
    draw.text((x, y), text, font=font, fill=(230, 237, 243, 255))
    image.save(path, format="PNG", optimize=True)


def _write_custom_logo(path: Path, content: bytes) -> None:
    if len(content) > 5 * 1024 * 1024:
        raise ValueError("Custom logo images must be 5 MiB or smaller.")
    try:
        with Image.open(BytesIO(content)) as source:
            if source.format not in {"PNG", "JPEG", "WEBP"}:
                raise ValueError("Custom logo must be a PNG, JPEG, or WebP image.")
            if source.width * source.height > 16_000_000:
                raise ValueError("Custom logo image dimensions are too large.")
            image = source.convert("RGBA")
            image.thumbnail((512, 512), Image.Resampling.LANCZOS)
            image.save(path, format="PNG", optimize=True)
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Custom logo image could not be read.") from exc


ROKU_WEB_LINKS = (
    ("MasterChief Home", "/", "Dashboard, Echo Chat and every tool"),
    ("Roku Builder", "/media/roku", "Load playlists and build this app"),
    ("Roku Studio", "/media/roku/studio", "Edit categories, branding and rows"),
    ("Multiview", "/media/roku/multiview", "Watch several streams and Send to TV"),
    ("Web IDE", "/web_ide", "Edit code in the browser"),
    ("Terraform Wizard", "/tf_wizard", "Generate infrastructure as code"),
    ("Azure CAF Generator", "/arm_creator", "Azure landing zone templates"),
    ("MasterChief Code UI", "/masterchief_code_ui", "Code assistant workspace"),
)


def _write_web_link_qr_codes(images_dir: Path, base_url: str) -> list[dict]:
    """Roku has no browser, so each web page gets a QR code to open it on a phone."""
    from core.roku_qr import write_qr_png

    links = []
    for index, (name, path, note) in enumerate(ROKU_WEB_LINKS):
        link = {"name": name, "path": path, "note": note, "url": "", "qr": ""}
        if base_url:
            link["url"] = base_url + path
            write_qr_png(images_dir / f"qr_{index}.png", link["url"], scale=8, border=4)
            link["qr"] = f"pkg:/images/qr_{index}.png"
        links.append(link)
    return links


def load_latest_saved_playlist(build_root: Path) -> list[dict]:
    """Load the most recently built non-empty playlist for one-click rebuilds."""
    root = Path(build_root).resolve()
    if not root.is_dir():
        raise FileNotFoundError("No saved Roku playlist is available. Load a playlist in the Builder first.")


    candidates = []
    for project_dir in root.iterdir():
        if project_dir.is_symlink() or not project_dir.is_dir():
            continue
        data_dir = project_dir / "data"
        if data_dir.is_symlink():
            continue
        playlist_path = data_dir / "channels.json"
        index_path = data_dir / "channels_index.json"
        if index_path.is_symlink() or (not index_path.is_file() and playlist_path.is_symlink()):
            continue
        resolved_data_dir = data_dir.resolve()
        if project_dir.resolve().parent != root or resolved_data_dir.parent != project_dir.resolve():
            continue
        source_path = index_path if index_path.is_file() else playlist_path
        if source_path.is_file() and source_path.stat().st_size:
            candidates.append((source_path.stat().st_mtime_ns, project_dir, source_path))

    for _, project_dir, source_path in sorted(candidates, reverse=True):
        try:
            playlist_data = json.loads(source_path.read_text(encoding="utf-8"))
            if source_path.name == "channels_index.json":
                shard_names = playlist_data.get("shards") if isinstance(playlist_data, dict) else None
                if not isinstance(shard_names, list) or not shard_names:
                    continue
                prefixes = playlist_data.get("prefixes")
                if not isinstance(prefixes, list):
                    prefixes = []
                playlist_data = []
                for shard_name in shard_names:
                    if not isinstance(shard_name, str) or not re.fullmatch(r"channels_[0-9]{4,}\.json", shard_name):
                        playlist_data = []
                        break
                    shard_path = project_dir / "data" / shard_name
                    if shard_path.is_symlink() or shard_path.resolve().parent != (project_dir / "data").resolve():
                        playlist_data = []
                        break
                    shard_items = json.loads(shard_path.read_text(encoding="utf-8"))
                    if not isinstance(shard_items, list):
                        playlist_data = []
                        break
                    playlist_data.extend(_expand_shard_entry(item, prefixes) for item in shard_items)
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if not isinstance(playlist_data, list):
            continue
        from core.roku_playlist import parse_json_playlist

        entries = parse_json_playlist(playlist_data)
        if entries:
            return entries
    raise FileNotFoundError(
        "No non-empty saved Roku playlist was found. Load a playlist and build it once before using this button."
    )


def load_latest_build_guide(build_root: Path) -> tuple[str, dict[str, list[list]]]:
    """Return the latest build's direct XMLTV URL and packaged guide schedules."""
    root = Path(build_root).resolve()
    candidates = []
    if root.is_dir():
        for project_dir in root.iterdir():
            if project_dir.is_symlink() or not project_dir.is_dir():
                continue
            config_path = project_dir / "data" / "app_config.json"
            guide_path = project_dir / "data" / "guide.json"
            if config_path.is_file():
                candidates.append((config_path.stat().st_mtime_ns, config_path, guide_path))
    for _, config_path, guide_path in sorted(candidates, reverse=True):
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
            guide = json.loads(guide_path.read_text(encoding="utf-8")) if guide_path.is_file() else {}
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        raw_programmes = guide.get("programmes") if isinstance(guide, dict) else None
        if not isinstance(raw_programmes, dict):
            raw_programmes = {}
        programmes = {}
        for channel_id, items in raw_programmes.items():
            if not isinstance(channel_id, str) or not isinstance(items, list):
                continue
            programmes[channel_id] = [
                [item["start"], item["end"], item["title"], item.get("description", "")]
                for item in items
                if isinstance(item, dict)
                and isinstance(item.get("start"), int)
                and isinstance(item.get("end"), int)
                and isinstance(item.get("title"), str)
            ]
        xmltv_url = str(config.get("guide_xmltv_url") or "")
        # Skip builds made without a guide so one guide-less build does not erase the source for later rebuilds.
        if xmltv_url or programmes:
            return xmltv_url, programmes
    return "", {}


def _budget_guide_programmes(guide_programmes: dict | None, max_bytes: int = ROKU_GUIDE_MAX_BYTES) -> dict:
    """Keep the soonest listings across all channels until the packaged guide reaches its byte budget."""
    candidates = []
    for channel_id, items in (guide_programmes or {}).items():
        if not isinstance(channel_id, str) or not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, list) and len(item) == 4:
                candidates.append((item[0], channel_id, {
                    "start": item[0],
                    "end": item[1],
                    "title": item[2],
                    "description": str(item[3] or "")[:ROKU_GUIDE_DESCRIPTION_CHARS],
                }))
    candidates.sort(key=lambda candidate: (candidate[0], candidate[1]))
    programmes: dict[str, list[dict]] = {}
    used = 64
    for _, channel_id, listing in candidates:
        cost = len(json.dumps(listing, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 1
        if channel_id not in programmes:
            cost += len(json.dumps(channel_id, ensure_ascii=False).encode("utf-8")) + 4
        if used + cost > max_bytes:
            break
        used += cost
        programmes.setdefault(channel_id, []).append(listing)
    return programmes


_DUPLICATE_METADATA_FIELDS = {"tvg_id": "tvg_id", "tvg_name": "title", "tvg_logo": "logo", "group_title": "group"}
ROKU_SHARED_PREFIX_MIN_USES = 20


def _link_prefix(value) -> str:
    text = value if isinstance(value, str) else ""
    slash = text.rfind("/")
    return text[:slash + 1] if slash > 0 else ""


def _shared_link_prefixes(entries: list[dict]) -> dict[str, int]:
    """Index URL and logo folders that many entries share, so each shard stores only the file part."""
    counts: dict[str, int] = {}
    for entry in entries:
        if isinstance(entry, dict):
            for key in ("url", "logo"):
                prefix = _link_prefix(entry.get(key))
                if prefix:
                    counts[prefix] = counts.get(prefix, 0) + 1
    shared = [prefix for prefix, uses in counts.items() if uses >= ROKU_SHARED_PREFIX_MIN_USES]
    return {prefix: index for index, prefix in enumerate(shared)}


def _expand_shard_entry(item: dict, prefixes: list) -> dict:
    """Undo the link-prefix packing written by _compact_shard_entry."""
    if not isinstance(item, dict):
        return item
    item = dict(item)
    for key, prefix_key in (("url", "up"), ("logo", "lp")):
        index = item.pop(prefix_key, None)
        if isinstance(index, int) and 0 <= index < len(prefixes) and isinstance(item.get(key), str):
            item[key] = prefixes[index] + item[key]
    return item


def _compact_shard_entry(entry: dict, browse: dict, prefixes: dict[str, int] | None = None) -> dict:
    """Drop empty defaults and repeated text so the TV parses far less JSON at startup.

    Every dropped value is one that parse_json_playlist restores (or the TV derives) on its own,
    so Rebuild from the saved playlist still reproduces the same entries.
    """
    from core.roku_playlist import _is_placeholder_group, normalize_group_key

    group = str(entry.get("group") or "")
    compact = {}
    for key, value in entry.items():
        if key == "metadata" and isinstance(value, dict):
            value = {
                name: item for name, item in value.items()
                if not (name in _DUPLICATE_METADATA_FIELDS and item == entry.get(_DUPLICATE_METADATA_FIELDS[name]))
            }
        if key not in {"title", "url", "group", "stream_format"} and value in ("", {}, [], None):
            continue
        if key == "duration" and value == "-1":
            continue
        if key == "category" and not _is_placeholder_group(group) and value == normalize_group_key(group):
            continue
        if key in {"url", "logo"} and prefixes:
            prefix = _link_prefix(value)
            if prefix in prefixes:
                compact["up" if key == "url" else "lp"] = prefixes[prefix]
                value = value[len(prefix):]
        compact[key] = value
    compact["browse"] = {
        key: value for key, value in browse.items()
        if key == "content_type" or (key != "search_text" and value not in ("", [], {}, None, False))
    }
    return compact


def build_roku_project(
    project_dir: Path,
    config: dict,
    entries: list[dict],
    imdb_index: dict | None = None,
    guide_programmes: dict | None = None,
    guide_xmltv_url: str = "",
) -> Path:
    name = _safe_manifest_text(config.get("channel_name"), "Channel name")
    logo_text = str(config.get("logo_text") or "JBTV").strip().upper()
    if not re.fullmatch(r"[A-Z0-9-]{1,8}", logo_text):
        raise ValueError("Logo text must contain 1 to 8 letters, numbers, or hyphens.")
    logo_color_name = str(config.get("logo_color") or "green").strip().lower()
    if logo_color_name not in ROKU_LOGO_COLORS:
        raise ValueError("Choose one of the supported Roku logo colors.")
    collection_order = config.get("collection_order")
    if collection_order is not None:
        if not isinstance(collection_order, (list, tuple)):
            raise ValueError("Collection order must be a list of Roku smart collections.")
        if any(item not in ROKU_COLLECTIONS for item in collection_order):
            raise ValueError("Collection order contains an unsupported Roku collection.")
        collection_order = list(dict.fromkeys(collection_order))
    bundle_id = str(config.get("bundle_id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9]+(?:\.[A-Za-z0-9_-]+){1,4}", bundle_id):
        raise ValueError("Bundle ID must use reverse-domain style, such as com.example.channel.")
    render_url = _validate_render_url(config.get("render_url", ""))
    web_app_url = _validate_web_app_url(config.get("web_app_url", ""))
    # Only used for the QR codes on the About Me and Web Tools pages; it never enables the live guide.
    link_base_url = _validate_web_app_url(config.get("link_base_url", ""))
    guide_api_url = ""
    tmdb_api_url = "https://api.themoviedb.org/3" if (
        config.get("tmdb_api_key") or config.get("tmdb_access_token")
    ) else ""
    tmdb_api_key = str(config.get("tmdb_api_key") or "").strip()
    tmdb_access_token = str(config.get("tmdb_access_token") or "").strip()
    from core.roku_tmdb import validate_credentials
    validate_credentials(tmdb_access_token, tmdb_api_key)
    guide_xmltv_url = str(guide_xmltv_url or config.get("guide_xmltv_url") or "").strip()
    if guide_xmltv_url:
        from urllib.parse import urlsplit

        guide_url_parts = urlsplit(guide_xmltv_url)
        if (
            guide_url_parts.scheme not in {"http", "https"}
            or not guide_url_parts.hostname
            or guide_url_parts.username
            or guide_url_parts.password
        ):
            raise ValueError("XMLTV URL must use HTTP or HTTPS and must not contain embedded credentials.")
    tmdb_trending = config.get("tmdb_trending") if isinstance(config.get("tmdb_trending"), dict) else None
    from core.roku_account import new_build_id

    build_id = str(config.get("build_id") or "") or new_build_id()
    if not re.fullmatch(r"\d{8}\.\d{6}", build_id):
        raise ValueError("Build ID must look like YYYYMMDD.HHMMSS.")
    custom_logo = config.get("logo_image_bytes")
    theme = str(config.get("theme") or "dark").lower()
    if theme not in {"dark", "light", "sport"}:
        raise ValueError("Choose one of the supported Roku themes.")
    if not isinstance(entries, list) or not any(
        isinstance(entry, dict) and isinstance(entry.get("url"), str) and entry["url"].strip()
        for entry in entries
    ):
        raise ValueError("Roku package requires at least one playable playlist channel.")

    project_dir.mkdir(parents=True, exist_ok=False)
    for directory in ("source", "components", "images", "sounds"):
        source = ROKU_ROOT / directory
        if not source.is_dir():
            raise FileNotFoundError(f"Required Roku app template directory is missing: {source}")
        shutil.copytree(source, project_dir / directory)
    _write_roku_logo(
        project_dir / "images" / "icon_focus_hd.png",
        (336, 210),
        logo_text,
        ROKU_LOGO_COLORS[logo_color_name],
    )
    _write_roku_logo(
        project_dir / "images" / "icon_side_hd.png",
        (108, 69),
        logo_text,
        ROKU_LOGO_COLORS[logo_color_name],
    )
    web_links = _write_web_link_qr_codes(project_dir / "images", web_app_url or link_base_url)
    if custom_logo:
        if not isinstance(custom_logo, bytes):
            raise ValueError("Custom logo image data must be bytes.")
        _write_custom_logo(project_dir / "images" / "custom_logo.png", custom_logo)

    data_dir = project_dir / "data"
    data_dir.mkdir()
    shard_names = []
    from core.roku_imdb import build_top10, match_imdb
    from core.roku_playlist import roku_browse_metadata, roku_search_metadata
    from core.roku_studio import category_matches, device_config, intro_video_file, normalize_studio, prepare_categories

    studio = normalize_studio(config["studio"]) if config.get("studio") else None
    # The intro video is packaged so the TV never needs the MasterChief server to start.
    intro_video = intro_video_file(studio, config.get("intro_video_dir"))
    if intro_video:
        (project_dir / "intro").mkdir()
        shutil.copyfile(intro_video, project_dir / "intro" / "intro.mp4")
    custom_categories = prepare_categories(studio)
    imdb_matches = []
    typed_entries = []
    prefixes = _shared_link_prefixes(entries)
    for shard_index, offset in enumerate(range(0, len(entries), ROKU_PLAYLIST_SHARD_SIZE)):
        shard_name = f"channels_{shard_index:04d}.json"
        shard_entries = []
        for entry in entries[offset:offset + ROKU_PLAYLIST_SHARD_SIZE]:
            browse = {**roku_browse_metadata(entry), **roku_search_metadata(entry)}
            if tmdb_trending and browse["content_type"] in {"movies", "series"}:
                typed_entries.append((entry, browse["content_type"]))
            if imdb_index:
                imdb = match_imdb(entry, browse["content_type"], imdb_index)
                if imdb:
                    browse["imdb"] = {"id": imdb["id"], "rating": imdb["rating"], "votes": imdb["votes"]}
                    imdb_matches.append((entry, browse["content_type"], imdb))
            if custom_categories:
                extra = [c["name"] for c in custom_categories if category_matches(entry, browse["content_type"], c)]
                if extra:
                    browse["collections"] = list(browse.get("collections") or []) + extra
            shard_entries.append(_compact_shard_entry(entry, browse, prefixes))
        (data_dir / shard_name).write_text(
            json.dumps(shard_entries, ensure_ascii=False, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
        shard_names.append(shard_name)
    top10 = build_top10(imdb_matches) if imdb_index else {"source": "", "movies": [], "series": []}
    if tmdb_trending:
        from core.roku_tmdb import match_trending_typed

        top10.update(match_trending_typed(typed_entries, tmdb_trending))
    (data_dir / "top10.json").write_text(
        json.dumps(top10, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    (data_dir / "channels_index.json").write_text(
        json.dumps(
            {"shards": shard_names, "count": len(entries), "format": 2, "prefixes": list(prefixes)},
            ensure_ascii=False,
            separators=(",", ":"),
        ) + "\n",
        encoding="utf-8",
    )
    guide_payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "programmes": _budget_guide_programmes(guide_programmes),
    }
    if guide_payload["programmes"]:
        (data_dir / "guide.json").write_text(
            json.dumps(guide_payload, ensure_ascii=False, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
    (data_dir / "app_config.json").write_text(
        json.dumps({
            "channel_name": name,
            "bundle_id": bundle_id,
            "theme": theme,
            "render_url": render_url,
            "web_app_url": web_app_url,
            "web_links": web_links,
            "guide_api_url": guide_api_url,
            "guide_xmltv_url": guide_xmltv_url,
            "tmdb_api_url": tmdb_api_url,
            "tmdb_api_key": tmdb_api_key,
            "tmdb_access_token": tmdb_access_token,
            "account_api_url": "",
            "build_id": build_id,
            "app_version": ROKU_APP_VERSION,
            "custom_logo": bool(custom_logo),
            "logo_text": logo_text,
            "logo_color": logo_color_name,
            "collection_order": collection_order,
            "intro_video": "pkg:/intro/intro.mp4" if intro_video else "",
            **device_config(studio),
        }, indent=2) + "\n",
        encoding="utf-8",
    )
    (project_dir / "manifest").write_text(
        "\n".join([
            f"title={name}",
            "major_version=1",
            "minor_version=1",
            "build_version=00001",
            "mm_icon_focus_hd=pkg:/images/icon_focus_hd.png",
            "mm_icon_side_hd=pkg:/images/icon_side_hd.png",
            "splash_screen_hd=pkg:/images/splash_hd.png",
            "splash_color=#0d1117",
            "splash_min_time=1000",
            "ui_resolutions=hd",
            "requires_audiometadata=0",
            "supports_input_launch=1",
            "",
        ]),
        encoding="utf-8",
    )
    (project_dir / "README.md").write_text(
        f"# {name} Roku app\n\n"
        f"- Playlist entries: {len(entries):,}\n"
        f"- Categories: {len({item.get('group') for item in entries}):,}\n"
        f"- Theme: {theme}\n"
        f"- MasterChief Render connection: {'configured' if render_url else 'not configured'}\n\n"
        "The package contains a native Roku SceneGraph player and the complete normalized playlist split into small JSON shards for reliable loading on Roku devices.\n"
        "The channel icon text and accent color are configurable in the Builder; curated sidebar collections can be reordered or hidden without removing the provider playlist categories.\n"
        "The Roku browser caches searchable metadata and per-category channel indexes at load time so searches and category counts avoid reprocessing the full playlist.\n"
        "Browse Live TV, Movies, or Series by provider category, or choose All Categories, Other / Unclassified, Networks, Years, or Genres. Years come from supplied metadata or titles; genres come from metadata or recognizable provider category names.\n"
        "Press * to search the selected category, or choose Search for all channels; the Controls menu and configured smart collections remain available in the sidebar.\n"
        "Roku cannot run HTML or JavaScript pages. Web Tools Links lists the MasterChief pages to open in a browser on another device; configure a URL reachable from the Roku to show complete links.\n"
        "The About Me screen identifies the Roku edition and notes that server-backed features remain in the MasterChief web app; JOEY BALLZ appears at the bottom of that screen.\n"
        "Original non-empty provider group-title labels are kept as separate Roku categories rather than merged into generic genres.\n"
        "When EXTINF does not provide a group-title, categories are inferred from provider path folders such as movie, series, and live.\n"
        "Leading numeric labels such as '24/7 X-MEN' are displayed as category '24/7' and title 'X-MEN' when no explicit group-title is supplied.\n"
        "The Roku browser opens on All Channels, with About Me, Search, Favorites, and the configured smart collections in the sidebar.\n"
        "Choose Search channels in the category list to open Roku's on-screen keyboard. Press OK on a category to play its first channel, or press Right to browse individual channels.\n"
        "Use the directional pad to explore the artwork grid; Left from its first column returns to categories. Press OK to play, * to search, and Play to toggle a favorite without losing your place in the list.\n"
        "Press Play on a category in the left list to save the whole category; saved categories are marked [FAV] and collected under Favorite Categories.\n"
        "Playlists lets you type an M3U URL on the Roku, add it to the current lineup or load it as a new playlist, and later turn it on or off, rename it, change its URL, or delete it. Saved lists stay on the Roku; lists over 30 MB should be loaded through this Builder.\n"
        "Help in the sidebar (or Controls) explains every button and feature.\n"
        "Press Up from the top of a list to reach the quick tabs (Home, Live TV, Movies, Series, Favorites, Slots, Search, Playlists, Settings, Help). Settings switches between the Azure, Classic Gold, Midnight, and High contrast themes.\n"
        "While browsing, Rewind and Fast Forward jump one page in the focused category list or title grid. Scrollbars and position counters show where you are; paging stops at the first and last entries.\n"
        "Controls includes Favorites, the dashboard, and Stream details for the last selected title's available metadata and guide information.\n"
        "Controls also offers an experimental Roku default playback mode for extensionless streams. It does not change stream URLs or affect explicit file formats.\n"
        "The Builder includes every valid, unique playlist entry without a channel-count cap. Reload the original source before rebuilding if an older build stopped at 100,000 entries. Very large libraries still depend on available Roku memory and storage.\n"
        "Favorites are saved in Roku storage. Select a title, press RIGHT to highlight its + Fav / - Fav button, then OK to add or remove it without leaving the list. LEFT returns to the title; RIGHT again moves to the next column. This works while the mini player is active. Stream details include available EXTINF metadata.\n"
        "Press BACK while watching to shrink the video into a mini player and keep browsing. Press PLAY, or OK on the same title, to return to full screen; press BACK at the main menu or use Controls to stop it.\n"
        "Multi-View: Roku apps play one video at a time, so press REPLAY on up to 8 titles to pin them to slots ([S1] to [S8], listed under Slots). While watching full screen, Up and Down switch slots and * shows the slot bar.\n"
        "To watch several streams at once, open Multiview in the MasterChief web app (/media/roku/multiview). Its TV button sends a tile to this app through Roku ECP (set Control by mobile apps > Network access to Default or Permissive), and Cast this grid explains Windows + K screen mirroring to the Roku.\n"
        "HLS/M3U8 and MPEG-TS (mp2ts) are detected and the player retries the alternate HLS/TS format after a playback error. A recognized container does not guarantee its audio/video codecs are supported by every Roku model.\n"
        "Enable Roku Developer Mode, upload this ZIP through the Roku Developer web page, and install it.\n"
        "The channel loads only streams you supplied; confirm you have rights to use each stream.\n",
        encoding="utf-8",
    )
    archive_path = project_dir / f"{project_dir.name}.zip"
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(project_dir.rglob("*")):
            if path.is_file() and path != archive_path:
                archive.write(path, arcname=str(path.relative_to(project_dir)))
    return archive_path
