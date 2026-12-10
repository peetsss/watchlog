import math
from collections.abc import Callable
from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.retrieval import SearchFilters, search
from app.services.retrieval.lexical import normalize


def test_normalize_collapses_whitespace() -> None:
    assert normalize("  Inception \n  dream ") == "Inception dream"


async def test_lexical_exact_title_ranks_first(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_factory(title="Inception", vote_count=100, release_date=date(2010, 7, 16))
    movie_factory(title="Interstellar", vote_count=90, release_date=date(2014, 11, 5))
    movie_factory(title="The Matrix", vote_count=80, release_date=date(1999, 3, 31))

    hits = await search(db_session, "Inception")

    assert hits
    assert hits[0].movie.title == "Inception"


async def test_lexical_tolerates_typos(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_factory(title="Inception", vote_count=100, release_date=date(2010, 7, 16))
    movie_factory(title="Interstellar", vote_count=90, release_date=date(2014, 11, 5))

    hits = await search(db_session, "Incepton")

    assert "Inception" in [hit.movie.title for hit in hits]


async def test_lexical_matches_description_without_title_trigram(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    movie_factory(
        title="The Quiet Hour",
        description="A documentary about penguins in Antarctica",
        vote_count=10,
        release_date=date(2020, 1, 1),
    )

    hits = await search(db_session, "penguins")

    assert [hit.movie.title for hit in hits] == ["The Quiet Hour"]


async def test_lexical_unaccents_titles(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_factory(title="Amélie", vote_count=100, release_date=date(2001, 4, 25))

    hits = await search(db_session, "amelie")

    assert hits
    assert hits[0].movie.title == "Amélie"


async def test_lexical_handles_null_search_vector(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_id = movie_factory(title="Inception", vote_count=100, release_date=date(2010, 7, 16))
    await db_session.execute(text("UPDATE movies SET search_vector = NULL WHERE id = :id"), {"id": movie_id})
    await db_session.commit()

    hits = await search(db_session, "Inception")

    assert hits
    assert hits[0].movie.id == movie_id
    assert all(math.isfinite(hit.score) for hit in hits)


async def test_lexical_applies_genre_year_and_runtime_filters(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    movie_factory(
        title="Dune",
        genres="Science Fiction, Adventure",
        release_date=date(2021, 10, 22),
        runtime=155,
        vote_count=100,
    )
    movie_factory(
        title="Dune",
        genres="Science Fiction, Adventure",
        release_date=date(1984, 12, 14),
        runtime=137,
        vote_count=50,
    )
    movie_factory(
        title="Dune Drifter",
        genres="Drama",
        release_date=date(2020, 1, 1),
        runtime=90,
        vote_count=10,
    )

    hits = await search(
        db_session,
        "Dune",
        SearchFilters(genres=("Science Fiction",), year_from=2000, max_runtime=160),
    )

    assert hits
    assert all(hit.movie.release_year is not None and hit.movie.release_year >= 2000 for hit in hits)
    assert all(hit.movie.title != "Dune Drifter" for hit in hits)


async def test_lexical_filters_media_type(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_factory(title="The Bear", media_type="movie", vote_count=100)
    movie_factory(title="The Bear", media_type="series", vote_count=100)

    hits = await search(db_session, "The Bear", SearchFilters(media_type="series"))

    assert hits
    assert all(hit.movie.media_type == "series" for hit in hits)


async def test_lexical_filters_year_boundaries(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_factory(title="Dune", release_date=date(1980, 1, 1), vote_count=100)
    movie_factory(title="Dune", release_date=date(1989, 12, 31), vote_count=100)
    movie_factory(title="Dune", release_date=date(1979, 12, 31), vote_count=100)

    hits = await search(db_session, "Dune", SearchFilters(year_from=1980, year_to=1989))

    assert hits
    assert all(hit.movie.release_year in {1980, 1989} for hit in hits)


async def test_lexical_filters_votes_and_exclusions(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    low = movie_factory(title="Inception", vote_count=10)
    high = movie_factory(title="Inception", vote_count=500)
    excluded = movie_factory(title="Inception", vote_count=1000)

    hits = await search(
        db_session,
        "Inception",
        SearchFilters(min_votes=100, exclude_movie_ids=(excluded,)),
    )

    ids = {hit.movie.id for hit in hits}
    assert high in ids
    assert low not in ids
    assert excluded not in ids


async def test_lexical_excludes_adult_titles(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_factory(title="Inception", vote_count=100, release_date=date(2010, 7, 16))
    movie_factory(title="Inception After Dark", adult=True, vote_count=5000)

    hits = await search(db_session, "Inception")

    assert hits
    assert all(hit.movie.title != "Inception After Dark" for hit in hits)


async def test_empty_query_returns_popular_movies(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    quiet = movie_factory(title="Quiet", vote_count=1)
    loud = movie_factory(title="Loud", vote_count=1000)

    hits = await search(db_session, "")

    assert [hit.movie.id for hit in hits][:2] == [loud, quiet]


async def test_lexical_returns_empty_when_nothing_matches(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    movie_factory(title="Inception", vote_count=100)

    assert await search(db_session, "zzzzzz") == []


async def test_search_rejects_non_positive_limit(db_session: AsyncSession) -> None:
    with pytest.raises(ValueError, match="limit must be positive"):
        await search(db_session, "Inception", limit=0)


async def test_trigger_refreshes_search_vector_on_update(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    movie_id = movie_factory(
        title="The Quiet Hour",
        description="A story about mountains",
        vote_count=10,
        release_date=date(2020, 1, 1),
    )
    await db_session.execute(
        text("UPDATE movies SET description = 'A documentary about penguins' WHERE id = :id"),
        {"id": movie_id},
    )
    await db_session.commit()

    hits = await search(db_session, "penguins")

    assert [hit.movie.id for hit in hits] == [movie_id]
