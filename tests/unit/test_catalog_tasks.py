import contextlib
import logging
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.clients.tmdb_exports import PopularityRow
from app.core.config import Settings
from app.models.movie import Movie
from app.tasks.catalog import (
    fill_external_scores_task,
    promote_catalogue_task,
    refresh_daily_popularity,
    sync_recent_movies,
    sync_recent_series,
)
from app.workers.runtime import dispose_worker_runtime, init_worker_runtime
from tests.unit.fakes import FakeDailySource, FakeExternalRatingsClient, external_title, seed_movie

MOVIE_DETAILS = {
    "id": 11,
    "title": "Fresh Release",
    "status": "Released",
    "overview": "A newly released film.",
    "adult": False,
    "release_date": "2026-11-20",
}

SERIES_DETAILS = {
    "id": 11,
    "name": "Fresh Series",
    "status": "Returning Series",
    "overview": "A newly premiered series.",
    "adult": False,
    "first_air_date": "2026-11-18",
}

DISCOVER_ITEM = {"id": 11, "vote_average": 7.2, "vote_count": 20, "popularity": 3.0}


@pytest.fixture(autouse=True)
def _no_embedding_enqueue(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.services.catalog.enqueue_movie_embedding", lambda movie_id: None)


class FakeSyncClient:
    def __init__(self, details_override: dict[str, object] | None = None) -> None:
        self.details_override = details_override
        self.windows: list[tuple[str, date, date, int]] = []
        self.promotion_min_votes: list[int] = []

    def __enter__(self) -> FakeSyncClient:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def discover(
        self,
        media_type: str,
        start: date,
        end: date,
        page: int = 1,
        min_votes: int = 0,
    ) -> dict[str, object]:
        self.windows.append((media_type, start, end, min_votes))
        return {"total_pages": 1, "results": [DISCOVER_ITEM]}

    def discover_by_votes(
        self,
        page: int = 1,
        min_votes: int = 500,
        genre_id: int | None = None,
    ) -> dict[str, object]:
        self.promotion_min_votes.append(min_votes)
        return {"total_pages": 1, "results": [DISCOVER_ITEM]}

    def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object]:
        if self.details_override is not None:
            return {**self.details_override, "id": tmdb_id}
        if media_type == "series":
            return {**SERIES_DETAILS, "id": tmdb_id}
        return {**MOVIE_DETAILS, "id": tmdb_id}


def _apply(
    task: object,
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    client: FakeSyncClient,
) -> dict[str, int]:
    monkeypatch.setattr("app.tasks.catalog.sync_tmdb_client", lambda _: client)
    init_worker_runtime(test_settings)
    try:
        result = task.apply().get()
    finally:
        dispose_worker_runtime()
    sync_session.expire_all()
    return result


def test_sync_recent_movies_inserts_new_movies(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeSyncClient()

    result = _apply(sync_recent_movies, sync_session, test_settings, monkeypatch, client)

    assert result == {"discovered": 1, "inserted": 1, "updated": 0, "skipped": 0, "failed": 0}
    movie = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 11, Movie.media_type == "movie"))
    assert movie is not None
    assert movie.title == "Fresh Release"
    today = datetime.now(UTC).date()
    assert client.windows == [("movie", today - timedelta(days=7), today, 0)]


def test_sync_recent_movies_refreshes_existing_rows(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sync_session.add(Movie(tmdb_id=11, title="Stale", media_type="movie", tmdb_score=5.0, vote_count=3, popularity=0.5))
    sync_session.commit()
    client = FakeSyncClient()

    result = _apply(sync_recent_movies, sync_session, test_settings, monkeypatch, client)

    assert result == {"discovered": 1, "inserted": 0, "updated": 1, "skipped": 0, "failed": 0}
    movie = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 11, Movie.media_type == "movie"))
    assert movie is not None
    assert movie.tmdb_score == 7.2
    assert movie.vote_count == 20
    assert movie.popularity == 3.0


def test_sync_recent_series_inserts_series(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeSyncClient()

    result = _apply(sync_recent_series, sync_session, test_settings, monkeypatch, client)

    assert result["inserted"] == 1
    series = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 11, Movie.media_type == "series"))
    assert series is not None
    assert series.title == "Fresh Series"
    assert series.release_date == date(2026, 11, 18)


def test_sync_recent_skips_unreleased_titles(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeSyncClient(details_override={**MOVIE_DETAILS, "status": "Post Production"})

    result = _apply(sync_recent_movies, sync_session, test_settings, monkeypatch, client)

    assert result == {"discovered": 1, "inserted": 0, "updated": 0, "skipped": 1, "failed": 0}
    assert sync_session.scalar(select(Movie).where(Movie.tmdb_id == 11, Movie.media_type == "movie")) is None


def test_sync_recent_passes_the_vote_threshold_from_settings(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeSyncClient()
    settings = test_settings.model_copy(update={"tmdb_sync_min_vote_count": 5})
    monkeypatch.setattr("app.tasks.catalog.sync_tmdb_client", lambda _: client)
    monkeypatch.setattr("app.tasks.catalog.get_settings", lambda: settings)
    init_worker_runtime(test_settings)
    try:
        sync_recent_movies.apply().get()
    finally:
        dispose_worker_runtime()

    assert len(client.windows) == 1
    media_type, start, end, min_votes = client.windows[0]
    assert media_type == "movie"
    assert min_votes == 5


def _apply_signal_task(
    task: object,
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    update: dict[str, object],
) -> dict[str, int]:
    settings = test_settings.model_copy(update=update)
    monkeypatch.setattr("app.tasks.catalog.get_settings", lambda: settings)
    init_worker_runtime(test_settings)
    try:
        result = task.apply().get()
    finally:
        dispose_worker_runtime()
    sync_session.expire_all()
    return result


def test_refresh_daily_popularity_skips_when_disabled(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = FakeDailySource([PopularityRow(tmdb_id=11, popularity=9.0, adult=False)])
    monkeypatch.setattr("app.tasks.catalog.tmdb_daily_export_client", lambda: source)

    result = _apply_signal_task(
        refresh_daily_popularity, sync_session, test_settings, monkeypatch, {"signal_daily_popularity_enabled": False}
    )

    assert result == {"scanned": 0, "updated": 0, "unchanged": 0, "skipped": 0, "failed": 0}


def test_refresh_daily_popularity_updates_rows_when_enabled(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sync_session.add(Movie(tmdb_id=11, title="Film", media_type="movie", vote_count=500, popularity=1.0))
    sync_session.commit()
    source = FakeDailySource([PopularityRow(tmdb_id=11, popularity=9.0, adult=False)])
    monkeypatch.setattr("app.tasks.catalog.tmdb_daily_export_client", lambda: source)

    result = _apply_signal_task(
        refresh_daily_popularity, sync_session, test_settings, monkeypatch, {"signal_daily_popularity_enabled": True}
    )

    assert result["updated"] == 1
    assert result["failed"] == 0
    movie = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 11))
    assert movie is not None
    assert movie.popularity == 9.0
    assert movie.signals_refreshed_at is not None


def test_refresh_daily_popularity_counts_failed_when_export_missing(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = FakeDailySource(None)
    monkeypatch.setattr("app.tasks.catalog.tmdb_daily_export_client", lambda: source)

    result = _apply_signal_task(
        refresh_daily_popularity,
        sync_session,
        test_settings,
        monkeypatch,
        {"signal_daily_popularity_enabled": True, "signal_export_fallback_days": 0},
    )

    assert result["failed"] == 1
    assert result["scanned"] == 0


def test_promote_catalogue_task_skips_when_disabled(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = _apply_signal_task(
        promote_catalogue_task, sync_session, test_settings, monkeypatch, {"signal_promotion_enabled": False}
    )

    assert result == {
        "discovered": 0,
        "inserted": 0,
        "updated": 0,
        "skipped": 0,
        "failed": 0,
        "incomplete_slices": 0,
        "budget_stopped": 0,
    }


def test_promote_catalogue_task_imports_when_enabled(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeSyncClient()
    monkeypatch.setattr(
        "app.tasks.catalog.sync_tmdb_client",
        lambda _: contextlib.nullcontext(client),
    )

    result = _apply_signal_task(
        promote_catalogue_task, sync_session, test_settings, monkeypatch, {"signal_promotion_enabled": True}
    )

    assert result["inserted"] == 1
    assert result["failed"] == 0
    assert sync_session.scalar(select(Movie).where(Movie.tmdb_id == 11, Movie.media_type == "movie")) is not None


def test_promote_catalogue_task_passes_min_votes_from_settings(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = FakeSyncClient()
    monkeypatch.setattr(
        "app.tasks.catalog.sync_tmdb_client",
        lambda _: contextlib.nullcontext(client),
    )

    _apply_signal_task(
        promote_catalogue_task,
        sync_session,
        test_settings,
        monkeypatch,
        {"signal_promotion_enabled": True, "signal_promotion_min_votes": 321},
    )

    assert client.promotion_min_votes == [321]


def test_refresh_daily_popularity_passes_min_votes_from_settings(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sync_session.add(Movie(tmdb_id=11, title="Film", media_type="movie", vote_count=150, popularity=1.0))
    sync_session.commit()
    source = FakeDailySource([PopularityRow(tmdb_id=11, popularity=9.0, adult=False)])
    monkeypatch.setattr("app.tasks.catalog.tmdb_daily_export_client", lambda: source)

    result = _apply_signal_task(
        refresh_daily_popularity,
        sync_session,
        test_settings,
        monkeypatch,
        {"signal_daily_popularity_enabled": True, "signal_popularity_min_votes": 200},
    )

    assert result["updated"] == 0
    assert result["skipped"] == 1


def test_fill_external_scores_skips_when_disabled(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_movie(sync_session, 27205, tmdb_score=8.8)
    client = FakeExternalRatingsClient()
    client.titles = {27205: external_title(27205, [{"source": "imdb", "score": 88, "votes": 100}])}
    monkeypatch.setattr(
        "app.tasks.catalog.mdblist_client",
        lambda settings: contextlib.nullcontext(client),
    )

    result = _apply_signal_task(
        fill_external_scores_task, sync_session, test_settings, monkeypatch, {"mdblist_fill_enabled": False}
    )

    assert result == {
        "batches": 0,
        "titles": 0,
        "ratings_stored": 0,
        "blended": 0,
        "missing": 0,
        "failed_batches": 0,
        "quota_stopped": 0,
        "already_running": 0,
    }
    assert client.calls == 0
    sync_session.expire_all()
    movie = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 27205))
    assert movie is not None
    assert movie.external_synced_at is None


def test_fill_external_scores_fills_when_enabled(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_movie(sync_session, 27205, tmdb_score=8.8)
    client = FakeExternalRatingsClient()
    client.titles = {27205: external_title(27205, [{"source": "imdb", "score": 88, "votes": 100}])}
    monkeypatch.setattr(
        "app.tasks.catalog.mdblist_client",
        lambda settings: contextlib.nullcontext(client),
    )

    result = _apply_signal_task(
        fill_external_scores_task, sync_session, test_settings, monkeypatch, {"mdblist_fill_enabled": True}
    )

    assert result["titles"] == 1
    assert result["blended"] == 1
    assert result["failed_batches"] == 0
    sync_session.expire_all()
    movie = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 27205))
    assert movie is not None
    assert movie.external_score == pytest.approx(8.8)


def test_fill_external_scores_warns_when_a_batch_fails(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    seed_movie(sync_session, 4242, tmdb_score=8.0)
    client = FakeExternalRatingsClient(fail=True)
    monkeypatch.setattr(
        "app.tasks.catalog.mdblist_client",
        lambda settings: contextlib.nullcontext(client),
    )

    with caplog.at_level(logging.WARNING, logger="app.tasks.catalog"):
        result = _apply_signal_task(
            fill_external_scores_task,
            sync_session,
            test_settings,
            monkeypatch,
            {"mdblist_fill_enabled": True},
        )

    assert result["failed_batches"] == 1
    finished = [record for record in caplog.records if "MDBList external score fill finished" in record.getMessage()]
    assert finished[-1].levelno == logging.WARNING
    assert finished[-1].failed == 1


def test_fill_external_scores_passes_max_batches_from_settings(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for index in range(201):
        seed_movie(sync_session, 3000 + index, tmdb_score=8.0)
    client = FakeExternalRatingsClient()
    client.titles = {3000 + index: external_title(3000 + index) for index in range(201)}
    monkeypatch.setattr(
        "app.tasks.catalog.mdblist_client",
        lambda settings: contextlib.nullcontext(client),
    )

    result = _apply_signal_task(
        fill_external_scores_task,
        sync_session,
        test_settings,
        monkeypatch,
        {"mdblist_fill_enabled": True, "mdblist_max_batches_per_run": 1},
    )

    assert result["batches"] == 1
    assert result["titles"] == 200
    assert len(client.requested) == 1
    assert len(client.requested[0]) == 200


def test_sync_recent_skips_embedding_enqueue_when_tier_gated(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    enqueued: list[int] = []
    monkeypatch.setattr("app.services.catalog.enqueue_movie_embedding", enqueued.append)
    client = FakeSyncClient()
    monkeypatch.setattr("app.tasks.catalog.sync_tmdb_client", lambda _: client)

    result = _apply_signal_task(
        sync_recent_movies, sync_session, test_settings, monkeypatch, {"embedding_tier_enabled": True}
    )

    assert result["inserted"] == 1
    assert enqueued == []


def test_sync_recent_enqueues_embeddings_when_tier_flag_off(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    enqueued: list[int] = []
    monkeypatch.setattr("app.services.catalog.enqueue_movie_embedding", enqueued.append)
    client = FakeSyncClient()
    monkeypatch.setattr("app.tasks.catalog.sync_tmdb_client", lambda _: client)

    result = _apply_signal_task(
        sync_recent_movies, sync_session, test_settings, monkeypatch, {"embedding_tier_enabled": False}
    )

    assert result["inserted"] == 1
    movie = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 11, Movie.media_type == "movie"))
    assert movie is not None
    assert enqueued == [movie.id]


def test_promote_catalogue_task_enqueues_embeddings_when_tier_flag_off(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    enqueued: list[int] = []
    monkeypatch.setattr("app.services.catalog.enqueue_movie_embedding", enqueued.append)
    client = FakeSyncClient()
    monkeypatch.setattr(
        "app.tasks.catalog.sync_tmdb_client",
        lambda _: contextlib.nullcontext(client),
    )

    result = _apply_signal_task(
        promote_catalogue_task,
        sync_session,
        test_settings,
        monkeypatch,
        {"signal_promotion_enabled": True, "embedding_tier_enabled": False},
    )

    assert result["inserted"] == 1
    movie = sync_session.scalar(select(Movie).where(Movie.tmdb_id == 11, Movie.media_type == "movie"))
    assert movie is not None
    assert enqueued == [movie.id]


def test_promote_catalogue_task_skips_embedding_enqueue_when_tier_gated(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    enqueued: list[int] = []
    monkeypatch.setattr("app.services.catalog.enqueue_movie_embedding", enqueued.append)
    client = FakeSyncClient()
    monkeypatch.setattr(
        "app.tasks.catalog.sync_tmdb_client",
        lambda _: contextlib.nullcontext(client),
    )

    result = _apply_signal_task(
        promote_catalogue_task,
        sync_session,
        test_settings,
        monkeypatch,
        {"signal_promotion_enabled": True, "embedding_tier_enabled": True},
    )

    assert result["inserted"] == 1
    assert enqueued == []


def test_sync_recent_warns_when_items_failed(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = FakeSyncClient()
    client.get_details = lambda tmdb_id, media_type: None

    with caplog.at_level(logging.WARNING, logger="app.tasks.catalog"):
        result = _apply(sync_recent_movies, sync_session, test_settings, monkeypatch, client)

    assert result["failed"] == 1
    assert any(
        record.levelno == logging.WARNING and "TMDB catalogue sync finished" in record.getMessage()
        for record in caplog.records
    )
