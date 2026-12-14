import csv
import logging
import sys
from pathlib import Path

import pytest

from scripts.ingest_tmdb import MovieRow, main

ROW = {
    "id": "438631",
    "title": "Dune",
    "vote_average": "7.8",
    "vote_count": "1000",
    "status": "Released",
    "release_date": "2021-10-22",
    "revenue": "100",
    "runtime": "155",
    "adult": "False",
    "backdrop_path": "/backdrop.jpg",
    "budget": "50",
    "imdb_id": "tt11604119",
    "original_title": "Dune",
    "overview": "A noble family becomes embroiled in a war.",
    "popularity": "10.0",
    "poster_path": "/poster.jpg",
    "tagline": "It begins.",
    "homepage": "https://www.dunemovie.com",
    "original_language": "en",
    "genres": "Science Fiction, Adventure",
    "production_companies": "Legendary Pictures",
    "production_countries": "United States of America",
    "spoken_languages": "English",
    "keywords": "desert, space war",
}


def test_parse_and_map_a_movie_row() -> None:
    parsed = MovieRow.from_row(ROW, min_votes=10)

    assert parsed is not None
    assert parsed.tmdb_id == 438631
    assert parsed.title == "Dune"
    assert parsed.vote_count == 1000
    assert parsed.genres == ["Science Fiction", "Adventure"]
    assert parsed.production_countries == ["United States of America"]

    movie = parsed.to_model()

    assert movie.tmdb_id == 438631
    assert movie.title == "Dune"
    assert movie.media_type == "movie"
    assert movie.status == "Released"
    assert movie.runtime == 155
    assert movie.genres == "Science Fiction, Adventure"
    assert movie.keywords == "desert, space war"
    assert movie.country == "United States of America"
    assert movie.imdb_id == "tt11604119"
    assert movie.poster_path == "https://image.tmdb.org/t/p/w500/poster.jpg"
    assert movie.backdrop_path == "https://image.tmdb.org/t/p/original/backdrop.jpg"
    assert movie.imdb_url == "https://www.imdb.com/title/tt11604119"


def test_filtering_rules() -> None:
    assert MovieRow.from_row({**ROW, "status": "Post Production"}) is None
    assert MovieRow.from_row({**ROW, "overview": ""}) is None
    assert MovieRow.from_row({**ROW, "vote_count": "5"}, min_votes=10) is None


def test_missing_title_is_malformed() -> None:
    with pytest.raises(ValueError):
        MovieRow.from_row({**ROW, "title": ""})


def test_zero_imdb_id_is_treated_as_missing() -> None:
    parsed = MovieRow.from_row({**ROW, "imdb_id": "0"})

    assert parsed is not None
    assert parsed.imdb_id is None


def test_invalid_release_date_is_ignored() -> None:
    parsed = MovieRow.from_row({**ROW, "release_date": "not-a-date"})

    assert parsed is not None
    assert parsed.release_date is None


def _write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(ROW))
        writer.writeheader()
        writer.writerows(rows)


def test_main_dry_run_exits_one_when_rows_are_malformed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    csv_path = tmp_path / "movies.csv"
    _write_csv(csv_path, [ROW, {**ROW, "id": "7", "title": ""}])
    monkeypatch.setattr(
        sys,
        "argv",
        ["ingest_tmdb.py", "--csv-path", str(csv_path), "--dry-run", "--min-votes", "0"],
    )

    with caplog.at_level(logging.WARNING, logger="scripts.ingest_tmdb"):
        assert main() == 1

    finished = [record for record in caplog.records if "tmdb ingest finished" in record.getMessage()]
    assert finished[-1].levelno == logging.WARNING
    assert finished[-1].failed == 1


def test_main_dry_run_exits_zero_for_a_clean_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    csv_path = tmp_path / "movies.csv"
    _write_csv(csv_path, [ROW])
    monkeypatch.setattr(
        sys,
        "argv",
        ["ingest_tmdb.py", "--csv-path", str(csv_path), "--dry-run", "--min-votes", "0"],
    )

    assert main() == 0
