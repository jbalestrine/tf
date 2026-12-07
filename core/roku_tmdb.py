"""TMDB (The Movie Database) metadata for the Roku app and the Roku web tools.

The API credential stays on the MasterChief server: set ``TMDB_API_TOKEN`` (the v4 "API Read Access
Token") or ``TMDB_API_KEY`` (the v3 key) in the server environment or ``.env``. The Roku app only ever
talks to MasterChief, using a random per-build token whose hash is stored under ``data/tmdb``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from core.roku_imdb import normalize_title, parse_playlist_title

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TMDB_DATA_DIR = PROJECT_ROOT / "data" / "tmdb"
TMDB_API_BASE = "https://api.themoviedb.org/3"
TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p/"
TMDB_SITE = "https://www.themoviedb.org"
TMDB_ATTRIBUTION = "This product uses the TMDB API but is not endorsed or certified by TMDB."
DETAILS_TTL_SECONDS = 30 * 24 * 3600
MISS_TTL_SECONDS = 7 * 24 * 3600
TRENDING_TTL_SECONDS = 6 * 3600
TRENDING_PAGES = 5
TOP_SIZE = 10
OVERVIEW_LIMIT = 600
KINDS = {"movie", "tv"}
_CONTENT_KINDS = {"movies": "movie", "movie": "movie", "series": "tv", "tv": "tv"}
_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{32,64}")
YOUTUBE_KEY_PATTERN = re.compile(r"[A-Za-z0-9_-]{6,20}")


class TMDBError(RuntimeError):
    pass


def tmdb_kind(content_type: str) -> str:
    """Map a playlist content type (movies/series) or TMDB kind to ``movie``/``tv``; '' if unsupported."""
    return _CONTENT_KINDS.get(str(content_type or "").strip().lower(), "")


def credentials_from_env(environ=None) -> tuple[str, str]:
    environ = os.environ if environ is None else environ
    return str(environ.get("TMDB_API_TOKEN") or "").strip(), str(environ.get("TMDB_API_KEY") or "").strip()


def _credentials_file(data_dir: Path) -> Path:
    return Path(data_dir) / "credentials.json"


def load_saved_credentials(data_dir: Path = TMDB_DATA_DIR) -> tuple[str, str]:
    try:
        saved = json.loads(_credentials_file(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "", ""
    if not isinstance(saved, dict):
        return "", ""
    return str(saved.get("token") or "").strip(), str(saved.get("api_key") or "").strip()


def validate_credentials(token: str, api_key: str) -> None:
    if token and not re.fullmatch(r"[A-Za-z0-9._-]{20,2048}", token):
        raise ValueError("The TMDB API Read Access Token should be the long eyJ… value from TMDB Settings → API.")
    if api_key and not re.fullmatch(r"[A-Fa-f0-9]{32}", api_key):
        raise ValueError("The TMDB API key should be 32 hexadecimal characters.")


def save_credentials(token: str, api_key: str, data_dir: Path = TMDB_DATA_DIR) -> None:
    """Store credentials edited in the web app; empty values remove the saved file."""
    token, api_key = str(token or "").strip(), str(api_key or "").strip()
    validate_credentials(token, api_key)
    path = _credentials_file(data_dir)
    if not token and not api_key:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"token": token, "api_key": api_key, "updated": int(time.time())}), encoding="utf-8")
    if os.name != "nt":
        os.chmod(temporary, 0o600)
    temporary.replace(path)


def resolve_credentials(data_dir: Path = TMDB_DATA_DIR, environ=None) -> tuple[str, str, str]:
    """Return (token, api_key, source): credentials saved in the web app win over environment variables."""
    token, api_key = load_saved_credentials(data_dir)
    if token or api_key:
        return token, api_key, "saved"
    token, api_key = credentials_from_env(environ)
    return token, api_key, "environment" if token or api_key else ""


def mask_secret(value: str) -> str:
    return f"••••{value[-4:]}" if len(value or "") >= 12 else ("••••" if value else "")


def _image(path, size: str) -> str:
    return f"{TMDB_IMAGE_BASE}{size}{path}" if isinstance(path, str) and path.startswith("/") else ""


def _year(date_text) -> int:
    match = re.match(r"((?:18|19|20)\d{2})", str(date_text or ""))
    return int(match.group(1)) if match else 0


def _clip(text, limit: int) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _pick_trailer(videos) -> Optional[dict]:
    results = (videos or {}).get("results") if isinstance(videos, dict) else None
    candidates = [
        video for video in results or ()
        if isinstance(video, dict) and video.get("site") == "YouTube"
        and YOUTUBE_KEY_PATTERN.fullmatch(str(video.get("key") or ""))
        and video.get("type") in {"Trailer", "Teaser"}
    ]
    if not candidates:
        return None
    best = min(candidates, key=lambda v: (v.get("type") != "Trailer", not v.get("official"), str(v.get("published_at") or "~")))
    return {
        "name": _clip(best.get("name"), 80),
        "key": best["key"],
        "url": f"https://www.youtube.com/watch?v={best['key']}",
    }


def _us_certification(kind: str, data: dict) -> str:
    if kind == "movie":
        for country in (data.get("release_dates") or {}).get("results") or ():
            if country.get("iso_3166_1") == "US":
                for release in sorted(country.get("release_dates") or (), key=lambda r: r.get("type") or 9):
                    if str(release.get("certification") or "").strip():
                        return release["certification"].strip()
        return ""
    for rating in (data.get("content_ratings") or {}).get("results") or ():
        if rating.get("iso_3166_1") == "US" and str(rating.get("rating") or "").strip():
            return rating["rating"].strip()
    return ""


def normalize_details(kind: str, data: dict) -> dict:
    """Reduce a TMDB movie/tv details response (with appended credits/videos/ratings) to what the apps show."""
    credits = data.get("credits") or {}
    cast = [
        str(person.get("name")) for person in sorted(credits.get("cast") or (), key=lambda p: p.get("order", 999))
        if person.get("name")
    ][:5]
    if kind == "movie":
        title = data.get("title") or data.get("original_title") or ""
        year = _year(data.get("release_date"))
        runtime = int(data.get("runtime") or 0)
        people = [p["name"] for p in credits.get("crew") or () if p.get("job") == "Director" and p.get("name")]
        imdb_id = str(data.get("imdb_id") or "")
    else:
        title = data.get("name") or data.get("original_name") or ""
        year = _year(data.get("first_air_date"))
        runtimes = [value for value in data.get("episode_run_time") or () if isinstance(value, int) and value > 0]
        runtime = runtimes[0] if runtimes else 0
        people = [p["name"] for p in data.get("created_by") or () if p.get("name")]
        imdb_id = str((data.get("external_ids") or {}).get("imdb_id") or "")
    details = {
        "tmdb_id": int(data.get("id") or 0),
        "kind": kind,
        "title": _clip(title, 120),
        "year": year,
        "tagline": _clip(data.get("tagline"), 160),
        "overview": _clip(data.get("overview"), OVERVIEW_LIMIT),
        "genres": [g["name"] for g in data.get("genres") or () if g.get("name")][:4],
        "runtime": runtime,
        "rating": round(float(data.get("vote_average") or 0), 1),
        "votes": int(data.get("vote_count") or 0),
        "certification": _us_certification(kind, data),
        "cast": cast,
        "people": list(dict.fromkeys(people))[:3],
        "poster": _image(data.get("poster_path"), "w342"),
        "backdrop": _image(data.get("backdrop_path"), "w780"),
        "trailer": _pick_trailer(data.get("videos")),
        "imdb_id": imdb_id if re.fullmatch(r"tt\d{5,10}", imdb_id) else "",
        "tmdb_url": f"{TMDB_SITE}/{kind}/{int(data.get('id') or 0)}",
    }
    if kind == "tv":
        details["seasons"] = int(data.get("number_of_seasons") or 0)
        details["episodes"] = int(data.get("number_of_episodes") or 0)
        details["status"] = _clip(data.get("status"), 40)
        details["networks"] = [n["name"] for n in data.get("networks") or () if n.get("name")][:3]
    return details


def _result_titles(result: dict) -> set[str]:
    names = {result.get("title"), result.get("original_title"), result.get("name"), result.get("original_name")}
    return {key for key in (normalize_title(name) for name in names if name) if key}


def _result_year(result: dict) -> int:
    return _year(result.get("release_date") or result.get("first_air_date"))


def best_search_result(results, key: str, year: int = 0) -> Optional[dict]:
    """Pick the search result whose normalized title equals ``key``, preferring a matching year."""
    exact = [r for r in results or () if isinstance(r, dict) and r.get("id") and key in _result_titles(r)]
    if not exact:
        return None
    if year:
        dated = [r for r in exact if abs(_result_year(r) - year) <= 1]
        if dated:
            exact = dated
    return max(exact, key=lambda r: (float(r.get("popularity") or 0), int(r.get("vote_count") or 0)))


class TMDBClient:
    """Small TMDB v3 client with request pacing and a JSON disk cache shared by the web app and Roku routes."""

    def __init__(
        self,
        token: str = "",
        api_key: str = "",
        cache_dir: Optional[Path] = None,
        session=None,
        min_interval: float = 0.05,
        clock: Callable[[], float] = time.time,
    ):
        self.token = token.strip()
        self.api_key = api_key.strip()
        self.cache_dir = Path(cache_dir or TMDB_DATA_DIR) / "cache"
        self._session = session
        self._min_interval = min_interval
        self._clock = clock
        self._lock = threading.Lock()
        self._last_request = 0.0
        self._memory: dict[str, tuple[float, object]] = {}

    @property
    def configured(self) -> bool:
        return bool(self.token or self.api_key)

    @property
    def auth_mode(self) -> str:
        return "read_access_token" if self.token else "api_key" if self.api_key else ""

    def _http(self):
        if self._session is None:
            import requests

            self._session = requests.Session()
            self._session.headers.update({"Accept": "application/json", "User-Agent": "MasterChief-Roku/1.0"})
        return self._session

    def _get(self, path: str, params: Optional[dict] = None) -> Optional[dict]:
        """GET an API path; returns None for 404 and raises TMDBError for other failures."""
        if not self.configured:
            raise TMDBError("TMDB is not configured. Set TMDB_API_TOKEN on the MasterChief server.")
        import requests

        query = {key: value for key, value in (params or {}).items() if value not in (None, "", 0)}
        headers = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        else:
            query["api_key"] = self.api_key
        for attempt in range(3):
            with self._lock:
                wait = self._last_request + self._min_interval - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                self._last_request = time.monotonic()
            try:
                response = self._http().get(f"{TMDB_API_BASE}{path}", params=query, headers=headers, timeout=(5, 20))
            except requests.RequestException as exc:
                raise TMDBError(f"Could not reach TMDB ({type(exc).__name__}).") from None
            if response.status_code == 429 and attempt < 2:
                try:
                    delay = min(float(response.headers.get("Retry-After") or 1), 10.0)
                except ValueError:
                    delay = 1.0
                time.sleep(delay)
                continue
            if response.status_code == 404:
                return None
            if response.status_code == 401:
                raise TMDBError("TMDB rejected the credential. Check TMDB_API_TOKEN on the MasterChief server.")
            if response.status_code >= 400:
                raise TMDBError(f"TMDB request failed (HTTP {response.status_code}).")
            try:
                payload = response.json()
            except ValueError:
                raise TMDBError("TMDB returned an invalid response.") from None
            return payload if isinstance(payload, dict) else None
        raise TMDBError("TMDB is rate limiting requests; try again shortly.")

    # ── cache ──
    def _cache_path(self, key: str) -> Path:
        return self.cache_dir / f"{hashlib.sha256(key.encode('utf-8')).hexdigest()[:40]}.json"

    def _cache_get(self, key: str):
        now = self._clock()
        hit = self._memory.get(key)
        if hit and hit[0] > now:
            return True, hit[1]
        path = self._cache_path(key)
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False, None
        if not isinstance(record, dict) or record.get("key") != key or float(record.get("expires") or 0) <= now:
            return False, None
        self._memory[key] = (float(record["expires"]), record.get("data"))
        return True, record.get("data")

    def _cache_put(self, key: str, data, ttl: int) -> None:
        expires = self._clock() + ttl
        if len(self._memory) > 5000:
            self._memory.clear()
        self._memory[key] = (expires, data)
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            path = self._cache_path(key)
            temporary = path.with_suffix(f".{secrets.token_hex(4)}.tmp")
            temporary.write_text(json.dumps({"key": key, "expires": expires, "data": data}, ensure_ascii=False), encoding="utf-8")
            temporary.replace(path)
        except OSError:
            pass

    def verify(self) -> None:
        """Raise TMDBError unless TMDB accepts the credential."""
        if self._get("/configuration") is None:
            raise TMDBError("TMDB did not accept the request.")

    def cache_size(self) -> int:
        try:
            return sum(1 for _ in self.cache_dir.glob("*.json"))
        except OSError:
            return 0

    # ── API ──
    def details(self, kind: str, tmdb_id: int) -> Optional[dict]:
        if kind not in KINDS or int(tmdb_id) <= 0:
            raise ValueError("Unsupported TMDB title.")
        key = f"details:{kind}:{int(tmdb_id)}"
        found, cached = self._cache_get(key)
        if found:
            return cached
        extra = "credits,videos,release_dates" if kind == "movie" else "credits,videos,content_ratings,external_ids"
        data = self._get(f"/{kind}/{int(tmdb_id)}", {"append_to_response": extra, "language": "en-US"})
        details = normalize_details(kind, data) if data else None
        self._cache_put(key, details, DETAILS_TTL_SECONDS if details else MISS_TTL_SECONDS)
        return details

    def search(self, kind: str, title: str, year: int = 0) -> Optional[dict]:
        if kind not in KINDS:
            raise ValueError("Unsupported TMDB kind.")
        parsed = parse_playlist_title(title)
        key = parsed["key"]
        year = int(year or parsed["year"] or 0)
        if not key:
            return None
        year_param = "primary_release_year" if kind == "movie" else "first_air_date_year"
        query = re.sub(r"\s+", " ", key).strip()
        attempts = [{year_param: year}, {}] if year else [{}]
        for extra in attempts:
            data = self._get(f"/search/{kind}", {"query": query, "include_adult": "false", "language": "en-US", **extra})
            best = best_search_result((data or {}).get("results"), key, year)
            if best:
                return best
        return None

    def lookup(self, title: str, content_type: str, year: int = 0) -> Optional[dict]:
        """Return normalized details for a playlist title, cached (including misses) on disk."""
        kind = tmdb_kind(content_type)
        if not kind:
            raise ValueError("TMDB details are available for movies and series only.")
        parsed = parse_playlist_title(title)
        year = int(year or parsed["year"] or 0)
        if not parsed["key"]:
            return None
        key = f"lookup:{kind}:{parsed['key']}:{year if kind == 'movie' else 0}"
        found, cached = self._cache_get(key)
        if found:
            return self.details(kind, cached) if cached else None
        result = self.search(kind, title, year)
        tmdb_id = int(result["id"]) if result else 0
        self._cache_put(key, tmdb_id, DETAILS_TTL_SECONDS if tmdb_id else MISS_TTL_SECONDS)
        return self.details(kind, tmdb_id) if tmdb_id else None

    def trending(self, kind: str, pages: int = TRENDING_PAGES) -> list[dict]:
        """This week's TMDB trending titles in rank order (``pages`` x 20 results)."""
        if kind not in KINDS:
            raise ValueError("Unsupported TMDB kind.")
        key = f"trending:{kind}:{pages}"
        found, cached = self._cache_get(key)
        if found:
            return cached
        items = []
        for page in range(1, pages + 1):
            data = self._get(f"/trending/{kind}/week", {"page": page, "language": "en-US"})
            for result in (data or {}).get("results") or ():
                if not isinstance(result, dict) or not result.get("id"):
                    continue
                items.append({
                    "tmdb_id": int(result["id"]),
                    "title": _clip(result.get("title") or result.get("name"), 120),
                    "titles": sorted(_result_titles(result)),
                    "year": _result_year(result),
                    "rating": round(float(result.get("vote_average") or 0), 1),
                    "votes": int(result.get("vote_count") or 0),
                    "poster": _image(result.get("poster_path"), "w342"),
                })
            if not data or page >= int(data.get("total_pages") or 0):
                break
        self._cache_put(key, items, TRENDING_TTL_SECONDS)
        return items


def match_trending(entries: list[dict], trending: dict, size: int = TOP_SIZE) -> dict:
    """Rank playable playlist entries by TMDB's weekly trending order.

    ``trending`` is ``{"movie": [...], "tv": [...]}`` from ``TMDBClient.trending``. Returns
    ``{"trending_movies": [...], "trending_series": [...]}`` in the Roku top10.json item shape.
    """
    from core.roku_playlist import roku_browse_metadata

    typed = (
        (entry, roku_browse_metadata(entry).get("content_type"))
        for entry in entries if isinstance(entry, dict)
    )
    return match_trending_typed(typed, trending, size)


def match_trending_typed(typed_entries, trending: dict, size: int = TOP_SIZE) -> dict:
    """``match_trending`` for (entry, content_type) pairs whose content type is already known."""
    by_title: dict[str, dict[str, list[tuple[int, dict]]]] = {"movie": {}, "tv": {}}
    for kind in KINDS:
        for position, item in enumerate((trending or {}).get(kind) or ()):
            for name in item.get("titles") or ():
                by_title[kind].setdefault(name, []).append((position, item))
    best: dict[str, dict[int, tuple]] = {"movie": {}, "tv": {}}
    for entry, content_type in typed_entries:
        kind = tmdb_kind(content_type)
        if not kind or not entry.get("url"):
            continue
        parsed = parse_playlist_title(entry.get("title"))
        if not parsed["key"]:
            continue
        for position, item in by_title[kind].get(parsed["key"], ()):
            if kind == "movie" and parsed["year"] and item["year"] and abs(parsed["year"] - item["year"]) > 1:
                continue
            order = (parsed["season"] or 999, parsed["episode"] or 999) if kind == "tv" else (0, 0)
            current = best[kind].get(item["tmdb_id"])
            if current is None or order < current[1]:
                best[kind][item["tmdb_id"]] = (position, order, entry, item)
            break
    result = {"trending_movies": [], "trending_series": []}
    for kind, target in (("movie", "trending_movies"), ("tv", "trending_series")):
        ranked = sorted(best[kind].values(), key=lambda value: value[0])[:size]
        for rank, (position, _, entry, item) in enumerate(ranked, start=1):
            result[target].append({
                "rank": rank,
                "trend_rank": position + 1,
                "url": entry["url"],
                "title": entry.get("title") or item["title"],
                "tmdb_title": item["title"],
                "tmdb_id": item["tmdb_id"],
                "year": item["year"],
                "rating": item["rating"],
                "votes": item["votes"],
            })
    return result


def fetch_trending(client: TMDBClient) -> dict:
    return {"movie": client.trending("movie"), "tv": client.trending("tv")}


# ── Roku app tokens ──
def _token_file(data_dir: Path) -> Path:
    return Path(data_dir) / "roku_tokens.json"


def create_roku_token(data_dir: Path = TMDB_DATA_DIR, keep: int = 20) -> str:
    """Create a random token for a Roku build; only its SHA-256 hash is stored (newest ``keep`` builds)."""
    token = secrets.token_urlsafe(32)
    path = _token_file(data_dir)
    try:
        hashes = json.loads(path.read_text(encoding="utf-8")).get("hashes", [])
    except (OSError, ValueError, AttributeError):
        hashes = []
    hashes = [h for h in hashes if isinstance(h, str)][-(keep - 1):] + [hashlib.sha256(token.encode()).hexdigest()]
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"hashes": hashes}), encoding="utf-8")
    temporary.replace(path)
    return token


def verify_roku_token(token: str, data_dir: Path = TMDB_DATA_DIR) -> bool:
    if not _TOKEN_PATTERN.fullmatch(token or ""):
        return False
    try:
        hashes = json.loads(_token_file(data_dir).read_text(encoding="utf-8")).get("hashes", [])
    except (OSError, ValueError, AttributeError):
        return False
    digest = hashlib.sha256(token.encode()).hexdigest()
    return any(isinstance(h, str) and secrets.compare_digest(h, digest) for h in hashes)


_shared_client: Optional[TMDBClient] = None
_shared_lock = threading.Lock()


def shared_client(data_dir: Path = TMDB_DATA_DIR) -> TMDBClient:
    """Process-wide client; rebuilt when the saved or environment credential changes."""
    global _shared_client
    token, api_key, _ = resolve_credentials(data_dir)
    with _shared_lock:
        if _shared_client is None or (_shared_client.token, _shared_client.api_key, _shared_client.cache_dir) != (
            token, api_key, Path(data_dir) / "cache"
        ):
            _shared_client = TMDBClient(token=token, api_key=api_key, cache_dir=data_dir)
        return _shared_client
