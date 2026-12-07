import json

import pytest

from core.roku_app import build_roku_project
from core.roku_tmdb import (
    TMDBClient,
    TMDBError,
    create_roku_token,
    match_trending_typed,
    normalize_details,
    resolve_credentials,
    save_credentials,
    verify_roku_token,
)


def test_tmdb_details_normalizes_movie_cast_certification_and_trailer():
    details = normalize_details("movie", {
        "id": 42, "title": "Example", "release_date": "2021-06-01", "runtime": 120,
        "vote_average": 7.83, "vote_count": 123, "poster_path": "/poster.jpg",
        "genres": [{"name": "Drama"}],
        "credits": {"cast": [{"name": "Second", "order": 2}, {"name": "First", "order": 0}],
                    "crew": [{"name": "Director", "job": "Director"}]},
        "release_dates": {"results": [{"iso_3166_1": "US", "release_dates": [{"type": 3, "certification": "PG-13"}]}]},
        "videos": {"results": [{"site": "YouTube", "type": "Trailer", "official": True, "key": "abc123xyz", "name": "Trailer"}]},
    })
    assert details["year"] == 2021
    assert details["rating"] == 7.8
    assert details["cast"] == ["First", "Second"]
    assert details["people"] == ["Director"]
    assert details["certification"] == "PG-13"
    assert details["poster"].endswith("/w342/poster.jpg")
    assert details["trailer"]["key"] == "abc123xyz"


def test_trending_matches_year_and_earliest_series_episode_and_builds_roku_package(tmp_path):
    entries = [
        {"title": "Example (2021)", "url": "https://tv.example/movie/1.mp4"},
        {"title": "Example (2001)", "url": "https://tv.example/movie/2.mp4"},
        {"title": "Sample S02 E03", "url": "https://tv.example/series/2.mp4"},
        {"title": "Sample S01 E01", "url": "https://tv.example/series/1.mp4"},
    ]
    trending = {
        "movie": [{"titles": ["example"], "tmdb_id": 1, "title": "Example", "year": 2021, "rating": 8.0, "votes": 500}],
        "tv": [{"titles": ["sample"], "tmdb_id": 2, "title": "Sample", "year": 2020, "rating": 8.5, "votes": 200}],
    }
    typed = [(entry, "movies" if "/movie/" in entry["url"] else "series") for entry in entries]
    matches = match_trending_typed(typed, trending)
    assert matches["trending_movies"][0]["url"] == entries[0]["url"]
    assert matches["trending_series"][0]["url"] == entries[3]["url"]

    project = tmp_path / "tv"
    build_roku_project(project, {
        "channel_name": "Test", "bundle_id": "com.example.tv", "theme": "dark",
        "tmdb_api_url": "http://192.168.1.1:8080/api/roku/tmdb/test/",
        "tmdb_trending": trending,
    }, entries)
    top10 = json.loads((project / "data" / "top10.json").read_text(encoding="utf-8"))
    config = json.loads((project / "data" / "app_config.json").read_text(encoding="utf-8"))
    assert top10["trending_movies"] == matches["trending_movies"]
    assert top10["trending_series"] == matches["trending_series"]
    assert config["tmdb_api_url"].endswith("/tmdb/test")


def test_tmdb_credentials_and_roku_tokens_are_separate(tmp_path):
    token = "test-token-" + "x" * 24
    save_credentials(token, "", tmp_path)
    assert resolve_credentials(tmp_path, {"TMDB_API_TOKEN": "environment"}) == (token, "", "saved")
    app_token = create_roku_token(tmp_path)
    assert verify_roku_token(app_token, tmp_path)
    assert not verify_roku_token(token, tmp_path)
    assert app_token not in (tmp_path / "roku_tokens.json").read_text(encoding="utf-8")


def test_tmdb_client_sends_bearer_and_reports_authentication_errors(tmp_path):
    class Response:
        status_code = 401
        headers = {}

    class Session:
        def get(self, url, **kwargs):
            self.url = url
            self.kwargs = kwargs
            return Response()

    session = Session()
    client = TMDBClient(token="test-token", session=session, cache_dir=tmp_path, min_interval=0)
    with pytest.raises(TMDBError, match="rejected"):
        client.verify()
    assert session.kwargs["headers"]["Authorization"] == "Bearer test-token"
    assert "api_key" not in session.kwargs["params"]
