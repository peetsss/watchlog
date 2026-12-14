import gzip
import json
from collections.abc import Iterator
from datetime import UTC, date, datetime

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clients.tmdb_exports import (
    PopularityRow,
    TmdbDailyExportClient,
    parse_daily_export,
)
from app.models.movie import Movie
from app.services.catalog import open_daily_popularity, refresh_popularity_from_rows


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
