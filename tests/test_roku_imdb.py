import gzip
import json

from core.roku_app import build_roku_project
from core.roku_imdb import build_imdb_index, build_top10, match_imdb, parse_playlist_title


def _gz(path, lines):
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    return path


def _index(tmp_path):
    ratings = _gz(tmp_path / "ratings.tsv.gz", [
        "tconst\taverageRating\tnumVotes",
        "tt1\t9.3\t3000000",
        "tt2\t7.0\t50000",
        "tt3\t9.5\t2000000",
        "tt4\t9.9\t900",
        "tt5\t8.0\t40000",
    ])
    basics = _gz(tmp_path / "basics.tsv.gz", [
        "tconst\ttitleType\tprimaryTitle\toriginalTitle\tisAdult\tstartYear\tendYear\truntimeMinutes\tgenres",
        "tt1\tmovie\tThe Shawshank Redemption\tThe Shawshank Redemption\t0\t1994\t\\N\t142\tDrama",
        "tt2\tmovie\tDune\tDune\t0\t1984\t\\N\t137\tSci-Fi",
        "tt3\ttvSeries\tBreaking Bad\tBreaking Bad\t0\t2008\t2013\t49\tDrama",
        "tt4\tmovie\tObscure\tObscure\t0\t2020\t\\N\t90\tDrama",
        "tt5\tmovie\tMunich: The Edge of War\tMunich: The Edge of War\t0\t2021\t\\N\t123\tDrama",
    ])
    return build_imdb_index(ratings, basics)


def test_imdb_index_matches_provider_title_styles(tmp_path):
    index = _index(tmp_path)

    assert "obscure" not in index["titles"]
    assert match_imdb({"title": "EN - Shawshank Redemption (1994) [4K]"}, "movies", index)["id"] == "tt1"
    assert match_imdb({"title": "Munich.The.Edge.Of.War.2021.WEBRip.x264-ION10"}, "movies", index)["id"] == "tt5"
    # A year far from the IMDb release must not match a remake or different film.
    assert match_imdb({"title": "Dune (2021)"}, "movies", index) is None
    assert match_imdb({"title": "Breaking Bad"}, "movies", index) is None
    episode = match_imdb({"title": "Breaking Bad S02 E05"}, "series", index)
    assert (episode["id"], episode["season"], episode["episode"]) == ("tt3", 2, 5)
    assert parse_playlist_title("Breaking Bad S02 E05")["key"] == "breaking bad"


def test_top10_ranks_unique_titles_and_starts_series_at_first_episode(tmp_path):
    index = _index(tmp_path)
    entries = [
        ({"title": "Breaking Bad S01 E02", "url": "http://tv/bb-102"}, "series"),
        ({"title": "Breaking Bad S01 E01", "url": "http://tv/bb-101"}, "series"),
        ({"title": "Shawshank Redemption HD", "url": "http://tv/shawshank-hd"}, "movies"),
        ({"title": "The Shawshank Redemption (1994)", "url": "http://tv/shawshank"}, "movies"),
        ({"title": "Dune (1984)", "url": "http://tv/dune"}, "movies"),
    ]
    matches = [(entry, kind, match_imdb(entry, kind, index)) for entry, kind in entries]

    top10 = build_top10(matches, min_votes=45_000)

    assert [item["url"] for item in top10["movies"]] == ["http://tv/shawshank-hd", "http://tv/dune"]
    assert [item["rank"] for item in top10["movies"]] == [1, 2]
    assert [item["url"] for item in top10["series"]] == ["http://tv/bb-101"]


def test_build_packages_top10_and_ratings_only_with_an_index(tmp_path):
    index = _index(tmp_path)
    entries = [
        {"title": "The Shawshank Redemption (1994)", "url": "http://tv/movie/u/p/1.mp4", "group": "Movies"},
        {"title": "News 24", "url": "http://tv/live/u/p/2.m3u8", "group": "Live TV"},
    ]
    config = {"channel_name": "MasterChief TV", "bundle_id": "com.masterchief.tv"}

    build_roku_project(tmp_path / "rated", config, entries, index)
    build_roku_project(tmp_path / "plain", config, entries)

    top10 = json.loads((tmp_path / "rated" / "data" / "top10.json").read_text(encoding="utf-8"))
    shard = json.loads((tmp_path / "rated" / "data" / "channels_0000.json").read_text(encoding="utf-8"))
    assert [item["imdb_id"] for item in top10["movies"]] == ["tt1"]
    assert shard[0]["browse"]["imdb"] == {"id": "tt1", "rating": 9.3, "votes": 3000000}
    assert "imdb" not in shard[1]["browse"]
    plain = json.loads((tmp_path / "plain" / "data" / "top10.json").read_text(encoding="utf-8"))
    assert plain == {"source": "", "movies": [], "series": []}
