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
from tests.unit.fakes import FakeDailySource, FakePromotionClient


@pytest.fixture(autouse=True)
def _no_embedding_enqueue(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.services.catalog.enqueue_movie_embedding", lambda movie_id: None)


def _export_bytes(rows: list[dict[str, object]]) -> bytes:
    payload = "".join(json.dumps(row) + "\n" for row in rows).encode()
    return gzip.compress(payload)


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


def test_promotion_fetches_every_page(sync_session: Session) -> None:
    client = FakePromotionClient()
    client.payloads = {
        (None, 1): {"total_pages": 2, "results": [_discover_item(101)]},
        (None, 2): {"total_pages": 2, "results": [_discover_item(102)]},
    }
    client.details = {
        (101, "movie"): {**PROMOTION_DETAILS, "id": 101},
        (102, "movie"): {**PROMOTION_DETAILS, "id": 102},
    }

    stats = promote_catalogue(sync_session, client, min_votes=500, refreshed_at=datetime(2026, 1, 5, tzinfo=UTC))

    assert stats.inserted == 2
    assert stats.failed == 0
    assert (2, 500, None) in client.calls


def test_promotion_page_failure_stops_the_slice(sync_session: Session) -> None:
    client = FakePromotionClient()
    client.payloads = {
        (None, 1): {"total_pages": 2, "results": [_discover_item(101)]},
        (None, 2): None,
    }
    client.details = {(101, "movie"): {**PROMOTION_DETAILS, "id": 101}}

    stats = promote_catalogue(sync_session, client, min_votes=500, refreshed_at=datetime(2026, 1, 5, tzinfo=UTC))

    assert stats.inserted == 1
    assert stats.failed == 1


def test_promotion_slices_animation_genre(sync_session: Session) -> None:
    from app.services.catalog import MOVIE_GENRE_IDS

    assert 16 in MOVIE_GENRE_IDS
    client = FakePromotionClient()
    client.payloads = {
        (None, 1): {"total_pages": 99, "results": []},
        (16, 1): {"total_pages": 1, "results": [_discover_item(201)]},
    }
    client.details = {(201, "movie"): {**PROMOTION_DETAILS, "id": 201}}

    stats = promote_catalogue(
        sync_session,
        client,
        min_votes=500,
        max_pages=2,
        refreshed_at=datetime(2026, 1, 5, tzinfo=UTC),
    )

    assert stats.inserted == 1
    assert (1, 500, 16) in client.calls


def test_promotion_incomplete_slice_warns(
    sync_session: Session,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = FakePromotionClient()
    client.payloads = {
        (None, 1): {"total_pages": 99, "results": []},
        (16, 1): {"total_pages": 99, "results": [_discover_item(201)]},
    }
    client.details = {(201, "movie"): {**PROMOTION_DETAILS, "id": 201}}

    with caplog.at_level("WARNING", logger="app.services.catalog"):
        promote_catalogue(
            sync_session,
            client,
            min_votes=500,
            max_pages=1,
            genre_ids=(16,),
            refreshed_at=datetime(2026, 1, 5, tzinfo=UTC),
        )

    assert any(
        record.levelno == 30 and getattr(record, "genre_id", None) == 16 and getattr(record, "total_pages", None) == 99
        for record in caplog.records
    )


SERIES_PROMOTION_DETAILS = {
    "id": 21,
    "name": "A Series",
    "status": "Returning Series",
    "overview": "A series.",
    "adult": False,
    "first_air_date": "2026-01-10",
    "vote_average": 8.0,
    "vote_count": 900,
    "popularity": 12.0,
}


def test_series_insert_is_not_signal_stamped(sync_session: Session) -> None:
    from app.services.catalog import import_catalogue_items

    client = FakePromotionClient()
    client.details = {(21, "series"): SERIES_PROMOTION_DETAILS}

    import_catalogue_items(sync_session, client, "series", [_discover_item(21)], refresh_existing=False)

    series = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 21, Movie.media_type == "series"))
    assert series is not None
    assert series.signals_refreshed_at is None


def test_series_refresh_is_not_signal_stamped(sync_session: Session) -> None:
    from app.services.catalog import import_catalogue_items

    sync_session.add(
        Movie(tmdb_id=21, title="A Series", media_type="series", tmdb_score=5.0, vote_count=10, popularity=1.0)
    )
    sync_session.commit()
    client = FakePromotionClient()

    stats = import_catalogue_items(
        sync_session, client, "series", [_discover_item(21, score=8.0, votes=900)], refresh_existing=True
    )

    assert stats.updated == 1
    sync_session.expire_all()
    series = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 21, Movie.media_type == "series"))
    assert series is not None
    assert series.signals_refreshed_at is None


def test_movie_insert_uses_caller_signal_stamp(sync_session: Session) -> None:
    from app.services.catalog import import_catalogue_items

    client = FakePromotionClient()
    client.details = {(12, "movie"): PROMOTION_DETAILS}
    stamp = datetime(2026, 1, 5, tzinfo=UTC)

    import_catalogue_items(
        sync_session, client, "movie", [_discover_item(12)], refresh_existing=False, refreshed_at=stamp
    )

    movie = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 12))
    assert movie is not None
    assert movie.signals_refreshed_at == stamp


def test_refresh_popularity_stream_failure_keeps_committed_batches(sync_session: Session) -> None:
    from app.services.catalog import POPULARITY_BATCH_SIZE

    seeded = 502
    sync_session.add_all(
        Movie(tmdb_id=1000 + i, title=f"Film {i}", media_type="movie", vote_count=500, popularity=1.0)
        for i in range(seeded)
    )
    sync_session.commit()

    def failing_rows() -> Iterator[PopularityRow]:
        for i in range(seeded):
            yield PopularityRow(tmdb_id=1000 + i, popularity=9.0, adult=False)
        raise httpx.ConnectError("dropped", request=httpx.Request("GET", "https://files.tmdb.org"))

    stats = refresh_popularity_from_rows(
        sync_session, failing_rows(), min_votes=100, refreshed_at=datetime(2026, 12, 14, tzinfo=UTC)
    )

    assert stats.failed == 1
    assert stats.updated == POPULARITY_BATCH_SIZE
    sync_session.expire_all()
    committed = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 1000))
    assert committed is not None
    assert committed.popularity == 9.0
    uncommitted = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 1000 + POPULARITY_BATCH_SIZE))
    assert uncommitted is not None
    assert uncommitted.popularity == 1.0
    assert uncommitted.signals_refreshed_at is None


def test_refresh_popularity_truncated_stream_counts_failed(sync_session: Session) -> None:
    sync_session.add(Movie(tmdb_id=11, title="Film", media_type="movie", vote_count=500, popularity=1.0))
    sync_session.commit()

    def truncated_rows() -> Iterator[PopularityRow]:
        yield PopularityRow(tmdb_id=11, popularity=9.0, adult=False)
        raise EOFError("truncated TMDB daily export gzip stream")

    stats = refresh_popularity_from_rows(
        sync_session, truncated_rows(), min_votes=100, refreshed_at=datetime(2026, 12, 14, tzinfo=UTC)
    )

    assert stats.failed == 1


def test_refresh_popularity_min_votes_boundary(sync_session: Session) -> None:
    sync_session.add_all(
        [
            Movie(tmdb_id=31, title="Edge", media_type="movie", vote_count=100, popularity=1.0),
            Movie(tmdb_id=32, title="Unvoted", media_type="movie", vote_count=None, popularity=1.0),
        ]
    )
    sync_session.commit()
    rows = [
        PopularityRow(tmdb_id=31, popularity=5.0, adult=False),
        PopularityRow(tmdb_id=32, popularity=5.0, adult=False),
    ]

    stats = refresh_popularity_from_rows(
        sync_session, rows, min_votes=100, refreshed_at=datetime(2026, 12, 14, tzinfo=UTC)
    )

    assert stats.updated == 1
    assert stats.skipped == 1
    sync_session.expire_all()
    edge = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 31))
    assert edge is not None
    assert edge.popularity == 5.0
    unvoted = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 32))
    assert unvoted is not None
    assert unvoted.popularity == 1.0


class _ChunkedStream(httpx.SyncByteStream):
    def __init__(self, payload: bytes, chunk_size: int) -> None:
        self._payload = payload
        self._chunk_size = chunk_size

    def __iter__(self) -> Iterator[bytes]:
        for start in range(0, len(self._payload), self._chunk_size):
            yield self._payload[start : start + self._chunk_size]


def test_daily_export_client_reassembles_split_chunks() -> None:
    payload = _export_bytes([{"id": 11, "popularity": 42.5, "adult": False}])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=_ChunkedStream(payload, 7))

    client = TmdbDailyExportClient(transport=httpx.MockTransport(handler))
    with client.open(date(2026, 12, 14)) as rows:
        result = list(rows)

    assert result == [PopularityRow(tmdb_id=11, popularity=42.5, adult=False)]


def test_daily_export_client_raises_on_truncated_gzip() -> None:
    payload = _export_bytes([{"id": 11, "popularity": 42.5, "adult": False}])
    truncated = payload[: len(payload) // 2]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=httpx.ByteStream(truncated))

    client = TmdbDailyExportClient(transport=httpx.MockTransport(handler))
    with client.open(date(2026, 12, 14)) as rows:
        with pytest.raises(EOFError):
            list(rows)


def test_daily_export_client_returns_none_on_transport_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    client = TmdbDailyExportClient(transport=httpx.MockTransport(handler))

    assert client.open(date(2026, 12, 14)) is None


def test_promotion_budget_stop_keeps_earlier_genre_slices(sync_session: Session) -> None:
    from app.services.catalog import BudgetClient

    client = FakePromotionClient()
    client.payloads = {
        (None, 1): {"total_pages": 99, "results": []},
        (28, 1): {"total_pages": 1, "results": [_discover_item(101)]},
        (35, 1): {"total_pages": 1, "results": [_discover_item(102)]},
    }
    budgeted = BudgetClient(client, budget=3)

    stats = promote_catalogue(
        sync_session,
        budgeted,
        min_votes=500,
        max_pages=2,
        genre_ids=(28, 35),
        refreshed_at=datetime(2026, 1, 5, tzinfo=UTC),
    )

    assert stats.budget_stopped == 1
    assert stats.inserted == 1
    assert sync_session.scalar(select(Movie).where(Movie.tmdb_id == 101)) is not None
    assert sync_session.scalar(select(Movie).where(Movie.tmdb_id == 102)) is None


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
    prior_stamp = datetime(2026, 1, 1, tzinfo=UTC)
    sync_session.add(
        Movie(
            tmdb_id=11,
            title="Current",
            media_type="movie",
            vote_count=500,
            popularity=9.5,
            signals_refreshed_at=prior_stamp,
        )
    )
    sync_session.commit()
    rows = [PopularityRow(tmdb_id=11, popularity=9.5, adult=False)]

    stats = refresh_popularity_from_rows(
        sync_session, rows, min_votes=100, refreshed_at=datetime(2026, 12, 14, tzinfo=UTC)
    )

    assert stats.updated == 0
    assert stats.unchanged == 1
    assert stats.skipped == 0
    sync_session.expire_all()
    movie = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 11))
    assert movie is not None
    assert movie.signals_refreshed_at == prior_stamp
