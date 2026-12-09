import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import rules
from app.models.group import Group, GroupMovie
from app.models.movie import Movie
from app.services.lobby_pool import select_pool


async def test_random_pool_excludes_adult_titles_and_group_watchlist(db_session: AsyncSession) -> None:
    group = Group(name="Friday Film Club")
    db_session.add(group)
    kept = Movie(tmdb_id=1, title="Keep", media_type="movie", adult=False)
    adult = Movie(tmdb_id=2, title="Adult", media_type="movie", adult=True)
    watched = Movie(tmdb_id=3, title="Watched", media_type="movie", adult=False)
    db_session.add_all([kept, adult, watched])
    await db_session.flush()
    db_session.add(GroupMovie(group_id=group.id, movie_id=watched.id))
    await db_session.flush()

    ids = await select_pool(db_session, group=group, size=10)

    assert ids == [kept.id]


async def test_random_pool_respects_the_size_limit(db_session: AsyncSession) -> None:
    db_session.add_all(
        [Movie(tmdb_id=100 + index, title=f"Film {index}", media_type="movie", adult=False) for index in range(10)]
    )
    await db_session.flush()

    ids = await select_pool(db_session, size=3)

    assert len(ids) == 3


async def test_random_pool_returns_empty_when_no_eligible_movies(db_session: AsyncSession) -> None:
    db_session.add(Movie(tmdb_id=200, title="Adult only", media_type="movie", adult=True))
    await db_session.flush()

    assert await select_pool(db_session) == []


async def test_random_pool_uses_the_default_size(db_session: AsyncSession) -> None:
    db_session.add_all(
        [Movie(tmdb_id=300 + index, title=f"Film {index}", media_type="movie", adult=False) for index in range(30)]
    )
    await db_session.flush()

    assert len(await select_pool(db_session)) == rules.POOL_SIZE


@pytest.mark.parametrize("size", [0, -1])
async def test_random_pool_requires_a_positive_size(db_session: AsyncSession, size: int) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        await select_pool(db_session, size=size)
