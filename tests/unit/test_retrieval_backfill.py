from collections.abc import Callable
from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.retrieval.backfill import backfill_retrieval_fields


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
