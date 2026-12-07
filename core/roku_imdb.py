"""Match Roku playlist movies and series to IMDb ratings and pick Top 10 lists.

Ratings come from IMDb's free non-commercial datasets (https://datasets.imdbws.com/),
downloaded once into data/imdb and reduced to a compact cached index.
"""

from __future__ import annotations

import gzip
import json
import re
import time
import unicodedata
from pathlib import Path
from typing import Optional

PROJECT_ROOT = Path(__file__).resolve().parents[1]
IMDB_CACHE_DIR = PROJECT_ROOT / "data" / "imdb"
IMDB_DATASET_BASE = "https://datasets.imdbws.com/"
IMDB_INDEX_VERSION = 1
IMDB_INDEX_MAX_AGE_SECONDS = 7 * 24 * 3600
INDEX_MIN_VOTES = 1_000
TOP10_MIN_VOTES = 25_000
TOP10_SIZE = 10

_TITLE_TYPES = {
    "movie": "movies",
    "tvMovie": "movies",
    "tvSeries": "series",
    "tvMiniSeries": "series",
}
_PREFIX = re.compile(
    r"^\s*[\[(|]?\s*(?:en|eng|us|usa|uk|gb|ca|au|multi|4k|uhd|fhd|hd|sd|vod)\s*(?:[\])|:]|-)\s*",
    re.IGNORECASE,
)
_EPISODE = re.compile(r"(?:\b|_)(?:s(\d{1,2})\s*[ ._-]?\s*e(\d{1,3})|season\s*(\d{1,2}))\b", re.IGNORECASE)
_PAREN_YEAR = re.compile(r"[\[(]\s*((?:19|20)\d{2})\s*[\])]")
_TRAILING_YEAR = re.compile(r"(?:\s+-\s*|\s+)((?:19|20)\d{2})\s*$")
_BRACKETS = re.compile(r"\[[^\]]*\]|\([^)]*\)")
_QUALITY = re.compile(
    r"\b(?:4k|uhd|fhd|hd|sd|hdr|hdr10|dv|hevc|h\.?26[45]|x26[45]|1080p|720p|2160p|multi|dual|"
    r"subbed|subs|dubbed)\b",
    re.IGNORECASE,
)
_LEADING_ARTICLE = re.compile(r"^(?:the|a|an)\s+")


def normalize_title(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    text = text.lower().replace("&", " and ").replace("'", "")
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    return _LEADING_ARTICLE.sub("", text)


def parse_playlist_title(title: str) -> dict:
    """Split a provider title into a normalized name, year, and episode numbers."""
    text = str(title or "")
    release_name = re.fullmatch(r"([^\s]+?)[._]((?:19|20)\d{2})(?:[._-].*)?", text)
    if release_name:
        text = f"{release_name.group(1).replace('.', ' ').replace('_', ' ')} ({release_name.group(2)})"
    previous = None
    while previous != text:
        previous = text
        text = _PREFIX.sub("", text, count=1)
    season = episode = 0
    episode_match = _EPISODE.search(text)
    if episode_match:
        season = int(episode_match.group(1) or episode_match.group(3) or 0)
        episode = int(episode_match.group(2) or 0)
        text = text[:episode_match.start()]
    year = 0
    year_match = None
    for year_match in _PAREN_YEAR.finditer(text):
        pass
    if year_match is None:
        year_match = _TRAILING_YEAR.search(text)
    if year_match is not None:
        year = int(year_match.group(1))
        text = text[:year_match.start()] + " " + text[year_match.end():]
    text = _QUALITY.sub(" ", _BRACKETS.sub(" ", text))
    return {"key": normalize_title(text), "year": year, "season": season, "episode": episode}


def build_imdb_index(ratings_path: Path, basics_path: Path, min_votes: int = INDEX_MIN_VOTES) -> dict:
    ratings = {}
    with gzip.open(ratings_path, "rt", encoding="utf-8") as handle:
        next(handle, None)
        for line in handle:
            tconst, rating, votes = line.rstrip("\n").split("\t")
            votes = int(votes)
            if votes >= min_votes:
                ratings[tconst] = (float(rating), votes)
    titles: dict[str, list] = {}
    with gzip.open(basics_path, "rt", encoding="utf-8") as handle:
        next(handle, None)
        for line in handle:
            tconst, _, rest = line.partition("\t")
            rating = ratings.get(tconst)
            if rating is None:
                continue
            fields = rest.rstrip("\n").split("\t")
            kind = _TITLE_TYPES.get(fields[0])
            if kind is None or fields[3] == "1":
                continue
            year = int(fields[4]) if fields[4].isdigit() else 0
            record = [tconst, kind, year, rating[0], rating[1], fields[1]]
            for name in {normalize_title(fields[1]), normalize_title(fields[2])}:
                if name:
                    titles.setdefault(name, []).append(record)
    return {"version": IMDB_INDEX_VERSION, "built": int(time.time()), "titles": titles}


def _download_dataset(name: str, cache_dir: Path) -> Path:
    import requests

    target = cache_dir / name
    partial = cache_dir / f"{name}.part"
    with requests.get(IMDB_DATASET_BASE + name, stream=True, timeout=(15, 120)) as response:
        response.raise_for_status()
        with partial.open("wb") as handle:
            for chunk in response.iter_content(chunk_size=1 << 20):
                handle.write(chunk)
    partial.replace(target)
    return target


def load_imdb_index(cache_dir: Optional[Path] = None, refresh_after: int = IMDB_INDEX_MAX_AGE_SECONDS) -> dict:
    """Return the cached title index, downloading IMDb datasets when it is missing or stale.

    A stale index is still returned if the refresh download fails.
    """
    cache_dir = Path(cache_dir or IMDB_CACHE_DIR)
    index_path = cache_dir / "imdb_index.json"
    cached = None
    if index_path.is_file():
        try:
            cached = json.loads(index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cached = None
        if cached and cached.get("version") == IMDB_INDEX_VERSION and time.time() - cached.get("built", 0) < refresh_after:
            return cached
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        ratings_path = _download_dataset("title.ratings.tsv.gz", cache_dir)
        basics_path = _download_dataset("title.basics.tsv.gz", cache_dir)
        index = build_imdb_index(ratings_path, basics_path)
        index_path.write_text(json.dumps(index, separators=(",", ":")), encoding="utf-8")
        return index
    except Exception:
        if cached and cached.get("version") == IMDB_INDEX_VERSION:
            return cached
        raise


def match_imdb(entry: dict, content_type: str, index: dict) -> Optional[dict]:
    if content_type not in {"movies", "series"}:
        return None
    parsed = parse_playlist_title(entry.get("title"))
    candidates = [
        record for record in index.get("titles", {}).get(parsed["key"], ())
        if record[1] == content_type
    ]
    if parsed["year"] and content_type == "movies":
        candidates = [record for record in candidates if abs(record[2] - parsed["year"]) <= 1]
    if not candidates:
        return None
    best = max(candidates, key=lambda record: record[4])
    return {
        "id": best[0], "rating": best[3], "votes": best[4], "title": best[5], "year": best[2],
        "season": parsed["season"], "episode": parsed["episode"],
    }


def build_top10(matches: list[tuple[dict, str, dict]], min_votes: int = TOP10_MIN_VOTES) -> dict:
    """Rank one playable entry per IMDb title; series prefer their earliest episode."""
    best: dict[str, dict[str, tuple]] = {"movies": {}, "series": {}}
    for entry, content_type, info in matches:
        if info["votes"] < min_votes:
            continue
        order = (info["season"] or 999, info["episode"] or 999) if content_type == "series" else (0, 0)
        current = best[content_type].get(info["id"])
        if current is None or order < current[0]:
            best[content_type][info["id"]] = (order, entry, info)
    top10 = {"source": "IMDb", "movies": [], "series": []}
    for content_type, by_title in best.items():
        ranked = sorted(by_title.values(), key=lambda item: (-item[2]["rating"], -item[2]["votes"]))
        for rank, (_, entry, info) in enumerate(ranked[:TOP10_SIZE], start=1):
            top10[content_type].append({
                "rank": rank,
                "url": entry["url"],
                "title": entry.get("title") or info["title"],
                "imdb_title": info["title"],
                "imdb_id": info["id"],
                "year": info["year"],
                "rating": info["rating"],
                "votes": info["votes"],
            })
    return top10
