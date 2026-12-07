"""XMLTV helpers for matching live listings to playlist channels."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import gzip
from io import BytesIO
import hashlib
import json
from pathlib import Path
import re
import secrets
import time
from typing import BinaryIO, Callable
from xml.etree import ElementTree


MAX_XMLTV_BYTES = 50 * 1024 * 1024
MAX_XMLTV_PROGRAMMES = 500_000
# Streamed guides are filtered while parsing, so large national guides are allowed.
MAX_XMLTV_STREAM_BYTES = 1536 * 1024 * 1024
GUIDE_LOOKAHEAD = timedelta(hours=24)
_XMLTV_TIME = re.compile(r"^(\d{14})(?:\s*([+-]\d{4}|Z))?")
_UNSAFE_DECLARATION = re.compile(br"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


def _parse_xmltv_time(value: str) -> datetime | None:
    match = _XMLTV_TIME.match(value or "")
    if not match:
        return None
    try:
        parsed = datetime.strptime(match.group(1), "%Y%m%d%H%M%S")
    except ValueError:
        return None
    zone = match.group(2) or "Z"
    if zone == "Z":
        return parsed.replace(tzinfo=timezone.utc)
    sign = 1 if zone[0] == "+" else -1
    minutes = int(zone[1:3]) * 60 + int(zone[3:5])
    return parsed.replace(tzinfo=timezone(sign * timedelta(minutes=minutes)))


def _utc(now: datetime | None) -> datetime:
    instant = now or datetime.now(timezone.utc)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    return instant.astimezone(timezone.utc)


class _ChainedReader:
    """Replay bytes already peeked from a stream before reading the rest of it."""

    def __init__(self, prefix: bytes, stream: BinaryIO):
        self._prefix = prefix
        self._stream = stream

    def read(self, size: int = -1) -> bytes:
        if self._prefix:
            if size is None or size < 0:
                data, self._prefix = self._prefix + self._stream.read(), b""
                return data
            data, self._prefix = self._prefix[:size], self._prefix[size:]
            return data
        return self._stream.read(size)


class _GuardedReader:
    """Enforce a byte limit and reject DTD/entity declarations while streaming."""

    def __init__(self, stream, max_bytes: int):
        self._stream = stream
        self._max_bytes = max_bytes
        self._total = 0
        self._tail = b""

    def read(self, size: int = -1) -> bytes:
        data = self._stream.read(size)
        if not data:
            return b""
        self._total += len(data)
        if self._total > self._max_bytes:
            limit = self._max_bytes // (1024 * 1024)
            raise ValueError(f"XMLTV guide exceeds the {limit:,} MiB processing limit.")
        if _UNSAFE_DECLARATION.search(self._tail + data):
            raise ValueError("XMLTV guide cannot contain document type or entity declarations.")
        self._tail = data[-16:]
        return data


def _open_xmltv_stream(source: BinaryIO, max_bytes: int) -> _GuardedReader:
    first = source.read(64 * 1024) or b""
    stream = _ChainedReader(first, source)
    if first[:2] == b"\x1f\x8b":
        stream = gzip.GzipFile(fileobj=stream, mode="rb")
    return _GuardedReader(stream, max_bytes)


def _child_text(element, name: str) -> str:
    for child in element:
        if child.tag.rsplit("}", 1)[-1] == name:
            return " ".join("".join(child.itertext()).split())
    return ""


def scan_xmltv(
    source: BinaryIO,
    now: datetime | None = None,
    select: Callable[[dict[str, list[str]]], set[str] | None] | None = None,
    max_bytes: int = MAX_XMLTV_STREAM_BYTES,
) -> dict:
    """Stream an XMLTV guide, keeping channel names and upcoming programmes.

    ``select`` receives the channel list when the first programme is reached and
    returns the channel IDs worth keeping (``None`` keeps every channel).
    Programmes are ``[start_epoch, stop_epoch, title, description]`` lists.
    """
    instant = _utc(now)
    earliest = int(instant.timestamp())
    latest = int((instant + GUIDE_LOOKAHEAD).timestamp())
    channels: dict[str, list[str]] = {}
    programmes: dict[str, list[list]] = {}
    wanted: set[str] | None = None
    selected = select is None
    kept = 0
    depth = 0
    root = None
    try:
        events = ElementTree.iterparse(_open_xmltv_stream(source, max_bytes), events=("start", "end"))
        for event, element in events:
            if event == "start":
                depth += 1
                if root is None:
                    root = element
                continue
            depth -= 1
            if depth != 1:
                continue
            tag = element.tag.rsplit("}", 1)[-1]
            if tag == "channel":
                channel_id = (element.get("id") or "").strip()
                if channel_id:
                    names = [
                        " ".join("".join(child.itertext()).split())
                        for child in element
                        if child.tag.rsplit("}", 1)[-1] == "display-name"
                    ]
                    channels[channel_id] = [name for name in names if name][:5]
            elif tag == "programme":
                if not selected:
                    wanted = select(channels)
                    selected = True
                channel_id = (element.get("channel") or "").strip()
                if channel_id and (wanted is None or channel_id in wanted):
                    start = _parse_xmltv_time(element.get("start") or "")
                    stop = _parse_xmltv_time(element.get("stop") or "")
                    title = _child_text(element, "title")
                    if start and stop and start < stop and title:
                        start_epoch, stop_epoch = int(start.timestamp()), int(stop.timestamp())
                        if stop_epoch > earliest and start_epoch < latest:
                            kept += 1
                            if kept > MAX_XMLTV_PROGRAMMES:
                                raise ValueError("XMLTV guide exceeds the 500,000-programme processing limit.")
                            programmes.setdefault(channel_id, []).append(
                                [start_epoch, stop_epoch, title[:300], _child_text(element, "desc")[:300]]
                            )
            # Processed top-level elements are dropped so memory stays flat on huge guides.
            root.clear()
    except ElementTree.ParseError as exc:
        raise ValueError(f"XMLTV guide is not valid XML: {exc}") from exc
    except (OSError, EOFError) as exc:
        if isinstance(exc, gzip.BadGzipFile) or isinstance(exc, EOFError):
            raise ValueError("XMLTV guide is not a valid gzip file.") from exc
        raise
    if not selected:
        select(channels)
    for items in programmes.values():
        items.sort(key=lambda item: item[0])
    return {"channels": channels, "programmes": programmes}


def _listing_payload(programme: list) -> dict[str, str]:
    start, stop, title, description = programme
    return {
        "title": title,
        "start": datetime.fromtimestamp(start, timezone.utc).isoformat(),
        "stop": datetime.fromtimestamp(stop, timezone.utc).isoformat(),
        "description": description,
    }


def listings_at(
    programmes: dict[str, list[list]],
    now: datetime | None = None,
) -> dict[str, dict[str, dict[str, str]]]:
    """Return the current and next programme for each channel at ``now``."""
    instant = int(_utc(now).timestamp())
    result = {}
    for channel_id, items in programmes.items():
        current = next((item for item in items if item[0] <= instant < item[1]), None)
        upcoming = next((item for item in items if item[0] > instant), None)
        channel_listings = {}
        if current:
            channel_listings["now"] = _listing_payload(current)
        if upcoming:
            channel_listings["next"] = _listing_payload(upcoming)
        if channel_listings:
            result[channel_id] = channel_listings
    return result


def schedule_in_window(
    programmes: dict[str, list[list]],
    channel_ids: list[str],
    start: int,
    end: int,
    limit: int = 256,
) -> tuple[dict[str, list[dict]], list[str]]:
    """Return bounded overlapping programmes for the requested channel IDs."""
    folded_ids: dict[str, str | None] = {}
    for channel_id in programmes:
        key = channel_id.casefold()
        folded_ids[key] = channel_id if key not in folded_ids else None
    result = {}
    truncated = []
    for requested in channel_ids:
        actual = requested if requested in programmes else folded_ids.get(requested.casefold())
        items = programmes.get(actual, []) if actual is not None else []
        matching = []
        for item in items:
            if item[0] < end and item[1] > start:
                if len(matching) == limit:
                    truncated.append(requested)
                    break
                matching.append(item)
        result[requested] = [
            {"start": item[0], "end": item[1], "title": item[2], "description": item[3]}
            for item in matching
        ]
    return result, truncated


def parse_xmltv_listings(
    content: bytes | str,
    now: datetime | None = None,
) -> dict[str, dict[str, dict[str, str]]]:
    """Return current and next programmes keyed by XMLTV channel ID."""
    if isinstance(content, str):
        content = content.encode("utf-8")
    if len(content) > MAX_XMLTV_BYTES:
        raise ValueError("XMLTV guide files must be 50 MiB or smaller.")
    scanned = scan_xmltv(BytesIO(content), now=now, max_bytes=MAX_XMLTV_BYTES)
    return listings_at(scanned["programmes"], now)


_QUALITY_WORDS = {
    "hd", "fhd", "uhd", "sd", "4k", "8k", "hevc", "h264", "h265", "1080", "1080p",
    "720", "720p", "2160p", "50fps", "60fps", "hq", "lq", "raw", "backup", "vip",
}
_COUNTRY_PREFIX = re.compile(r"^\s*(?:\(?(?:us|usa)\)?\s*[:|\-]\s*|us\s+)", re.IGNORECASE)
_RADIO_TITLE = re.compile(r"\b\d{2,3}\.\d\b|\b(?:fm|am|radio)\b", re.IGNORECASE)
_CALL_SIGN = re.compile(r"^[WK][A-Z]{2,3}$")
# Numbered sports-event placeholders and SiriusXM audio feeds would only create false name matches.
_PLACEHOLDER_SUFFIXES = {
    "p13", "v", "v1", "v2", "v3", "dko", "sxm", "art", "rtv", "bossdummy",
    "nfl", "nhl", "nba", "mlb", "mls", "ahl", "espn", "prospectleague",
}


def _name_tokens(name: str) -> list[str]:
    text = _COUNTRY_PREFIX.sub("", name or "", count=1)
    text = text.replace("&", " and ").replace("+", " plus ").lower()
    text = re.sub(r"[\u1d2c-\u1d6a\u02b0-\u02ff]", " ", text)
    return [token for token in re.findall(r"[a-z0-9]+", text) if token not in _QUALITY_WORDS]


def _name_keys(name: str) -> list[str]:
    tokens = _name_tokens(name)
    keys = ["".join(tokens)] if tokens else []
    if len(tokens) > 1 and tokens[-1] == "east":
        keys.append("".join(tokens[:-1]))
    return keys


def _guide_suffix(channel_id: str) -> str:
    return channel_id.rsplit(".", 1)[-1].lower() if "." in channel_id else ""


def _is_live_entry(entry: dict) -> bool:
    url = str(entry.get("url") or "").lower()
    if "/movie/" in url or "/series/" in url:
        return False
    group_text = f"{entry.get('group') or ''} {entry.get('category') or ''}".lower()
    return "radio" not in group_text


def _pick(candidates: set[str]) -> str | None:
    if len(candidates) == 1:
        return next(iter(candidates))
    preferred = {channel_id for channel_id in candidates if _guide_suffix(channel_id) == "us"}
    return next(iter(preferred)) if len(preferred) == 1 else None


def match_guide_channels(entries: list[dict], channels: dict[str, list[str]]) -> int:
    """Store the matching XMLTV channel ID on live entries as ``epg_id``.

    Matches by exact tvg-id, case-insensitive tvg-id, call letters plus network,
    then normalized channel name. Ambiguous names are left unmatched.
    """
    lower_ids: dict[str, set[str]] = {}
    by_name: dict[str, set[str]] = {}
    by_call_sign: dict[str, list[tuple[str, str]]] = {}
    for channel_id, names in channels.items():
        suffix = _guide_suffix(channel_id)
        if suffix in _PLACEHOLDER_SUFFIXES or suffix.startswith("ncaa"):
            continue
        lower_ids.setdefault(channel_id.lower(), set()).add(channel_id)
        stem = channel_id.rsplit(".", 1)[0] if suffix else channel_id
        for key in {key for name in [*names, stem] for key in _name_keys(name)}:
            by_name.setdefault(key, set()).add(channel_id)
        for name in names:
            words = _COUNTRY_PREFIX.sub("", name, count=1).split()
            for index, word in enumerate(words):
                if index and _CALL_SIGN.match(word):
                    network = "".join(_name_tokens(" ".join(words[:index])))
                    if network:
                        by_call_sign.setdefault(word, []).append((channel_id, network))
                    break

    matched = 0
    for entry in entries:
        entry.pop("epg_id", None)
        if not _is_live_entry(entry):
            continue
        tvg_id = str(entry.get("tvg_id") or "").strip()
        title = str(entry.get("title") or entry.get("name") or "")
        epg_id = None
        if tvg_id:
            epg_id = _pick(lower_ids.get(tvg_id.lower(), set()))
        if epg_id is None and title and not _RADIO_TITLE.search(title):
            compact_title = "".join(_name_tokens(title))
            for word in re.findall(r"[A-Za-z]+", title):
                options = by_call_sign.get(word.upper())
                if options:
                    epg_id = _pick({channel_id for channel_id, network in options if network in compact_title})
                    if epg_id:
                        break
            if epg_id is None:
                for key in _name_keys(title):
                    epg_id = _pick(by_name.get(key, set()))
                    if epg_id:
                        break
        if epg_id:
            entry["epg_id"] = epg_id
            matched += 1
    return matched


def apply_xmltv_listings(entries: list[dict], guide: dict[str, dict]) -> int:
    """Attach guide listings using each entry's matched ``epg_id`` or its tvg_id."""
    lower_guide = {channel_id.lower(): listings for channel_id, listings in guide.items()}
    matched = 0
    for entry in entries:
        entry.pop("program_now", None)
        entry.pop("program_next", None)
        if not _is_live_entry(entry):
            continue
        channel_id = str(entry.get("epg_id") or entry.get("tvg_id") or "").strip()
        listings = guide.get(channel_id) or lower_guide.get(channel_id.lower())
        if not listings:
            continue
        entry["program_now"] = listings.get("now")
        entry["program_next"] = listings.get("next")
        matched += 1
    return matched


def read_xmltv_guide(source: BinaryIO, entries: list[dict], now: datetime | None = None) -> dict:
    """Stream a guide, match it to ``entries`` and keep programmes for matched channels only."""
    def select(channels: dict[str, list[str]]) -> set[str]:
        match_guide_channels(entries, channels)
        return {entry["epg_id"] for entry in entries if entry.get("epg_id")}

    scanned = scan_xmltv(source, now=now, select=select)
    apply_xmltv_listings(entries, listings_at(scanned["programmes"], now))
    channel_ids = sorted({entry["epg_id"] for entry in entries if entry.get("epg_id")})
    return {
        "matches": sum(1 for entry in entries if entry.get("epg_id")),
        "channel_ids": channel_ids,
        "programmes": scanned["programmes"],
        "guide_channels": len(scanned["channels"]),
    }


def create_guide_token() -> str:
    return secrets.token_urlsafe(32)


def _guide_key(token: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,64}", token or ""):
        raise ValueError("Invalid Roku guide token.")
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _write_json_atomic(target: Path, payload: dict) -> None:
    temporary = target.with_name(f"{target.name}.{secrets.token_hex(4)}.tmp")
    try:
        temporary.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def save_guide_source(
    guide_dir: Path,
    token: str,
    guide_url: str,
    channel_ids: list[str] | None = None,
) -> None:
    """Store a Roku guide URL and selected XMLTV channels outside the public tree."""
    guide_dir = Path(guide_dir)
    guide_dir.mkdir(parents=True, exist_ok=True)
    key = _guide_key(token)
    target = guide_dir / f"{key}.json"
    _write_json_atomic(target, {
        "url": guide_url,
        "channel_ids": sorted(set(channel_ids or [])),
    })


def save_guide_cache(
    guide_dir: Path,
    token: str,
    programmes: dict[str, list[list]],
    updated_at: str | None = None,
) -> None:
    """Persist filtered programme records so Roku refreshes avoid reparsing the whole guide."""
    guide_dir = Path(guide_dir)
    guide_dir.mkdir(parents=True, exist_ok=True)
    key = _guide_key(token)
    _write_json_atomic(guide_dir / f"{key}.cache.json", {
        "updated_at": updated_at or datetime.now(timezone.utc).isoformat(),
        "saved_at": time.time(),
        "programmes": programmes,
    })


def load_guide_config(guide_dir: Path, token: str) -> dict | None:
    """Load a private guide URL and selected channel IDs using the token's hash."""
    try:
        key = _guide_key(token)
    except ValueError:
        return None
    root = Path(guide_dir).resolve()
    source = root / f"{key}.json"
    if source.is_symlink() or not source.is_file() or source.resolve().parent != root:
        return None
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    url = payload.get("url") if isinstance(payload, dict) else None
    channels = payload.get("channel_ids") if isinstance(payload, dict) else None
    if not isinstance(url, str) or not url or (channels is not None and not isinstance(channels, list)):
        return None
    return {
        "url": url,
        "channel_ids": [str(item) for item in channels if isinstance(item, str)] if channels is not None else None,
    }


def load_guide_cache(guide_dir: Path, token: str) -> dict | None:
    """Load cached selected-channel programmes for a private Roku guide."""
    try:
        key = _guide_key(token)
    except ValueError:
        return None
    root = Path(guide_dir).resolve()
    cache = root / f"{key}.cache.json"
    if cache.is_symlink() or not cache.is_file() or cache.resolve().parent != root:
        return None
    try:
        payload = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    programmes = payload.get("programmes") if isinstance(payload, dict) else None
    if not isinstance(programmes, dict):
        return None
    if not isinstance(payload.get("saved_at"), (int, float)):
        return None
    if any(
        not isinstance(channel_id, str)
        or not isinstance(items, list)
        or any(
            not isinstance(item, list)
            or len(item) != 4
            or not isinstance(item[0], int)
            or not isinstance(item[1], int)
            or not isinstance(item[2], str)
            or not isinstance(item[3], str)
            for item in items
        )
        for channel_id, items in programmes.items()
    ):
        return None
    return payload


def load_guide_source(guide_dir: Path, token: str) -> str | None:
    config = load_guide_config(guide_dir, token)
    return config["url"] if config else None
