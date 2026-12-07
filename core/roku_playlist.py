"""Robust playlist parsing and normalization for the Roku builder."""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import parse_qs, urljoin, urlsplit, urlunsplit
import json


PLAYABLE_SCHEMES = {"http", "https", "rtsp", "rtmp", "udp", "mms"}
MAX_PLAYLIST_ENTRIES = 200_000


def normalize_group_key(value: Optional[str]) -> str:
    text = (value or "").strip().lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-") or "live"


def _path_category(url: str) -> Optional[str]:
    try:
        segments = {segment.casefold() for segment in urlsplit(url or "").path.split("/") if segment}
    except ValueError:
        return None
    route_categories = (
        ({"movie", "movies", "film", "films", "vod"}, "movies"),
        ({"series", "show", "shows", "episode", "episodes"}, "series"),
        ({"live", "livetv", "live-tv"}, "live"),
        ({"sport", "sports"}, "sports"),
        ({"news"}, "news"),
        ({"kids", "children"}, "kids"),
        ({"music", "radio"}, "music"),
    )
    for route_names, category in route_categories:
        if segments.intersection(route_names):
            return category
    return None


def classify_entry(title: str, group: Optional[str] = None, url: str = "") -> str:
    text = f"{title or ''} {group or ''} {url or ''}".casefold()
    route_category = _path_category(url)
    if route_category:
        return route_category
    categories = (
        ("series", r"\b(series|tv shows?|episodes?|season\s*\d+|s\d{1,2}e\d{1,2})\b"),
        ("movies", r"\b(movies?|films?|cinema|vod)\b"),
        ("sports", r"\b(sports?|football|soccer|nba|nfl|mma|boxing|premier league)\b"),
        ("news", r"\b(news|breaking news|cnn|bbc|fox news|sky news)\b"),
        ("kids", r"\b(kids?|cartoons?|animation|family)\b"),
        ("music", r"\b(music|radio|concerts?)\b"),
    )
    for category, pattern in categories:
        if re.search(pattern, text):
            return category
    if re.search(r"\b(live(?:\s+tv)?|live channels?)\b", text):
        return "live"
    return "uncategorized"


def roku_browse_metadata(entry: dict) -> dict:
    """Derive browse facets without changing provider categories or stream URLs."""
    title = str(entry.get("title") or "")
    group = str(entry.get("group") or "")
    category = str(entry.get("category") or "")
    path_type = _path_category(str(entry.get("url") or ""))
    content_type = path_type if path_type in {"movies", "series", "live"} else ""
    if not content_type:
        inferred = classify_entry(title, f"{group} {category}")
        if inferred in {"movies", "series", "live"}:
            content_type = inferred

    metadata = entry.get("metadata") if isinstance(entry.get("metadata"), dict) else {}
    year = ""
    for value in (metadata.get("year"), metadata.get("release_year"), metadata.get("tvg_year"), title):
        match = re.search(r"\b(?:19|20)\d{2}\b", str(value or ""))
        if match:
            year = match.group()
            break

    genres = []
    for key in ("genre", "tvg_genre"):
        for value in re.split(r"[,;|/]", str(metadata.get(key) or "")):
            value = value.strip()
            if value and value.casefold() not in {genre.casefold() for genre in genres}:
                genres.append(value)
    for label, pattern in (
        ("Action", r"\baction\b"), ("Adventure", r"\badventure\b"),
        ("Animation", r"\banimation\b"), ("Comedy", r"\bcomed(?:y|ies)\b"),
        ("Crime", r"\bcrime\b"), ("Documentary", r"\bdocumentar(?:y|ies)\b"),
        ("Drama", r"\bdrama\b"), ("Family", r"\bfamily\b"),
        ("Fantasy", r"\bfantasy\b"), ("Horror", r"\bhorror\b"),
        ("Romance", r"\bromance\b"), ("Sci-Fi", r"\b(?:sci[- ]?fi|science fiction)\b"),
        ("Thriller", r"\bthriller\b"), ("Western", r"\bwesterns?\b"),
    ):
        if re.search(pattern, group, re.IGNORECASE) and label.casefold() not in {genre.casefold() for genre in genres}:
            genres.append(label)
    result = {"content_type": content_type, "year": year, "genres": genres}
    if content_type == "series":
        result.update(parse_episode_title(title))
    return result


_EPISODE_PATTERN = re.compile(r"\bS(\d{1,2})\s*[ ._-]?\s*E(\d{1,3})\b|\b(\d{1,2})x(\d{1,3})\b", re.IGNORECASE)


def parse_episode_title(title: str) -> dict:
    """Split "Show S01 E06" (or "Show 1x06") into show/season/episode for the TV Shows view."""
    match = _EPISODE_PATTERN.search(title or "")
    if not match:
        return {}
    season = int(match.group(1) or match.group(3))
    episode = int(match.group(2) or match.group(4))
    show = re.sub(r"[\s\-:|.]+$", "", title[:match.start()]).strip()
    if not show:
        return {}
    return {
        "show": show,
        "episode_order": season * 1000 + episode,
        "episode_label": f"S{season:02d}E{episode:02d}",
    }


def roku_search_metadata(entry: dict) -> dict:
    """Prepare search and existing smart collections while building the package."""
    title = str(entry.get("title") or "")
    group = str(entry.get("group") or "")
    category = str(entry.get("category") or "")
    text = title.lower()
    for value in (group, category, entry.get("tvg_id")):
        if value:
            text += " " + str(value).lower()
    metadata = entry.get("metadata")
    if isinstance(metadata, dict):
        for key, value in metadata.items():
            if str(key).lower() not in {"tvg_logo", "logo", "url"} and isinstance(value, str):
                text += " " + value.lower()
    words = set(re.split(r"[^a-z0-9]+", text))
    collections = []
    lower_group = group.lower()
    lower_category = category.lower()
    if lower_group != "movies" and lower_category != "movies":
        if (
            lower_group in {"adult", "xxx", "x-rated"}
            or lower_category in {"adult", "xxx", "x-rated"}
            or "XXX" in title
            or any(term in text for term in ("18+", "x-rated", "big ass", "blow job", "blowjob", "big tits"))
            or words.intersection({"porn", "pornography", "erotic", "hentai", "playboy", "hustler", "brazzers", "milf", "anal", "blondes", "brunettes", "babes"})
        ):
            collections.append("XXX")
    sports = (
        ("UFC", {"ufc"}, ("ultimate fighting championship",)),
        ("WWE", {"wwe", "wwf", "wrestling"}, ()),
        ("Boxing", {"boxing", "boxer"}, ("fight night",)),
        ("NFL", {"nfl"}, ("national football league",)),
        ("NBA", {"nba"}, ("national basketball association",)),
        ("MLB", {"mlb"}, ("major league baseball",)),
        ("NHL", {"nhl"}, ("national hockey league",)),
        ("Soccer", {"soccer", "fifa", "uefa", "football"}, ("premier league", "champions league", "la liga")),
        ("Motorsports", {"nascar", "motorsport", "motorsports", "motogp", "f1", "indycar"}, ("formula 1",)),
        ("Tennis", {"tennis", "wimbledon", "atp", "wta"}, ()),
        ("Cricket", {"cricket", "ipl"}, ()),
        ("Rugby", {"rugby"}, ()),
        ("Golf", {"golf", "pga", "lpga"}, ()),
        ("Olympics", {"olympic", "olympics"}, ()),
    )
    is_sport = lower_category in {"sport", "sports"} or lower_group in {"sport", "sports"}
    for name, tokens, phrases in sports:
        if words.intersection(tokens) or any(phrase in text for phrase in phrases):
            collections.append(name)
            is_sport = True
    if is_sport:
        collections.append("Sports")
    if any(term in text for term in (
        "jackie chan", "armour of god", "around the world in 80 days", "city hunter",
        "drunken master", "fearless hyena", "legend of drunken master", "new police story",
        "police story", "project a", "rumble in the bronx", "rush hour", "shanghai knights",
        "shanghai noon", "snake in the eagle's shadow", "the foreigner", "the medallion",
        "the myth", "the tuxedo", "wheels on meals", "who am i",
    )):
        collections.append("Jackie Chan Films")
    for name, terms in (
        ("Transporter", ("transporter",)),
        ("Two and a Half Men", ("two and a half men", "two & a half men")),
        ("Batman", ("batman",)),
        ("The Big Bang Theory", ("big bang theory",)),
        ("Curb Your Enthusiasm", ("curb your enthusiasm",)),
        ("BBC Earth", ("bbc earth",)),
        ("24/7 Channels", ("24/7", "24 7", "24-7")),
        ("HBO", ("hbo",)), ("CINEMAX", ("cinemax",)), ("SHOWTIME", ("showtime",)),
        ("STARZ", ("starz",)), ("NETFLIX", ("netflix",)),
    ):
        if any(term in text for term in terms):
            collections.append(name)
    if lower_category == "news" or any(term in text for term in (
        "news", "cnn", "msnbc", "cnbc", "bloomberg", "al jazeera", "sky news", "fox news",
    )):
        collections.append("NEWS CHANNELS")
    if lower_category == "series" or lower_group == "series":
        collections.append("Series")
    return {
        "search_text": text,
        "collections": collections,
        "tolkien": "lord of the rings" in title.lower() or "hobbit" in title.lower(),
    }


def infer_stream_format(url: str, declared: Optional[str] = None, fallback: str = "hls") -> str:
    """Return the Roku Video streamFormat value without changing the source URL."""
    aliases = {
        "m3u8": "hls",
        "hls": "hls",
        "ts": "mp2ts",
        "mp2ts": "mp2ts",
        "mpegts": "mp2ts",
        "mpeg-ts": "mp2ts",
        "mp4": "mp4",
        "m4v": "mp4",
        "mkv": "mkv",
        "mov": "mov",
        "mp3": "mp3",
        "mpd": "dash",
        "dash": "dash",
        "ism": "ism",
    }
    value = str(declared or "").strip().lower().lstrip(".")
    if value in aliases:
        return aliases[value]
    try:
        parsed_url = urlsplit(url or "")
        path = parsed_url.path.lower()
        query = parse_qs(parsed_url.query)
    except ValueError:
        path = ""
        query = {}
    for key in ("output", "format", "container", "stream_format"):
        for value in query.get(key, []):
            normalized = aliases.get(value.strip().lower().lstrip("."))
            if normalized:
                return normalized
    for suffix, stream_format in (
        (".m3u8", "hls"),
        (".ts", "mp2ts"),
        (".mp4", "mp4"),
        (".m4v", "mp4"),
        (".mkv", "mkv"),
        (".mov", "mov"),
        (".mp3", "mp3"),
        (".mpd", "dash"),
        (".ism", "ism"),
    ):
        if path.endswith(suffix):
            return stream_format
    if path.endswith(".avi") or path.endswith(".m3u"):
        return "unsupported"
    return fallback


def _playlist_stream_format(base_url: Optional[str]) -> str:
    try:
        query = parse_qs(urlsplit(base_url or "").query)
    except ValueError:
        return "hls"
    for value in query.get("output", []):
        value = value.strip().lower()
        if value in {"ts", "mp2ts", "mpegts", "mpeg-ts"}:
            return "mp2ts"
        if value in {"m3u8", "hls"}:
            return "hls"
    return "hls"


def _category_group(title: str, raw_group: str, url: str) -> str:
    group = re.sub(r"\s+", " ", str(raw_group or "")).strip(" \t|-/")
    if not _is_placeholder_group(group):
        canonical = {
            "movie": "Movies",
            "movies": "Movies",
            "film": "Movies",
            "films": "Movies",
            "series": "Series",
            "live": "Live TV",
            "live tv": "Live TV",
            "live television": "Live TV",
        }.get(group.casefold())
        return canonical or group[:120]
    inferred = classify_entry(title, group, url)
    if inferred == "live":
        return "Live TV"
    return inferred.title() if inferred != "uncategorized" else "Uncategorized"


def _split_title_category(title: str) -> tuple[str, str]:
    match = re.match(r"^\s*(\d+\s*/\s*\d+)\s+(?:[-:|]\s*)?(.+?)\s*$", str(title or ""))
    if not match:
        return str(title or "").strip(), ""
    return match.group(2).strip(), re.sub(r"\s+", "", match.group(1))


def _is_placeholder_group(group: str) -> bool:
    return str(group or "").strip().casefold() in {
        "",
        "uncategorized",
        "unknown",
        "none",
        "null",
        "default",
        "other",
    }


def _organize_entries(entries: list[dict]) -> list[dict]:
    unique = {}
    for entry in entries:
        url = entry["url"]
        unique.setdefault(url, entry)
    return sorted(
        unique.values(),
        key=lambda entry: (
            str(entry.get("group") or "Uncategorized").casefold(),
            str(entry.get("title") or "").casefold(),
            str(entry.get("url") or ""),
        ),
    )


def _split_extinf(line: str) -> tuple[dict[str, str], str, str]:
    content = line[len("#EXTINF:"):]
    quoted = None
    comma_at = -1
    for index, char in enumerate(content):
        if char in {'"', "'"} and (index == 0 or content[index - 1] != "\\"):
            quoted = None if quoted == char else (char if quoted is None else quoted)
        elif char == "," and quoted is None:
            comma_at = index
            break
    metadata = content if comma_at < 0 else content[:comma_at]
    title = "" if comma_at < 0 else content[comma_at + 1:].strip()
    duration_match = re.match(r"\s*(-?\d+(?:\.\d+)?)", metadata)
    duration = duration_match.group(1) if duration_match else "-1"
    attrs = {}
    attr_pattern = re.compile(
        r"""([A-Za-z0-9_-]+)\s*=\s*(?:"((?:\\.|[^"])*)"|'((?:\\.|[^'])*)'|([^\s,]+))"""
    )
    for match in attr_pattern.finditer(metadata):
        value = next((part for part in match.groups()[1:] if part is not None), "")
        attrs[match.group(1).lower().replace("-", "_")] = value.replace('\\"', '"').replace("\\'", "'")
    return attrs, title, duration


def _playable_url(value: str, base_url: Optional[str]) -> Optional[str]:
    url = (value or "").strip()
    if not url or url.startswith("#"):
        return None
    if base_url:
        url = urljoin(base_url, url)
    try:
        scheme = urlsplit(url).scheme.lower()
    except ValueError:
        return None
    return url if scheme in PLAYABLE_SCHEMES else None


_XTREAM_ROUTE_PATH = re.compile(r"^/(?:movie|series|live)/([^/]+)/([^/]+)/[^/]+$", re.IGNORECASE)
_XTREAM_BARE_LIVE_PATH = re.compile(r"^/([^/]+)/([^/]+)/(\d+)$")


def _rewrite_xtream_live_urls(entries: list[dict]) -> None:
    """Send bare Xtream live URLs to the HLS route once the playlist confirms the account."""
    accounts = set()
    candidates = []
    for entry in entries:
        parts = urlsplit(entry["url"])
        if parts.scheme.lower() not in {"http", "https"}:
            continue
        host = parts.netloc.lower()
        route = _XTREAM_ROUTE_PATH.match(parts.path)
        if route:
            accounts.add((host, route.group(1), route.group(2)))
            continue
        bare = _XTREAM_BARE_LIVE_PATH.match(parts.path)
        if bare:
            candidates.append((entry, parts, (host, bare.group(1), bare.group(2))))
    for entry, parts, account in candidates:
        if account not in accounts:
            continue
        if "radio" in f"{entry.get('group') or ''} {entry.get('category') or ''}".casefold():
            continue
        entry["url"] = urlunsplit(parts._replace(path=f"/live{parts.path}.m3u8"))
        entry["stream_format"] = "hls"


def parse_m3u_playlist(text: str, base_url: Optional[str] = None) -> list[dict]:
    entries = []
    playlist_format = _playlist_stream_format(base_url)
    pending = {}
    pending_group = ""
    stream_headers = {}
    lines = str(text or "").lstrip("\ufeff").splitlines()
    upper_lines = [line.strip().upper() for line in lines]
    hls_media_tags = (
        "#EXT-X-TARGETDURATION:",
        "#EXT-X-MEDIA-SEQUENCE:",
        "#EXT-X-PLAYLIST-TYPE:",
        "#EXT-X-ENDLIST",
        "#EXT-X-KEY:",
    )
    if base_url and any(line.startswith(hls_media_tags) for line in upper_lines):
        title = urlsplit(base_url).path.rstrip("/").rsplit("/", 1)[-1] or "Live stream"
        title = re.sub(r"\.(m3u8?|ts)$", "", title, flags=re.IGNORECASE)
        return [{
            "title": title[:300],
            "url": base_url,
            "group": _category_group(title, "", base_url),
            "category": classify_entry(title, url=base_url),
            "logo": "",
            "tvg_id": "",
            "duration": "-1",
            "metadata": {},
            "http_headers": {},
            "stream_format": "hls",
        }]

    pending_variant = ""
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        if line.upper().startswith("#EXTGRP:"):
            pending_group = line.split(":", 1)[1].strip()
            continue
        if line.upper().startswith("#EXTINF:"):
            attrs, title, duration = _split_extinf(line)
            group = attrs.get("group_title") or attrs.get("tvg_group") or attrs.get("group") or pending_group
            pending = {
                "title": title or attrs.get("tvg_name") or f"Channel {len(entries) + 1}",
                "group": group or "",
                "category": attrs.get("category") or (normalize_group_key(group) if group else ""),
                "stream_format": attrs.get("stream_format") or attrs.get("format") or attrs.get("tvg_type") or "",
                "logo": attrs.get("tvg_logo") or attrs.get("logo") or "",
                "tvg_id": attrs.get("tvg_id") or "",
                "duration": duration,
                "metadata": attrs,
            }
            stream_headers = {}
            continue
        if line.upper().startswith("#EXT-X-STREAM-INF:"):
            resolution = re.search(r"(?:^|,)RESOLUTION=(\d+x\d+)", line, re.IGNORECASE)
            pending_variant = resolution.group(1) if resolution else "Adaptive"
            continue
        if line.upper().startswith("#EXTVLCOPT:"):
            setting = line.split(":", 1)[1]
            if "=" in setting:
                key, value = setting.split("=", 1)
                header_names = {
                    "http-user-agent": "User-Agent",
                    "http-referrer": "Referer",
                    "http-referer": "Referer",
                }
                header_name = header_names.get(key.strip().lower())
                if header_name:
                    stream_headers[header_name] = value.strip()
            continue
        if line.upper().startswith("#EXTHTTP:"):
            try:
                header_values = json.loads(line.split(":", 1)[1])
            except (ValueError, json.JSONDecodeError):
                header_values = {}
            if isinstance(header_values, dict):
                for key, value in header_values.items():
                    if isinstance(value, (str, int, float)):
                        stream_headers[str(key)[:100]] = str(value)[:2048]
            continue
        if line.startswith("#"):
            continue
        url = _playable_url(line, base_url)
        if not url:
            continue
        group = pending.get("group") or pending_group
        title = pending.get("title") or f"Channel {len(entries) + 1}"
        inferred_title, title_group = _split_title_category(title)
        title_category_applied = _is_placeholder_group(group) and bool(title_group)
        if title_category_applied:
            title = inferred_title
            group = title_group
        if pending_variant:
            title = f"{title} ({pending_variant})"
        display_group = _category_group(title, group, url)
        category = str(pending.get("category") or "").strip()
        if _is_placeholder_group(category):
            if title_category_applied:
                category = normalize_group_key(group)
            elif _is_placeholder_group(group):
                category = classify_entry(title, "", url)
            else:
                category = normalize_group_key(group)
        entries.append({
            "title": title[:300],
            "url": url,
            "group": display_group,
            "category": category,
            "logo": urljoin(base_url, pending.get("logo") or "") if base_url and pending.get("logo") else pending.get("logo") or "",
            "tvg_id": pending.get("tvg_id") or "",
            "duration": pending.get("duration") or "-1",
            "metadata": pending.get("metadata") or {},
            "http_headers": dict(stream_headers),
            "stream_format": infer_stream_format(url, pending.get("stream_format"), playlist_format),
        })
        pending = {}
        pending_group = ""
        stream_headers = {}
        pending_variant = ""
    _rewrite_xtream_live_urls(entries)
    return _organize_entries(entries)


def parse_json_playlist(value, base_url: Optional[str] = None) -> list[dict]:
    import json

    import_value = json.loads(value) if isinstance(value, str) else value
    if isinstance(import_value, list):
        raw_entries = import_value
    elif isinstance(import_value, dict):
        raw_entries = next(
            (import_value[key] for key in ("channels", "items", "streams", "entries") if isinstance(import_value.get(key), list)),
            None,
        )
        if raw_entries is None:
            raise ValueError("JSON playlist must be a list or contain a channels/items/streams/entries list.")
    else:
        raise ValueError("JSON playlist must be a list or object.")

    entries = []
    for item in raw_entries:
        if not isinstance(item, dict):
            continue
        url = _playable_url(str(item.get("url") or item.get("stream_url") or item.get("stream") or ""), base_url)
        if not url:
            continue
        title = str(item.get("title") or item.get("name") or f"Channel {len(entries) + 1}").strip()
        metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        group = str(
            item.get("group")
            or item.get("group-title")
            or item.get("group_title")
            or item.get("tvg_group")
            or metadata.get("group_title")
            or item.get("category")
            or ""
        ).strip()
        inferred_title, title_group = _split_title_category(title)
        title_category_applied = _is_placeholder_group(group) and bool(title_group)
        if title_category_applied:
            title = inferred_title
            group = title_group
        display_group = _category_group(title, group, url)
        category = str(item.get("category") or "").strip()
        if _is_placeholder_group(category):
            if title_category_applied:
                category = normalize_group_key(group)
            elif _is_placeholder_group(group):
                category = classify_entry(title, "", url)
            else:
                category = normalize_group_key(group)
        entry = {
            "title": title[:300] or f"Channel {len(entries) + 1}",
            "url": url,
            "group": display_group,
            "category": category,
            "logo": urljoin(base_url, str(item.get("logo") or item.get("tvg_logo") or "").strip())
            if base_url and (item.get("logo") or item.get("tvg_logo"))
            else str(item.get("logo") or item.get("tvg_logo") or "").strip(),
            "tvg_id": str(item.get("tvg_id") or "").strip(),
            "duration": str(item.get("duration") or "-1"),
            "metadata": metadata,
            "http_headers": item.get("http_headers") if isinstance(item.get("http_headers"), dict) else {},
            "stream_format": infer_stream_format(
                url,
                item.get("stream_format") or item.get("streamFormat") or item.get("format"),
            ),
        }
        epg_id = item.get("epg_id")
        if isinstance(epg_id, str) and epg_id.strip():
            entry["epg_id"] = epg_id.strip()
        for field in ("program_now", "program_next"):
            listing = item.get(field)
            if isinstance(listing, dict) and isinstance(listing.get("title"), str):
                entry[field] = {key: value for key, value in listing.items() if isinstance(key, str) and isinstance(value, str)}
        entries.append(entry)
    return _organize_entries(entries)


def group_entries(entries: list[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for entry in entries:
        category = str(entry.get("group") or entry.get("raw_group") or entry.get("category") or "Uncategorized")
        grouped.setdefault(category, []).append(entry)
    return dict(sorted(grouped.items(), key=lambda item: item[0].casefold()))
