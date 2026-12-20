from __future__ import annotations

import argparse
import asyncio
import math
import random
import sys
from decimal import Decimal
from pathlib import Path
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import Settings  # noqa: E402
from app.core.db import create_engine, create_sessionmaker  # noqa: E402
from app.models.embedding import MovieEmbedding  # noqa: E402
from app.models.group import Group, GroupMembership, GroupMovie  # noqa: E402
from app.models.movie import Movie  # noqa: E402
from app.models.personal import PersonalEntry  # noqa: E402
from app.models.user import User  # noqa: E402
from app.services.embeddings import EMBED_DIMENSIONS  # noqa: E402

GENRES: Final[tuple[str, ...]] = (
    "Drama",
    "Comedy",
    "Horror",
    "Action",
    "Romance",
    "Thriller",
    "Animation",
    "Documentary",
)
MOVIES_PER_GENRE: Final[int] = 12
GROUPS_PER_GENRE: Final[int] = 2
LIKES_PER_GROUP: Final[int] = 6
FIRST_TMDB_ID: Final[int] = 900000
SYNTHETIC_IMDB_PREFIX: Final[str] = "eval-synthetic-"
TOTAL_MOVIES: Final[int] = len(GENRES) * MOVIES_PER_GENRE


def _vector(genre_index: int, movie_index: int) -> list[float]:
    values = [0.0] * EMBED_DIMENSIONS
    values[genre_index] = 1.0
    values[32 + genre_index] = 0.4
    values[128 + movie_index] = 0.05
    return values


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed the synthetic recommendation corpus.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="required; truncate the application tables before seeding on a disposable database",
    )
    return parser.parse_args()


async def _reset(session: AsyncSession) -> None:
    await session.execute(text("TRUNCATE TABLE groups, users, movies RESTART IDENTITY CASCADE"))
    await session.flush()


async def _seed(session: AsyncSession, settings: Settings) -> None:
    await _reset(session)
    rng = random.Random(42)
    movies: dict[str, list[Movie]] = {}
    movie_index = 0
    for genre_index, genre in enumerate(GENRES):
        movies[genre] = []
        for position in range(MOVIES_PER_GENRE):
            tmdb_score = round(min(9.5, max(3.0, rng.gauss(6.7, 1.1))), 1)
            vote_count = int(min(40000, max(0, rng.lognormvariate(math.log(900), 0.9))))
            popularity = round(vote_count * rng.uniform(0.4, 2.5) + rng.uniform(0.0, 80.0), 2)
            released = rng.random() > 0.08
            external_score = (
                round(min(10.0, max(1.0, tmdb_score + rng.gauss(0.0, 0.8))), 2) if rng.random() > 0.15 else None
            )
            movie = Movie(
                tmdb_id=FIRST_TMDB_ID + movie_index,
                imdb_id=f"{SYNTHETIC_IMDB_PREFIX}{movie_index}",
                title=f"{genre} Film {position + 1}",
                media_type="movie",
                status="Released" if released else "Post Production",
                poster_path=f"/synthetic-{movie_index}.jpg" if rng.random() > 0.06 else None,
                genres=genre,
                genres_arr=[genre],
                popularity=popularity,
                vote_count=vote_count,
                tmdb_score=tmdb_score,
                external_score=external_score,
                adult=False,
            )
            session.add(movie)
            await session.flush()
            session.add(
                MovieEmbedding(
                    movie_id=movie.id,
                    model=settings.embedding_model,
                    model_digest=settings.embedding_model_digest,
                    dimensions=EMBED_DIMENSIONS,
                    source_digest="synthetic",
                    embedding=_vector(genre_index, movie_index),
                )
            )
            movies[genre].append(movie)
            movie_index += 1

    group_index = 0
    for genre in GENRES:
        for _ in range(GROUPS_PER_GENRE):
            group = Group(name=f"Eval {genre} Club {group_index + 1}")
            user = User(
                username=f"eval-critic-{group_index + 1}",
                email=f"eval-critic-{group_index + 1}@example.com",
                password_hash="unused",
            )
            session.add_all([group, user])
            await session.flush()
            session.add(GroupMembership(group_id=group.id, user_id=user.id))
            for movie in rng.sample(movies[genre], LIKES_PER_GROUP):
                group_movie = GroupMovie(group_id=group.id, movie_id=movie.id, status="watched")
                session.add(group_movie)
                await session.flush()
                session.add(
                    PersonalEntry(
                        user_id=user.id,
                        movie_id=movie.id,
                        status="watched",
                        score=Decimal(str(rng.choice((8, 9, 10)))),
                    )
                )
            group_index += 1
    await session.commit()


async def main() -> None:
    args = parse_args()
    if not args.reset:
        raise SystemExit("--reset is required; this truncates the application tables")
    settings = Settings()
    engine = create_engine(settings)
    sessionmaker = create_sessionmaker(engine)
    try:
        async with sessionmaker() as session:
            await _seed(session, settings)
    finally:
        await engine.dispose()
    print(f"seeded {TOTAL_MOVIES} movies and {len(GENRES) * GROUPS_PER_GENRE} groups")


if __name__ == "__main__":
    asyncio.run(main())
