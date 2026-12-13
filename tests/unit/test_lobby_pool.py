import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import rules
from app.models.group import Group, GroupMovie
from app.models.movie import Movie
from app.services.lobby_pool import select_normal_pool


async def test_normal_pool_excludes_adult_and_watched_group_films(db_session: AsyncSession) -> None:
    group = Group(name="Friday Film Club")
    db_session.add(group)
    kept = Movie(tmdb_id=1, title="Keep", media_type="movie", adult=False)
    adult = Movie(tmdb_id=2, title="Adult", media_type="movie", adult=True)
    watched = Movie(tmdb_id=3, title="Watched", media_type="movie", adult=False)
    db_session.add_all([kept, adult, watched])
    await db_session.flush()
    db_session.add_all(
        [
            GroupMovie(group_id=group.id, movie_id=kept.id, status="up_next"),
            GroupMovie(group_id=group.id, movie_id=watched.id, status="watched"),
        ]
    )
    await db_session.flush()

    selection = await select_normal_pool(db_session, group_id=group.id, size=10)

    assert selection.movie_ids == [kept.id]
    assert selection.strategy == rules.POOL_POPULAR


async def test_normal_pool_respects_the_size_limit(db_session: AsyncSession) -> None:
    db_session.add_all(
        [Movie(tmdb_id=100 + index, title=f"Film {index}", media_type="movie", adult=False) for index in range(10)]
    )
    await db_session.flush()

    selection = await select_normal_pool(db_session, size=3)

    assert len(selection.movie_ids) == 3


async def test_normal_pool_returns_empty_when_no_eligible_movies(db_session: AsyncSession) -> None:
    db_session.add(Movie(tmdb_id=200, title="Adult only", media_type="movie", adult=True))
    await db_session.flush()

    selection = await select_normal_pool(db_session)

    assert selection.movie_ids == []


async def test_normal_pool_uses_the_default_size(db_session: AsyncSession) -> None:
    db_session.add_all(
        [Movie(tmdb_id=300 + index, title=f"Film {index}", media_type="movie", adult=False) for index in range(30)]
    )
    await db_session.flush()

    selection = await select_normal_pool(db_session)

    assert len(selection.movie_ids) == rules.POOL_SIZE


@pytest.mark.parametrize("size", [0, -1])
async def test_normal_pool_requires_a_positive_size(db_session: AsyncSession, size: int) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        await select_normal_pool(db_session, size=size)


async def test_group_pool_falls_back_to_popular_without_an_embedding_model(
    db_session: AsyncSession,
) -> None:
    group = Group(name="Friday Film Club")
    db_session.add(group)
    db_session.add(Movie(tmdb_id=400, title="Film", media_type="movie", adult=False))
    await db_session.flush()

    selection = await select_normal_pool(db_session, group_id=group.id)

    assert selection.strategy == rules.POOL_POPULAR
