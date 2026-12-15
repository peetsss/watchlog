import logging
import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

from sqlalchemy import delete, func, or_, select
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from app.clients.mdblist import MAX_BATCH_IDS, ExternalRating, ExternalRatingsClient
from app.domain.external_ratings import EXTERNAL_RATING_SOURCES, MAX_EXTERNAL_SCORE, MAX_RATING_VOTES
from app.models.movie import Movie
from app.models.movie_external_rating import MovieExternalRating
from app.services.recommendations import deck_eligible_conditions, deck_tier_mean_statement, evergreen_order

logger = logging.getLogger(__name__)

EXTERNAL_STALE_AFTER: Final[timedelta] = timedelta(days=7)
DEFAULT_MAX_BATCHES: Final[int] = 10
FILL_LOCK_KEY: Final[int] = 0x6D64626C


@dataclass(frozen=True)
class ExternalFillStats:
    batches: int = 0
    titles: int = 0
    ratings_stored: int = 0
    blended: int = 0
    missing: int = 0
    failed_batches: int = 0
    quota_stopped: int = 0
    already_running: int = 0

    def __add__(self, other: ExternalFillStats) -> ExternalFillStats:
        return ExternalFillStats(
            batches=self.batches + other.batches,
            titles=self.titles + other.titles,
            ratings_stored=self.ratings_stored + other.ratings_stored,
            blended=self.blended + other.blended,
            missing=self.missing + other.missing,
            failed_batches=self.failed_batches + other.failed_batches,
            quota_stopped=self.quota_stopped + other.quota_stopped,
            already_running=self.already_running + other.already_running,
        )

    def to_dict(self) -> dict[str, int]:
        return {
            "batches": self.batches,
            "titles": self.titles,
            "ratings_stored": self.ratings_stored,
            "blended": self.blended,
            "missing": self.missing,
            "failed_batches": self.failed_batches,
            "quota_stopped": self.quota_stopped,
            "already_running": self.already_running,
        }


def compute_external_blend(ratings: Iterable[ExternalRating]) -> float | None:
    weighted = 0.0
    total_weight = 0.0
    for rating in ratings:
        if rating.source not in EXTERNAL_RATING_SOURCES:
            continue
        if not math.isfinite(rating.score) or not 0.0 <= rating.score <= MAX_EXTERNAL_SCORE:
            continue
        if rating.votes is None or rating.votes <= 1 or rating.votes > MAX_RATING_VOTES:
            continue
        weight = math.log(rating.votes)
        weighted += weight * (rating.score / 10.0)
        total_weight += weight
    if total_weight <= 0:
        return None
    return weighted / total_weight


def _deck_tier_mean(session: Session) -> float:
    mean = session.scalar(deck_tier_mean_statement())
    return float(mean) if mean is not None else 0.0


def _stale_candidates(session: Session, *, batch_size: int, now: datetime) -> list[Movie]:
    mean_score = _deck_tier_mean(session)
    cutoff = now - EXTERNAL_STALE_AFTER
    rows = session.scalars(
        select(Movie)
        .where(
            *deck_eligible_conditions(),
            Movie.tmdb_id.is_not(None),
            or_(Movie.external_synced_at.is_(None), Movie.external_synced_at < cutoff),
        )
        .order_by(*evergreen_order(mean_score), Movie.id)
        .limit(batch_size)
    )
    return list(rows)


def _lock_engine(session: Session) -> Engine:
    bind = session.get_bind()
    if isinstance(bind, Connection):
        return bind.engine
    return bind


def _acquire_fill_lock(connection: Connection) -> bool:
    return bool(connection.scalar(select(func.pg_try_advisory_lock(FILL_LOCK_KEY))))


def _release_fill_lock(connection: Connection) -> None:
    connection.execute(select(func.pg_advisory_unlock(FILL_LOCK_KEY)))
    connection.commit()


def _fill_batches(
    session: Session,
    client: ExternalRatingsClient,
    *,
    batch_size: int,
    max_batches: int,
    stamp: datetime,
) -> ExternalFillStats:
    stats = ExternalFillStats()
    for _ in range(max_batches):
        candidates = _stale_candidates(session, batch_size=batch_size, now=stamp)
        if not candidates:
            break
        tmdb_ids = [int(movie.tmdb_id) for movie in candidates if movie.tmdb_id is not None]
        result = client.fetch_movie_ratings(tmdb_ids)
        if result is None:
            logger.error(
                "MDBList fill batch failed for %s titles; stopping the run",
                len(tmdb_ids),
                extra={"batch_titles": len(tmdb_ids)},
            )
            return stats + ExternalFillStats(batches=1, failed_batches=1)
        if result.quota_exhausted:
            logger.warning(
                "MDBList quota exhausted during fill; committed batches stand, rerun tomorrow",
                extra={"remaining": result.remaining},
            )
            return stats + ExternalFillStats(batches=1, quota_stopped=1)
        by_tmdb_id = {title.tmdb_id: title for title in result.titles}
        batch_stats = ExternalFillStats(batches=1, titles=len(candidates))
        session.execute(
            delete(MovieExternalRating).where(MovieExternalRating.movie_id.in_([movie.id for movie in candidates]))
        )
        for movie in candidates:
            assert movie.tmdb_id is not None
            title = by_tmdb_id.get(int(movie.tmdb_id))
            movie.external_synced_at = stamp
            if title is None:
                movie.external_score = None
                movie.mdblist_score = None
                batch_stats += ExternalFillStats(missing=1)
                continue
            for rating in title.ratings:
                session.add(
                    MovieExternalRating(
                        movie_id=movie.id,
                        source=rating.source,
                        score=rating.score,
                        votes=rating.votes,
                        fetched_at=stamp,
                    )
                )
                batch_stats += ExternalFillStats(ratings_stored=1)
            blend = compute_external_blend(title.ratings)
            movie.external_score = blend
            movie.mdblist_score = title.aggregate_score
            if blend is not None:
                batch_stats += ExternalFillStats(blended=1)
        session.commit()
        stats += batch_stats
        logger.info(
            "MDBList fill batch finished: titles=%s ratings=%s blended=%s missing=%s remaining=%s",
            batch_stats.titles,
            batch_stats.ratings_stored,
            batch_stats.blended,
            batch_stats.missing,
            result.remaining,
            extra={**batch_stats.to_dict(), "remaining": result.remaining},
        )
        if result.remaining is not None and result.remaining <= 0:
            logger.warning(
                "MDBList quota exhausted after fill batch; rerun tomorrow",
                extra={"remaining": result.remaining},
            )
            return stats + ExternalFillStats(quota_stopped=1)
    return stats


def fill_external_scores(
    session: Session,
    client: ExternalRatingsClient,
    *,
    batch_size: int = MAX_BATCH_IDS,
    max_batches: int = DEFAULT_MAX_BATCHES,
    now: datetime | None = None,
) -> ExternalFillStats:
    if batch_size < 1 or batch_size > MAX_BATCH_IDS:
        raise ValueError(f"batch_size must be within 1..{MAX_BATCH_IDS}, got {batch_size}")
    stamp = now if now is not None else datetime.now(UTC)
    with _lock_engine(session).connect() as lock_connection:
        if not _acquire_fill_lock(lock_connection):
            lock_connection.rollback()
            logger.warning(
                "MDBList external score fill is already running; skipping this run",
                extra={"already_running": 1},
            )
            return ExternalFillStats(already_running=1)
        lock_connection.commit()
        try:
            return _fill_batches(
                session,
                client,
                batch_size=batch_size,
                max_batches=max_batches,
                stamp=stamp,
            )
        finally:
            _release_fill_lock(lock_connection)
