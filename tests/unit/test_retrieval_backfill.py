import logging
import sys
from collections.abc import Callable
from datetime import date

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.services.retrieval.backfill import RetrievalBackfillError, backfill_retrieval_fields
from scripts import backfill_retrieval_fields as backfill_script
from scripts.backfill_retrieval_fields import parse_args, vacuum_movies


def _create_movies(movie_factory: Callable[..., int], count: int) -> list[int]:
    return [
        movie_factory(
            title=f"Movie {index}",
            description=f"A story about subject {index}",
            genres="Drama, Comedy",
            release_date=date(2020, 1, 1),
            vote_count=index,
        )
        for index in range(count)
    ]


def _clear_retrieval_fields(session: Session, movie_ids: list[int]) -> None:
    for movie_id in movie_ids:
        session.execute(
            text(
                """
                UPDATE movies
                SET search_vector = NULL, genres_arr = NULL, release_year = NULL
                WHERE id = :id
                """
            ),
            {"id": movie_id},
        )
    session.commit()


def _retrieval_state(session: Session, movie_id: int) -> tuple[str | None, list[str] | None, int | None]:
    row = session.execute(
        text("SELECT search_vector::text, genres_arr, release_year FROM movies WHERE id = :id"),
        {"id": movie_id},
    ).one()
    return row[0], row[1], row[2]


def test_backfill_populates_null_retrieval_fields(sync_session: Session, movie_factory: Callable[..., int]) -> None:
    movie_ids = _create_movies(movie_factory, 3)
    _clear_retrieval_fields(sync_session, movie_ids)

    processed = backfill_retrieval_fields(sync_session, batch_size=2)

    assert processed == 3
    for movie_id in movie_ids:
        search_vector, genres, release_year = _retrieval_state(sync_session, movie_id)
        assert search_vector
        assert genres == ["Drama", "Comedy"]
        assert release_year == 2020


def _fail_second_update(monkeypatch: pytest.MonkeyPatch) -> None:
    original = Session.execute
    updates = 0

    def flaky(self, statement, *args, **kwargs):
        nonlocal updates
        if "UPDATE movies" in str(statement):
            updates += 1
            if updates == 2:
                raise SQLAlchemyError("update failed")
        return original(self, statement, *args, **kwargs)

    monkeypatch.setattr(Session, "execute", flaky)


def test_backfill_skips_a_failed_batch_and_reports_counts(
    sync_session: Session, movie_factory: Callable[..., int], monkeypatch: pytest.MonkeyPatch
) -> None:
    movie_ids = _create_movies(movie_factory, 3)
    _clear_retrieval_fields(sync_session, movie_ids)
    _fail_second_update(monkeypatch)

    with pytest.raises(RetrievalBackfillError) as caught:
        backfill_retrieval_fields(sync_session, batch_size=1)

    assert caught.value.processed == 2
    assert caught.value.failed_batches == 1
    assert _retrieval_state(sync_session, movie_ids[0])[0]
    assert _retrieval_state(sync_session, movie_ids[1])[0] is None
    assert _retrieval_state(sync_session, movie_ids[2])[0]


def test_backfill_fail_fast_stops_at_the_failed_batch(
    sync_session: Session, movie_factory: Callable[..., int], monkeypatch: pytest.MonkeyPatch
) -> None:
    movie_ids = _create_movies(movie_factory, 3)
    _clear_retrieval_fields(sync_session, movie_ids)
    _fail_second_update(monkeypatch)

    with pytest.raises(SQLAlchemyError, match="update failed"):
        backfill_retrieval_fields(sync_session, batch_size=1, fail_fast=True)

    assert _retrieval_state(sync_session, movie_ids[0])[0]
    assert _retrieval_state(sync_session, movie_ids[1])[0] is None
    assert _retrieval_state(sync_session, movie_ids[2])[0] is None


def test_backfill_is_idempotent(sync_session: Session, movie_factory: Callable[..., int]) -> None:
    movie_ids = _create_movies(movie_factory, 2)
    _clear_retrieval_fields(sync_session, movie_ids)

    assert backfill_retrieval_fields(sync_session, batch_size=1) == 2
    assert backfill_retrieval_fields(sync_session, batch_size=1) == 0


def test_backfill_respects_limit(sync_session: Session, movie_factory: Callable[..., int]) -> None:
    movie_ids = _create_movies(movie_factory, 5)
    _clear_retrieval_fields(sync_session, movie_ids)

    assert backfill_retrieval_fields(sync_session, batch_size=2, limit=3) == 3
    remaining = sync_session.scalar(text("SELECT count(*) FROM movies WHERE search_vector IS NULL"))
    assert remaining == 2

    assert backfill_retrieval_fields(sync_session, batch_size=2) == 2


def test_backfill_matches_trigger_output(sync_session: Session, movie_factory: Callable[..., int]) -> None:
    triggered = movie_factory(
        title="Dune",
        description="A noble family at war.",
        genres="Science Fiction, Adventure",
        release_date=date(2021, 10, 22),
        vote_count=100,
    )
    backfilled = movie_factory(
        title="Dune",
        description="A noble family at war.",
        genres="Science Fiction, Adventure",
        release_date=date(2021, 10, 22),
        vote_count=100,
    )
    _clear_retrieval_fields(sync_session, [backfilled])

    backfill_retrieval_fields(sync_session, batch_size=1)

    assert _retrieval_state(sync_session, triggered) == _retrieval_state(sync_session, backfilled)


def test_backfill_rejects_invalid_batches(sync_session: Session) -> None:
    with pytest.raises(ValueError, match="batch_size must be positive"):
        backfill_retrieval_fields(sync_session, batch_size=0)
    with pytest.raises(ValueError, match="limit must not be negative"):
        backfill_retrieval_fields(sync_session, limit=-1)


def test_backfill_accepts_zero_limit(sync_session: Session) -> None:
    assert backfill_retrieval_fields(sync_session, limit=0) == 0


def test_backfill_parity_for_null_fields(sync_session: Session, movie_factory: Callable[..., int]) -> None:
    triggered = movie_factory(title="Sparse", vote_count=1)
    backfilled = movie_factory(title="Sparse", vote_count=1)
    _clear_retrieval_fields(sync_session, [backfilled])

    backfill_retrieval_fields(sync_session, batch_size=1)

    assert _retrieval_state(sync_session, triggered) == _retrieval_state(sync_session, backfilled)


def test_vacuum_movies_runs_analyze(test_database: Settings) -> None:
    engine = create_engine(test_database.sqlalchemy_url, pool_pre_ping=True)
    try:
        vacuum_movies(engine)
    finally:
        engine.dispose()


def test_parse_args_no_vacuum(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["backfill_retrieval_fields.py", "--no-vacuum"])

    args = parse_args()

    assert args.no_vacuum is True


def test_main_exits_one_and_reports_partial_counts_on_batch_failures(
    monkeypatch: pytest.MonkeyPatch, test_settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(session: Session, **kwargs: object) -> int:
        raise RetrievalBackfillError("2 batch(es) failed", processed=5, failed_batches=2)

    monkeypatch.setattr(backfill_script, "Settings", lambda: test_settings)
    monkeypatch.setattr(backfill_script, "backfill_retrieval_fields", fail)
    monkeypatch.setattr(sys, "argv", ["backfill_retrieval_fields.py", "--no-vacuum"])

    with caplog.at_level(logging.INFO, logger="scripts.backfill_retrieval_fields"):
        exit_code = backfill_script.main()

    assert exit_code == 1
    finished = [record for record in caplog.records if "retrieval backfill finished:" in record.getMessage()]
    assert finished[-1].levelno == logging.WARNING
    assert finished[-1].updated == 5
    assert finished[-1].failed == 2
    assert finished[-1].failed_batches == 2


def test_main_exits_zero_on_success(monkeypatch: pytest.MonkeyPatch, test_settings: Settings) -> None:
    monkeypatch.setattr(backfill_script, "Settings", lambda: test_settings)
    monkeypatch.setattr(backfill_script, "backfill_retrieval_fields", lambda session, **kwargs: 7)
    monkeypatch.setattr(sys, "argv", ["backfill_retrieval_fields.py", "--no-vacuum"])

    assert backfill_script.main() == 0
