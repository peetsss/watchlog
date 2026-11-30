from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.uow import unit_of_work
from app.models.movie import Movie
from app.models.user import User
from app.realtime.events import LobbyChanged
from app.services.auth import create_user
from app.services.lobby_events import PENDING_EVENTS_KEY, queue_event
from app.services.movies import get_or_create_movie


class FakeMovieClient:
    async def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object]:
        return {"id": tmdb_id, "title": "Dune", "media_type": media_type}


async def test_create_user_flushes_without_committing(db_session: AsyncSession) -> None:
    await create_user(db_session, "alice", "alice@example.com", "correct horse")

    await db_session.rollback()

    assert await db_session.scalar(select(User).where(User.username == "alice")) is None


async def test_get_or_create_movie_flushes_without_committing(db_session: AsyncSession) -> None:
    await get_or_create_movie(db_session, 438631, "movie", FakeMovieClient())

    await db_session.rollback()

    assert await db_session.scalar(select(Movie).where(Movie.tmdb_id == 438631)) is None


async def test_unit_of_work_commits_on_success(db_session: AsyncSession) -> None:
    async with unit_of_work(db_session):
        db_session.add(Movie(tmdb_id=700001, title="Committed", media_type="movie"))

    assert await db_session.scalar(select(Movie).where(Movie.tmdb_id == 700001)) is not None


async def test_unit_of_work_rolls_back_on_error(db_session: AsyncSession) -> None:
    with pytest.raises(RuntimeError):
        async with unit_of_work(db_session):
            db_session.add(Movie(tmdb_id=700002, title="Rolled back", media_type="movie"))
            await db_session.flush()
            raise RuntimeError("boom")

    assert await db_session.scalar(select(Movie).where(Movie.tmdb_id == 700002)) is None


async def test_unit_of_work_discards_pending_lobby_events_on_rollback(db_session: AsyncSession) -> None:
    with pytest.raises(RuntimeError):
        async with unit_of_work(db_session):
            queue_event(db_session, LobbyChanged(uuid4(), 1, "change"))
            assert PENDING_EVENTS_KEY in db_session.info
            raise RuntimeError("boom")

    assert PENDING_EVENTS_KEY not in db_session.info
