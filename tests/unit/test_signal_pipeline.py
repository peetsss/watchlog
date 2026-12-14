import gzip
import json
from collections.abc import Iterator
from datetime import UTC, date, datetime

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clients.tmdb import SyncTMDBClient
from app.clients.tmdb_exports import (
    PopularityRow,
    TmdbDailyExportClient,
    parse_daily_export,
)
from app.models.movie import Movie
from app.services.catalog import open_daily_popularity, promote_catalogue, refresh_popularity_from_rows


@pytest.fixture(autouse=True)
def _no_embedding_enqueue(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.services.catalog.enqueue_movie_embedding", lambda movie_id: None)


def _export_bytes(rows: list[dict[str, object]]) -> bytes:
    payload = "".join(json.dumps(row) + "\n" for row in rows).encode()
    return gzip.compress(payload)


class FakeExportStream:
    def __init__(self, rows: list[PopularityRow]) -> None:
        self._rows = rows

    def __enter__(self) -> Iterator[PopularityRow]:
        return iter(self._rows)

    def __exit__(self, *args: object) -> None:
        return None


class FakeDailySource:
    def __init__(self, available: dict[date, list[PopularityRow]]) -> None:
        self.available = available
        self.requested: list[date] = []

    def open(self, day: date) -> FakeExportStream | None:
        self.requested.append(day)
        rows = self.available.get(day)
        if rows is None:
            return None
        return FakeExportStream(rows)


def test_parse_daily_export_reads_popularity_rows() -> None:
    lines = [
        b'{"id": 11, "popularity": 42.5, "adult": false}',
        b'{"id": 12, "popularity": 3, "adult": true}',
        b"",
        b"not json",
        b'{"popularity": 1.0}',
    ]

    rows = list(parse_daily_export(lines))

    assert rows == [
        PopularityRow(tmdb_id=11, popularity=42.5, adult=False),
        PopularityRow(tmdb_id=12, popularity=3.0, adult=True),
    ]


def test_daily_export_client_streams_gzipped_rows() -> None:
    payload = _export_bytes(
        [
            {"id": 11, "popularity": 42.5, "adult": False},
            {"id": 12, "popularity": 3.0, "adult": True},
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/p/exports/movie_ids_12_14_2026.json.gz"
        return httpx.Response(200, stream=httpx.ByteStream(payload))

    client = TmdbDailyExportClient(transport=httpx.MockTransport(handler))
    with client.open(date(2026, 12, 14)) as rows:
        result = list(rows)

    assert result == [
        PopularityRow(tmdb_id=11, popularity=42.5, adult=False),
        PopularityRow(tmdb_id=12, popularity=3.0, adult=True),
    ]


def test_daily_export_client_returns_none_on_404() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    client = TmdbDailyExportClient(transport=httpx.MockTransport(handler))

    assert client.open(date(2026, 12, 14)) is None


def test_open_daily_popularity_falls_back_to_previous_day() -> None:
    source = FakeDailySource({date(2026, 12, 13): [PopularityRow(tmdb_id=11, popularity=9.0, adult=False)]})

    opened = open_daily_popularity(source, date(2026, 12, 14), fallback_days=2)

    assert opened is not None
    used_day, stream = opened
    assert used_day == date(2026, 12, 13)
    assert source.requested == [date(2026, 12, 14), date(2026, 12, 13)]
    with stream as rows:
        assert list(rows) == [PopularityRow(tmdb_id=11, popularity=9.0, adult=False)]


def test_open_daily_popularity_returns_none_when_no_export_available() -> None:
    source = FakeDailySource({})

    assert open_daily_popularity(source, date(2026, 12, 14), fallback_days=1) is None
    assert source.requested == [date(2026, 12, 14), date(2026, 12, 13)]


def test_refresh_popularity_updates_in_scope_rows_only(sync_session: Session) -> None:
    refreshed_at = datetime(2026, 12, 14, tzinfo=UTC)
    sync_session.add_all(
        [
            Movie(tmdb_id=11, title="Popular", media_type="movie", vote_count=500, popularity=1.0),
            Movie(tmdb_id=12, title="Obscure", media_type="movie", vote_count=50, popularity=1.0),
            Movie(tmdb_id=13, title="Adult Legacy", media_type="movie", vote_count=900, popularity=1.0, adult=True),
            Movie(tmdb_id=14, title="Series Row", media_type="series", vote_count=900, popularity=1.0),
        ]
    )
    sync_session.commit()
    rows = [
        PopularityRow(tmdb_id=11, popularity=9.5, adult=False),
        PopularityRow(tmdb_id=12, popularity=9.5, adult=False),
        PopularityRow(tmdb_id=13, popularity=9.5, adult=True),
        PopularityRow(tmdb_id=14, popularity=9.5, adult=False),
        PopularityRow(tmdb_id=99, popularity=9.5, adult=False),
    ]

    stats = refresh_popularity_from_rows(sync_session, rows, min_votes=100, refreshed_at=refreshed_at)

    assert stats.scanned == 5
    assert stats.updated == 1
    assert stats.skipped == 4
    sync_session.expire_all()
    movie = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 11))
    assert movie is not None
    assert movie.popularity == 9.5
    assert movie.signals_refreshed_at == refreshed_at
    obscure = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 12))
    assert obscure is not None
    assert obscure.popularity == 1.0
    assert obscure.signals_refreshed_at is None


PROMOTION_DETAILS = {
    "id": 12,
    "title": "Crossing Film",
    "status": "Released",
    "overview": "Just crossed the vote gate.",
    "adult": False,
    "release_date": "2026-01-15",
    "vote_average": 7.1,
    "vote_count": 640,
    "popularity": 44.0,
}


def _discover_item(tmdb_id: int, score: float = 7.0, votes: int = 600, popularity: float = 5.0) -> dict[str, object]:
    return {"id": tmdb_id, "vote_average": score, "vote_count": votes, "popularity": popularity}


class FakePromotionClient:
    def __init__(self) -> None:
        self.calls: list[tuple[int, int, int | None]] = []
        self.payloads: dict[tuple[int | None, int], dict[str, object] | None] = {}
        self.details: dict[tuple[int, str], dict[str, object] | None] = {}

    def discover_by_votes(
        self,
        page: int = 1,
        min_votes: int = 500,
        genre_id: int | None = None,
    ) -> dict[str, object] | None:
        self.calls.append((page, min_votes, genre_id))
        return self.payloads.get((genre_id, page))

    def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object] | None:
        return self.details.get((tmdb_id, media_type))

    def discover(
        self,
        media_type: str,
        start: date,
        end: date,
        page: int = 1,
        min_votes: int = 0,
    ) -> dict[str, object] | None:
        raise AssertionError("promotion must not use date-window discovery")


def test_promotion_imports_crossing_title_and_refreshes_existing(sync_session: Session) -> None:
    sync_session.add(
        Movie(tmdb_id=11, title="Stale", media_type="movie", tmdb_score=5.0, vote_count=510, popularity=0.5)
    )
    sync_session.commit()
    client = FakePromotionClient()
    client.payloads = {(None, 1): {"total_pages": 1, "results": [_discover_item(11, score=7.5), _discover_item(12)]}}
    client.details = {(12, "movie"): PROMOTION_DETAILS}

    stats = promote_catalogue(sync_session, client, min_votes=500, refreshed_at=datetime(2026, 1, 5, tzinfo=UTC))

    assert stats.discovered == 2
    assert stats.inserted == 1
    assert stats.updated == 1
    assert stats.failed == 0
    sync_session.expire_all()
    existing = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 11))
    assert existing is not None
    assert existing.tmdb_score == 7.5
    assert existing.signals_refreshed_at == datetime(2026, 1, 5, tzinfo=UTC)
    crossing = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 12))
    assert crossing is not None
    assert crossing.vote_count == 640
    assert crossing.signals_refreshed_at is not None


def test_promotion_slices_by_genre_when_unsliced_exceeds_the_page_cap(sync_session: Session) -> None:
    client = FakePromotionClient()
    client.payloads = {
        (None, 1): {"total_pages": 99, "results": [_discover_item(999)]},
        (28, 1): {"total_pages": 1, "results": [_discover_item(101)]},
        (35, 1): {"total_pages": 1, "results": [_discover_item(102)]},
    }
    client.details = {
        (101, "movie"): {**PROMOTION_DETAILS, "id": 101},
        (102, "movie"): {**PROMOTION_DETAILS, "id": 102},
    }

    stats = promote_catalogue(
        sync_session,
        client,
        min_votes=500,
        max_pages=2,
        genre_ids=(28, 35),
        refreshed_at=datetime(2026, 1, 5, tzinfo=UTC),
    )

    assert stats.inserted == 2
    assert stats.incomplete_slices == 0
    assert (1, 500, 28) in client.calls
    assert (1, 500, 35) in client.calls
    assert sync_session.scalar(select(Movie).where(Movie.tmdb_id == 999)) is None


def test_promotion_counts_incomplete_genre_slice_and_continues(sync_session: Session) -> None:
    client = FakePromotionClient()
    client.payloads = {
        (None, 1): {"total_pages": 99, "results": []},
        (28, 1): {"total_pages": 99, "results": [_discover_item(101)]},
        (35, 1): {"total_pages": 1, "results": [_discover_item(102)]},
    }
    client.details = {
        (101, "movie"): {**PROMOTION_DETAILS, "id": 101},
        (102, "movie"): {**PROMOTION_DETAILS, "id": 102},
    }

    stats = promote_catalogue(
        sync_session,
        client,
        min_votes=500,
        max_pages=1,
        genre_ids=(28, 35),
        refreshed_at=datetime(2026, 1, 5, tzinfo=UTC),
    )

    assert stats.incomplete_slices == 1
    assert stats.inserted == 2


def test_promotion_probe_failure_counts_failed(sync_session: Session) -> None:
    client = FakePromotionClient()
    client.payloads = {(None, 1): None}

    stats = promote_catalogue(sync_session, client, min_votes=500, refreshed_at=datetime(2026, 1, 5, tzinfo=UTC))

    assert stats.failed == 1
    assert stats.discovered == 0


def test_sync_client_discover_by_votes_params() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(dict(request.url.params))
        return httpx.Response(200, json={"total_pages": 1, "results": []})

    client = SyncTMDBClient(api_key="key", transport=httpx.MockTransport(handler))
    payload = client.discover_by_votes(page=2, min_votes=500, genre_id=28)

    assert payload == {"total_pages": 1, "results": []}
    assert seen["sort_by"] == "vote_count.desc"
    assert seen["vote_count.gte"] == "500"
    assert seen["with_genres"] == "28"
    assert seen["page"] == "2"
    assert seen["include_adult"] == "false"


def test_refresh_popularity_counts_unchanged_rows(sync_session: Session) -> None:
    sync_session.add(Movie(tmdb_id=11, title="Current", media_type="movie", vote_count=500, popularity=9.5))
    sync_session.commit()
    rows = [PopularityRow(tmdb_id=11, popularity=9.5, adult=False)]

    stats = refresh_popularity_from_rows(
        sync_session, rows, min_votes=100, refreshed_at=datetime(2026, 12, 14, tzinfo=UTC)
    )

    assert stats.updated == 0
    assert stats.unchanged == 1
    assert stats.skipped == 0
