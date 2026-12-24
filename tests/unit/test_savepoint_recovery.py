import pytest
from fastapi import FastAPI
from sqlalchemy import Engine, create_engine, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.models.movie import Movie
from app.models.user import User
from app.services.auth import create_user
from app.services.catalog import import_catalogue_items
from app.services.movies import fetch_movie_details, get_or_create_movie_from_details

MOVIE_DETAILS: dict[str, object] = {
    "id": 438631,
    "title": "Dune",
    "overview": "A noble family becomes embroiled in a war.",
    "release_date": "2021-10-22",
    "genres": [{"name": "Science Fiction"}],
}


@pytest.fixture(autouse=True)
def _no_embedding_enqueue(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.services.catalog.enqueue_movie_embedding", lambda movie_id: None)


class RacingMovieClient:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self.sessionmaker = sessionmaker

    async def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object] | None:
        async with self.sessionmaker() as other:
            other.add(Movie(tmdb_id=tmdb_id, media_type=media_type, title="Existing"))
            await other.commit()
        return MOVIE_DETAILS


class RacingCatalogueClient:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.calls = 0

    def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object] | None:
        self.calls += 1
        if self.calls == 1:
            with Session(bind=self.engine) as other:
                other.add(Movie(tmdb_id=tmdb_id, media_type=media_type, title="Existing"))
                other.commit()
        return {
            "id": tmdb_id,
            "title": f"Film {tmdb_id}",
            "status": "Released",
            "overview": "A fresh release.",
            "adult": False,
            "release_date": "2026-01-15",
        }


async def test_create_user_recovers_from_a_concurrent_insert(
    app: FastAPI,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def conflicting_hash(_password: str) -> str:
        async with app.state.sessionmaker() as other:
            other.add(User(username="alice", email="alice@example.com", password_hash="unused"))
            await other.commit()
        return "hashed"

    monkeypatch.setattr("app.services.auth.hash_password", conflicting_hash)

    with pytest.raises(AppError) as exc_info:
        await create_user(db_session, "alice", "alice@example.com", "correct horse")

    assert exc_info.value.code == "username_taken"
    assert exc_info.value.status_code == 409
    assert await db_session.scalar(select(func.count(User.id))) == 1


async def test_movie_import_uses_row_inserted_during_tmdb_fetch(
    app: FastAPI,
    db_session: AsyncSession,
) -> None:
    details = await fetch_movie_details(
        RacingMovieClient(app.state.sessionmaker),
        438631,
        "movie",
    )
    movie = await get_or_create_movie_from_details(db_session, 438631, "movie", details)

    assert movie.title == "Existing"
    assert await db_session.scalar(select(func.count(Movie.id))) == 1


def test_catalogue_import_recovers_from_a_concurrent_insert(
    sync_session: Session,
    test_database: Settings,
) -> None:
    engine = create_engine(test_database.sqlalchemy_url, pool_pre_ping=True)
    try:
        stats = import_catalogue_items(
            sync_session,
            RacingCatalogueClient(engine),
            "movie",
            [
                {"id": 11, "vote_average": 7.0, "vote_count": 10, "popularity": 1.0},
                {"id": 12, "vote_average": 7.0, "vote_count": 10, "popularity": 1.0},
            ],
            refresh_existing=False,
        )
    finally:
        engine.dispose()

    assert stats.inserted == 1
    assert stats.skipped == 1
    assert stats.failed == 0
    assert sync_session.scalar(select(func.count(Movie.id))) == 2
