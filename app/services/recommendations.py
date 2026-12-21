import random
from collections import Counter, deque
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from math import log2
from typing import Final
from uuid import UUID

from sqlalchemy import BigInteger, ColumnElement, Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.domain.lobby import rules
from app.models.embedding import EMBED_DIMENSIONS, MovieEmbedding
from app.models.group import GroupMembership, GroupMovie
from app.models.lobby import Lobby
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.user import User
from app.services import group_status
from app.services.vector_index import configure_hnsw, configure_hnsw_sync, embedding_matches

MIN_TASTE_SCORE: Final[int] = 7
GROUP_TASTE_WEIGHT: Final[float] = 2.0 / 3.0
OPEN_EXCLUDED_STATUSES: Final[tuple[str, ...]] = ("seen", "watched")
HNSW_MIN_DEPTH: Final[int] = 100
HNSW_DEPTH_MULTIPLIER: Final[int] = 4
POPULAR_CANDIDATE_MULTIPLIER: Final[int] = 8
TIER_POPULAR_CANDIDATE_MULTIPLIER: Final[int] = 25
TOP_UP_CANDIDATE_MULTIPLIER: Final[int] = 8
DECK_MIN_VOTE_COUNT: Final[int] = 500
DECK_MIN_SCORE: Final[float] = 6.0
BAYES_PRIOR_STRENGTH: Final[int] = 1000
UNKNOWN_GENRE: Final[str] = "unknown"


def deck_hard_conditions() -> tuple[ColumnElement[bool], ...]:
    return (
        Movie.media_type == "movie",
        Movie.adult.is_(False),
        Movie.status == "Released",
        Movie.poster_path.is_not(None),
        Movie.poster_path != "",
    )


def deck_eligible_conditions() -> tuple[ColumnElement[bool], ...]:
    return (
        *deck_hard_conditions(),
        Movie.vote_count >= DECK_MIN_VOTE_COUNT,
        Movie.tmdb_score >= DECK_MIN_SCORE,
    )


def embedded_tier_conditions() -> tuple[ColumnElement[bool], ...]:
    group_watchlist = select(GroupMovie.movie_id)
    finished_winners = select(func.jsonb_array_elements_text(Lobby.winner_movie_ids).cast(BigInteger)).where(
        Lobby.status == rules.FINISHED,
    )
    return (
        or_(
            and_(*deck_eligible_conditions()),
            Movie.id.in_(group_watchlist),
            Movie.id.in_(finished_winners),
        ),
    )


def deck_tier_mean_statement() -> Select[tuple[float | None]]:
    return select(func.avg(Movie.tmdb_score)).where(*deck_eligible_conditions())


async def deck_tier_mean_score(db: AsyncSession) -> float:
    mean = await db.scalar(deck_tier_mean_statement())
    return float(mean) if mean is not None else 0.0


def deck_tier_mean_score_sync(session: Session) -> float:
    mean = session.scalar(deck_tier_mean_statement())
    return float(mean) if mean is not None else 0.0


def evergreen_order(
    mean_score: float, external_blend_weight: float = 0.0
) -> tuple[ColumnElement[float], ColumnElement[float], ColumnElement[int]]:
    if not 0.0 <= external_blend_weight <= 1.0:
        raise ValueError(f"external_blend_weight must be within 0..1, got {external_blend_weight}")
    votes = func.coalesce(Movie.vote_count, 0)
    evergreen = (votes * func.coalesce(Movie.tmdb_score, 0.0) + BAYES_PRIOR_STRENGTH * mean_score) / (
        votes + BAYES_PRIOR_STRENGTH
    )
    if external_blend_weight == 0.0:
        primary = evergreen
    else:
        external = func.coalesce(Movie.external_score, evergreen)
        primary = (1.0 - external_blend_weight) * evergreen + external_blend_weight * external
    return (
        primary.desc(),
        func.coalesce(Movie.popularity, 0.0).desc(),
        votes.desc(),
    )


@dataclass(frozen=True)
class PoolSelection:
    movie_ids: list[int]
    strategy: str


@dataclass(frozen=True)
class PoolOptions:
    deck_tier_enabled: bool = False
    external_blend_weight: float = 0.0


DEFAULT_POOL_OPTIONS: Final[PoolOptions] = PoolOptions()
TIER_POOL_OPTIONS: Final[PoolOptions] = PoolOptions(deck_tier_enabled=True)


def pool_options_from_settings(settings: Settings) -> PoolOptions:
    return PoolOptions(
        deck_tier_enabled=settings.deck_tier_enabled,
        external_blend_weight=settings.external_blend_weight,
    )


@dataclass(frozen=True)
class PoolConfig:
    model: str | None = None
    model_digest: str | None = None
    pool_options: PoolOptions = DEFAULT_POOL_OPTIONS

    @classmethod
    def from_settings(cls, settings: Settings) -> PoolConfig:
        return cls(
            model=settings.embedding_model,
            model_digest=settings.embedding_model_digest,
            pool_options=pool_options_from_settings(settings),
        )


def coerce_pool_config(
    pool_config: PoolConfig | None = None,
    *,
    embedding_model: str | None = None,
    embedding_model_digest: str | None = None,
    pool_options: PoolOptions | None = None,
) -> PoolConfig:
    if pool_config is not None:
        return pool_config
    return PoolConfig(
        model=embedding_model,
        model_digest=embedding_model_digest,
        pool_options=pool_options if pool_options is not None else DEFAULT_POOL_OPTIONS,
    )


def sync_pool_config(
    pool_config: PoolConfig | None = None,
    *,
    settings: Settings | Callable[[], Settings],
    embedding_model: str | None = None,
    embedding_model_digest: str | None = None,
    pool_options: PoolOptions | None = None,
) -> PoolConfig:
    if pool_config is not None:
        return pool_config
    if embedding_model is not None or embedding_model_digest is not None:
        return coerce_pool_config(
            embedding_model=embedding_model,
            embedding_model_digest=embedding_model_digest,
            pool_options=pool_options,
        )
    resolved_settings = settings() if callable(settings) else settings
    configured = PoolConfig.from_settings(resolved_settings)
    if pool_options is None:
        return configured
    return PoolConfig(
        model=configured.model,
        model_digest=configured.model_digest,
        pool_options=pool_options,
    )


async def taste_movie_ids(db: AsyncSession, group_id: UUID) -> list[int]:
    active_scores = group_status.active_score_rows(group_id=group_id).subquery()
    scored = (
        select(GroupMovie.movie_id)
        .join(active_scores, active_scores.c.group_movie_id == GroupMovie.id)
        .where(active_scores.c.score >= MIN_TASTE_SCORE)
        .distinct()
    )
    winners = await db.scalars(
        select(Lobby.winner_movie_ids).where(
            Lobby.group_id == group_id,
            Lobby.status == rules.FINISHED,
        )
    )
    movie_ids = set(await db.scalars(scored))
    for winner_ids in winners:
        movie_ids.update(int(movie_id) for movie_id in winner_ids or [])
    return sorted(movie_ids)


async def group_taste_vector(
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


async def personal_taste_vector(
    db: AsyncSession,
    user_id: int,
    *,
    model: str,
    model_digest: str,
) -> list[float] | None:
    return _mean_vectors(
        list(await db.scalars(personal_taste_embeddings_statement(user_id, model=model, model_digest=model_digest)))
    )


def personal_taste_embeddings_statement(
    user_id: int,
    *,
    model: str,
    model_digest: str,
) -> Select[tuple[list[float]]]:
    return (
        select(MovieEmbedding.embedding)
        .join(PersonalEntry, PersonalEntry.movie_id == MovieEmbedding.movie_id)
        .where(
            PersonalEntry.user_id == user_id,
            PersonalEntry.status == "watched",
            PersonalEntry.score.is_not(None),
            PersonalEntry.score >= MIN_TASTE_SCORE,
            *embedding_matches(model, model_digest, EMBED_DIMENSIONS),
        )
    )


def personal_taste_vector_sync(
    session: Session,
    user_id: int,
    *,
    model: str,
    model_digest: str,
) -> list[float] | None:
    return _mean_vectors(
        list(session.scalars(personal_taste_embeddings_statement(user_id, model=model, model_digest=model_digest)))
    )


async def active_group_member_ids(db: AsyncSession, group_id: UUID) -> list[int]:
    user_ids = await db.scalars(
        select(GroupMembership.user_id)
        .join(User, User.id == GroupMembership.user_id)
        .where(GroupMembership.group_id == group_id, User.is_active.is_(True))
        .distinct()
    )
    return sorted(set(user_ids))


def active_user_ids_statement(user_ids: Collection[int]) -> Select[tuple[int]]:
    return select(User.id).where(User.id.in_(sorted(set(user_ids))), User.is_active.is_(True))


async def active_user_ids(db: AsyncSession, user_ids: Collection[int]) -> list[int]:
    unique_ids = sorted(set(user_ids))
    if not unique_ids:
        return []
    active = await db.scalars(active_user_ids_statement(unique_ids))
    return sorted(set(active))


def active_user_ids_sync(session: Session, user_ids: Collection[int]) -> list[int]:
    unique_ids = sorted(set(user_ids))
    if not unique_ids:
        return []
    active = session.scalars(active_user_ids_statement(unique_ids))
    return sorted(set(active))


def open_excluded_movie_ids_statement(member_ids: Sequence[int]) -> Select[tuple[int]]:
    return (
        select(PersonalEntry.movie_id)
        .where(
            PersonalEntry.user_id.in_(member_ids),
            PersonalEntry.status.in_(OPEN_EXCLUDED_STATUSES),
        )
        .distinct()
    )


async def open_excluded_movie_ids(db: AsyncSession, user_ids: Sequence[int]) -> set[int]:
    member_ids = sorted(set(user_ids))
    if not member_ids:
        return set()
    excluded = await db.scalars(open_excluded_movie_ids_statement(member_ids))
    return {int(movie_id) for movie_id in excluded}


def open_excluded_movie_ids_sync(session: Session, user_ids: Sequence[int]) -> set[int]:
    member_ids = sorted(set(user_ids))
    if not member_ids:
        return set()
    excluded = session.scalars(open_excluded_movie_ids_statement(member_ids))
    return {int(movie_id) for movie_id in excluded}


async def member_average_vector(
    db: AsyncSession,
    user_ids: Sequence[int],
    *,
    model: str,
    model_digest: str,
) -> list[float] | None:
    vectors: list[list[float]] = []
    for user_id in sorted(set(user_ids)):
        vector = await personal_taste_vector(db, user_id, model=model, model_digest=model_digest)
        if vector is not None:
            vectors.append(vector)
    return _mean_vectors(vectors)


def member_average_vector_sync(
    session: Session,
    user_ids: Sequence[int],
    *,
    model: str,
    model_digest: str,
) -> list[float] | None:
    vectors: list[list[float]] = []
    for user_id in sorted(set(user_ids)):
        vector = personal_taste_vector_sync(session, user_id, model=model, model_digest=model_digest)
        if vector is not None:
            vectors.append(vector)
    return _mean_vectors(vectors)


def blend_taste_vectors(
    group_vector: Sequence[float] | None,
    member_vector: Sequence[float] | None,
    *,
    use_group_taste: bool,
    use_member_taste: bool,
) -> list[float] | None:
    group = list(group_vector) if use_group_taste and group_vector is not None else None
    member = list(member_vector) if use_member_taste and member_vector is not None else None
    if group is not None and member is not None:
        return [
            GROUP_TASTE_WEIGHT * group_value + (1.0 - GROUP_TASTE_WEIGHT) * member_value
            for group_value, member_value in zip(group, member, strict=True)
        ]
    if group is not None:
        return group
    return member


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
    return _mean_vectors(embeddings)


def _mean_vectors(embeddings: Sequence[Sequence[float]]) -> list[float] | None:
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


async def group_lobby_excluded_movie_ids(db: AsyncSession, group_id: UUID) -> set[int]:
    watched = await watched_movie_ids(db, group_id)
    return watched | await group_status.scored_movie_ids(db, group_id)


def rank_by_centroid_statement(
    centroid: Sequence[float],
    *,
    exclude_movie_ids: Collection[int],
    size: int,
    model: str,
    model_digest: str,
    pool_options: PoolOptions = DEFAULT_POOL_OPTIONS,
) -> Select[tuple[int]]:
    if size < 1:
        raise ValueError(f"Pool size must be at least 1, got {size}")
    distance = MovieEmbedding.embedding.cosine_distance(list(centroid))
    conditions: list[ColumnElement[bool]] = (
        list(deck_eligible_conditions()) if pool_options.deck_tier_enabled else [Movie.adult.is_(False)]
    )
    conditions.extend(embedding_matches(model, model_digest, len(centroid)))
    statement = (
        select(Movie.id)
        .join(MovieEmbedding, MovieEmbedding.movie_id == Movie.id)
        .where(*conditions)
        .order_by(distance, Movie.id)
        .limit(size)
    )
    if exclude_movie_ids:
        statement = statement.where(Movie.id.not_in(exclude_movie_ids))
    return statement


async def rank_by_centroid(
    db: AsyncSession,
    centroid: Sequence[float],
    *,
    exclude_movie_ids: Collection[int],
    size: int,
    model: str,
    model_digest: str,
    pool_options: PoolOptions = DEFAULT_POOL_OPTIONS,
) -> list[int]:
    statement = rank_by_centroid_statement(
        centroid,
        exclude_movie_ids=exclude_movie_ids,
        size=size,
        model=model,
        model_digest=model_digest,
        pool_options=pool_options,
    )
    await configure_hnsw(db, max(size * HNSW_DEPTH_MULTIPLIER, HNSW_MIN_DEPTH))
    return list(await db.scalars(statement))


def rank_by_centroid_sync(
    session: Session,
    centroid: Sequence[float],
    *,
    exclude_movie_ids: Collection[int],
    size: int,
    model: str,
    model_digest: str,
    pool_options: PoolOptions = DEFAULT_POOL_OPTIONS,
) -> list[int]:
    statement = rank_by_centroid_statement(
        centroid,
        exclude_movie_ids=exclude_movie_ids,
        size=size,
        model=model,
        model_digest=model_digest,
        pool_options=pool_options,
    )
    configure_hnsw_sync(session, max(size * HNSW_DEPTH_MULTIPLIER, HNSW_MIN_DEPTH))
    return list(session.scalars(statement))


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
    pool_options: PoolOptions = DEFAULT_POOL_OPTIONS,
) -> list[int]:
    if size < 1:
        raise ValueError(f"Pool size must be at least 1, got {size}")
    if pool_options.deck_tier_enabled:
        return await _tier_diverse_popular_pool(
            db, set(exclude_movie_ids), size, external_blend_weight=pool_options.external_blend_weight
        )
    statement = popular_candidates_statement(exclude_movie_ids, size)
    rows = list(await db.execute(statement))
    return _diverse_by_primary_genre(rows, size)


def diverse_popular_pool_sync(
    session: Session,
    *,
    exclude_movie_ids: Collection[int],
    size: int,
    pool_options: PoolOptions = DEFAULT_POOL_OPTIONS,
) -> list[int]:
    if size < 1:
        raise ValueError(f"Pool size must be at least 1, got {size}")
    if pool_options.deck_tier_enabled:
        return _tier_diverse_popular_pool_sync(
            session, set(exclude_movie_ids), size, external_blend_weight=pool_options.external_blend_weight
        )
    statement = popular_candidates_statement(exclude_movie_ids, size)
    rows = list(session.execute(statement))
    return _diverse_by_primary_genre(rows, size)


def popular_candidates_statement(
    exclude_movie_ids: Collection[int],
    size: int,
) -> Select[tuple[int, list[str] | None]]:
    statement = (
        select(Movie.id, Movie.genres_arr)
        .where(Movie.adult.is_(False))
        .order_by(*_popular_order())
        .limit(max(size * POPULAR_CANDIDATE_MULTIPLIER, size))
    )
    if exclude_movie_ids:
        statement = statement.where(Movie.id.not_in(exclude_movie_ids))
    return statement


async def _tier_diverse_popular_pool(
    db: AsyncSession, excluded: set[int], size: int, *, external_blend_weight: float = 0.0
) -> list[int]:
    mean_score = await deck_tier_mean_score(db)
    rows = list(await db.execute(tier_popular_candidates_statement(mean_score, excluded, size, external_blend_weight)))
    selected = _diverse_by_primary_genre(rows, size)
    if len(selected) >= size:
        return selected
    remaining = size - len(selected)
    top_up_rows = list(await db.execute(tier_popular_top_up_statement(excluded | set(selected), remaining)))
    return selected + _diverse_by_primary_genre(top_up_rows, remaining)


def _tier_diverse_popular_pool_sync(
    session: Session, excluded: set[int], size: int, *, external_blend_weight: float = 0.0
) -> list[int]:
    mean_score = deck_tier_mean_score_sync(session)
    rows = list(session.execute(tier_popular_candidates_statement(mean_score, excluded, size, external_blend_weight)))
    selected = _diverse_by_primary_genre(rows, size)
    if len(selected) >= size:
        return selected
    remaining = size - len(selected)
    top_up_rows = list(session.execute(tier_popular_top_up_statement(excluded | set(selected), remaining)))
    return selected + _diverse_by_primary_genre(top_up_rows, remaining)


def tier_popular_candidates_statement(
    mean_score: float,
    excluded: set[int],
    size: int,
    external_blend_weight: float,
) -> Select[tuple[int, list[str] | None]]:
    statement = (
        select(Movie.id, Movie.genres_arr)
        .where(*deck_eligible_conditions())
        .order_by(*evergreen_order(mean_score, external_blend_weight), Movie.id)
        .limit(size * TIER_POPULAR_CANDIDATE_MULTIPLIER)
    )
    if excluded:
        statement = statement.where(Movie.id.not_in(excluded))
    return statement


def tier_popular_top_up_statement(
    blocked: set[int],
    remaining: int,
) -> Select[tuple[int, list[str] | None]]:
    statement = (
        select(Movie.id, Movie.genres_arr)
        .where(*deck_hard_conditions())
        .order_by(*_popular_order())
        .limit(remaining * TOP_UP_CANDIDATE_MULTIPLIER)
    )
    if blocked:
        statement = statement.where(Movie.id.not_in(blocked))
    return statement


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
