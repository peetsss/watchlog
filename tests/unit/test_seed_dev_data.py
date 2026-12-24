from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.group import Group, GroupMembership, GroupMovie
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.user import User
from scripts.seed_dev_data import (
    MOVIE_FIXTURES,
    SCORES,
    MovieFixture,
    _get_or_create_movie,
    seed,
)


def _count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def test_movie_fixtures_have_display_metadata() -> None:
    for fixture in MOVIE_FIXTURES:
        assert fixture.description
        assert fixture.genres
        assert fixture.director
        assert fixture.writers
        assert fixture.actors
        assert fixture.poster_path
        assert fixture.backdrop_path
        assert fixture.runtime > 0
        assert fixture.tmdb_score > 0
        assert fixture.vote_count > 0


@pytest.mark.parametrize(
    "fixture",
    MOVIE_FIXTURES,
    ids=[str(fixture.tmdb_id) for fixture in MOVIE_FIXTURES],
)
def test_get_or_create_movie_persists_display_metadata(
    sync_session: Session,
    fixture: MovieFixture,
) -> None:
    movie = _get_or_create_movie(sync_session, fixture)
    sync_session.flush()

    assert movie.id > 0
    assert movie.media_type == "movie"
    assert movie.title == fixture.title
    assert movie.original_title == fixture.title
    assert movie.status == "Released"
    assert movie.original_language == "en"
    assert movie.adult is False
    assert movie.description == fixture.description
    assert movie.genres == fixture.genres
    assert movie.director == fixture.director
    assert movie.writers == fixture.writers
    assert movie.actors == fixture.actors
    assert movie.runtime == fixture.runtime
    assert movie.release_date == fixture.release_date
    assert movie.poster_path == fixture.poster_path
    assert movie.backdrop_path == fixture.backdrop_path
    assert movie.tmdb_score == fixture.tmdb_score
    assert movie.vote_count == fixture.vote_count


def test_get_or_create_movie_reuses_existing_row_and_preserves_credits(sync_session: Session) -> None:
    fixture = MOVIE_FIXTURES[0]
    existing = Movie(
        tmdb_id=fixture.tmdb_id,
        media_type="movie",
        title="Existing Inception",
        director="Curated Director",
        writers="Curated Writer",
        actors="Curated Actor",
    )
    sync_session.add(existing)
    sync_session.flush()

    movie = _get_or_create_movie(sync_session, fixture)

    assert movie.id == existing.id
    assert movie.title == "Existing Inception"
    assert movie.director == "Curated Director"
    assert movie.writers == "Curated Writer"
    assert movie.actors == "Curated Actor"
    assert _count(sync_session, Movie) == 1


def test_get_or_create_movie_fills_only_missing_credits(sync_session: Session) -> None:
    fixture = MOVIE_FIXTURES[0]
    existing = Movie(
        tmdb_id=fixture.tmdb_id,
        media_type="movie",
        title=fixture.title,
        director="Curated Director",
    )
    sync_session.add(existing)
    sync_session.flush()

    movie = _get_or_create_movie(sync_session, fixture)

    assert movie.director == "Curated Director"
    assert movie.writers == fixture.writers
    assert movie.actors == fixture.actors
    assert _count(sync_session, Movie) == 1


def test_get_or_create_movie_does_not_reuse_a_series_row(sync_session: Session) -> None:
    fixture = MOVIE_FIXTURES[0]
    series = Movie(tmdb_id=fixture.tmdb_id, media_type="series", title="Inception series")
    sync_session.add(series)
    sync_session.flush()

    movie = _get_or_create_movie(sync_session, fixture)

    assert movie.id != series.id
    assert movie.media_type == "movie"
    assert _count(sync_session, Movie) == 2


def test_seed_backfills_credits_on_an_existing_demo_movie(sync_session: Session) -> None:
    fixture = MOVIE_FIXTURES[0]
    existing = Movie(tmdb_id=fixture.tmdb_id, media_type="movie", title=fixture.title)
    sync_session.add(existing)
    sync_session.flush()
    existing_id = existing.id
    sync_session.commit()

    seed(sync_session, quiet=True)
    sync_session.expire_all()

    movie = sync_session.get(Movie, existing_id)
    assert movie is not None
    assert movie.director == fixture.director
    assert movie.writers == fixture.writers
    assert movie.actors == fixture.actors
    assert _count(sync_session, Movie) == len(MOVIE_FIXTURES)


def test_seed_is_idempotent(sync_session: Session) -> None:
    seed(sync_session, quiet=True)
    sync_session.expire_all()
    seed(sync_session, quiet=True)

    assert _count(sync_session, User) == 3
    assert _count(sync_session, Group) == 1
    assert _count(sync_session, GroupMembership) == 3
    assert _count(sync_session, Movie) == len(MOVIE_FIXTURES)
    assert _count(sync_session, GroupMovie) == len(MOVIE_FIXTURES)
    assert _count(sync_session, PersonalEntry) == sum(len(scores) for scores in SCORES.values())
    entries = sync_session.execute(
        select(User.username, Movie.tmdb_id, PersonalEntry.status, PersonalEntry.score)
        .join(User, User.id == PersonalEntry.user_id)
        .join(Movie, Movie.id == PersonalEntry.movie_id)
        .order_by(User.username, Movie.tmdb_id)
    ).all()
    expected = sorted(
        (username, tmdb_id, "watched", Decimal(str(score)))
        for tmdb_id, scores in SCORES.items()
        for username, score in scores.items()
    )
    assert entries == expected
    group_movies = dict(
        sync_session.execute(
            select(Movie.tmdb_id, GroupMovie.status)
            .join(GroupMovie, GroupMovie.movie_id == Movie.id)
            .order_by(Movie.tmdb_id)
        ).all()
    )
    assert group_movies == {
        27205: "watched",
        155: "up_next",
        157336: "up_next",
        120467: "up_next",
        346648: "up_next",
        545611: "up_next",
        346698: "up_next",
        872585: "up_next",
        569094: "up_next",
        666277: "up_next",
    }


def test_demo_dataset_contract() -> None:
    tmdb_ids = {fixture.tmdb_id for fixture in MOVIE_FIXTURES}

    assert tmdb_ids == {
        27205,
        155,
        157336,
        120467,
        346648,
        545611,
        346698,
        872585,
        569094,
        666277,
    }
    assert set(SCORES) <= tmdb_ids
    assert sum(len(scores) for scores in SCORES.values()) == 4
