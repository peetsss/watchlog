import random
from collections import Counter, deque
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from math import log2
from typing import Final
from uuid import UUID

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import rules
from app.models.embedding import MovieEmbedding
from app.models.group import GroupMovie
from app.models.lobby import Lobby
from app.models.movie import Movie
from app.services import group_status
from app.services.embeddings import EMBED_DIMENSIONS
from app.services.vector_index import configure_hnsw, embedding_matches

MIN_TASTE_SCORE: Final[int] = 7
HNSW_MIN_DEPTH: Final[int] = 100
HNSW_DEPTH_MULTIPLIER: Final[int] = 4
POPULAR_CANDIDATE_MULTIPLIER: Final[int] = 8
UNKNOWN_GENRE: Final[str] = "unknown"


@dataclass(frozen=True)
class PoolSelection:
    movie_ids: list[int]
    strategy: str


async def taste_movie_ids(db: AsyncSession, group_id: UUID) -> list[int]:
    active_reviews = group_status.active_review_rows(group_id=group_id).subquery()
    reviewed = (
        select(GroupMovie.movie_id)
        .join(active_reviews, active_reviews.c.group_movie_id == GroupMovie.id)
        .where(active_reviews.c.score >= MIN_TASTE_SCORE)
        .distinct()
    )
    winners = select(Lobby.winner_movie_id).where(
        Lobby.group_id == group_id,
        Lobby.status == rules.FINISHED,
        Lobby.winner_movie_id.is_not(None),
    )
    movie_ids = set(await db.scalars(reviewed))
    movie_ids.update(movie_id for movie_id in await db.scalars(winners) if movie_id is not None)
    return sorted(movie_ids)


async def taste_centroid(
    db: AsyncSession,
    group_id: UUID,
    *,
    model: str,
    model_digest: str,
) -> list[float] | None:
    return await centroid_for_movie_ids(
        db,
        await taste_movie_ids(db, group_id),
        model=model,
        model_digest=model_digest,
    )


async def centroid_for_movie_ids(
    db: AsyncSession,
    movie_ids: Sequence[int],
    *,
    model: str,
    model_digest: str,
) -> list[float] | None:
    if not movie_ids:
        return None
    embeddings = list(
        await db.scalars(
            select(MovieEmbedding.embedding).where(
                MovieEmbedding.movie_id.in_(movie_ids),
                *embedding_matches(model, model_digest, EMBED_DIMENSIONS),
            )
        )
    )
    if not embeddings:
        return None
    vectors = [[float(value) for value in embedding] for embedding in embeddings]
    return [sum(values) / len(vectors) for values in zip(*vectors, strict=True)]


async def watched_movie_ids(db: AsyncSession, group_id: UUID) -> set[int]:
    return set(
        await db.scalars(
            select(GroupMovie.movie_id).where(
                GroupMovie.group_id == group_id,
                GroupMovie.status == group_status.WATCHED,
            )
        )
    )


async def rank_by_centroid(
    db: AsyncSession,
    centroid: Sequence[float],
    *,
    exclude_movie_ids: Collection[int],
    size: int,
    model: str,
    model_digest: str,
) -> list[int]:
    if size < 1:
        raise ValueError(f"Pool size must be at least 1, got {size}")
    distance = MovieEmbedding.embedding.cosine_distance(list(centroid))
    statement = (
        select(Movie.id)
        .join(MovieEmbedding, MovieEmbedding.movie_id == Movie.id)
        .where(
            Movie.adult.is_(False),
            *embedding_matches(model, model_digest, len(centroid)),
        )
        .order_by(distance, Movie.id)
        .limit(size)
    )
    if exclude_movie_ids:
        statement = statement.where(Movie.id.not_in(exclude_movie_ids))
    await configure_hnsw(db, max(size * HNSW_DEPTH_MULTIPLIER, HNSW_MIN_DEPTH))
    return list(await db.scalars(statement))


async def random_pool(
    db: AsyncSession,
    *,
    exclude_movie_ids: Collection[int],
    size: int,
    seed: int | None = None,
) -> list[int]:
    if size < 1:
        raise ValueError(f"Pool size must be at least 1, got {size}")
    statement = select(Movie.id).where(Movie.adult.is_(False))
    if exclude_movie_ids:
        statement = statement.where(Movie.id.not_in(exclude_movie_ids))
    if seed is not None:
        movie_ids = list(await db.scalars(statement.order_by(Movie.id)))
        return random.Random(seed).sample(movie_ids, min(size, len(movie_ids)))
    statement = statement.order_by(func.random()).limit(size)
    return list(await db.scalars(statement))


async def popular_pool(
    db: AsyncSession,
    *,
    exclude_movie_ids: Collection[int],
    size: int,
) -> list[int]:
    if size < 1:
        raise ValueError(f"Pool size must be at least 1, got {size}")
    statement = select(Movie.id).where(Movie.adult.is_(False)).order_by(*_popular_order()).limit(size)
    if exclude_movie_ids:
        statement = statement.where(Movie.id.not_in(exclude_movie_ids))
    return list(await db.scalars(statement))


async def diverse_popular_pool(
    db: AsyncSession,
    *,
    exclude_movie_ids: Collection[int],
    size: int,
) -> list[int]:
    if size < 1:
        raise ValueError(f"Pool size must be at least 1, got {size}")
    statement = (
        select(Movie.id, Movie.genres_arr)
        .where(Movie.adult.is_(False))
        .order_by(*_popular_order())
        .limit(max(size * POPULAR_CANDIDATE_MULTIPLIER, size))
    )
    if exclude_movie_ids:
        statement = statement.where(Movie.id.not_in(exclude_movie_ids))
    rows = list(await db.execute(statement))
    return _diverse_by_primary_genre(rows, size)


def _popular_order() -> tuple[ColumnElement[float], ColumnElement[int], ColumnElement[int]]:
    return (
        func.coalesce(Movie.popularity, 0.0).desc(),
        func.coalesce(Movie.vote_count, 0).desc(),
        Movie.id,
    )


def primary_genre(genres: Sequence[str] | None) -> str:
    return genres[0] if genres else UNKNOWN_GENRE


def genre_diversity(genres: Sequence[Sequence[str] | None]) -> float:
    if not genres:
        return 0.0
    counts = Counter(primary_genre(item) for item in genres)
    total = sum(counts.values())
    entropy = -sum((count / total) * log2(count / total) for count in counts.values())
    maximum = log2(total)
    return entropy / maximum if maximum else 0.0


def _diverse_by_primary_genre(
    rows: Sequence[tuple[int, Sequence[str] | None]],
    size: int,
) -> list[int]:
    buckets: dict[str, deque[int]] = {}
    for movie_id, genres in rows:
        buckets.setdefault(primary_genre(genres), deque()).append(movie_id)
    selected: list[int] = []
    while buckets and len(selected) < size:
        for genre in list(buckets):
            selected.append(buckets[genre].popleft())
            if not buckets[genre]:
                del buckets[genre]
            if len(selected) == size:
                break
    return selected
