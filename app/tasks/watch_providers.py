import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, or_, select

from app.celery_app import celery_app
from app.clients.tmdb import sync_watch_provider_client
from app.core.config import get_settings
from app.models.group import GroupMovie
from app.models.lobby import Lobby
from app.models.movie import Movie
from app.models.watch import MovieWatchRegion
from app.services.watch_providers import (
    WATCH_FAILURE_BACKOFF_SECONDS,
    failure_backoff_active,
    is_fresh,
    mark_watch_region_failed_sync,
    parse_watch_providers,
    upsert_watch_region_sync,
)
from app.workers.runtime import get_worker_runtime

logger = logging.getLogger(__name__)


@celery_app.task(name="watchlog.watch.refresh_movie")
def refresh_movie_watch_providers(movie_id: int, region: str, force: bool = False) -> bool:
    settings = get_settings()
    sessionmaker = get_worker_runtime().sessionmaker
    with sessionmaker() as session:
        movie = session.get(Movie, movie_id)
        if movie is None or movie.tmdb_id is None:
            return False
        row = session.get(MovieWatchRegion, (movie_id, region))
        if not force and row is not None:
            if failure_backoff_active(row):
                return False
            if is_fresh(row.fetched_at, settings.watch_provider_ttl_seconds):
                return False

        attempt_started_at = datetime.now(UTC)
        try:
            with sync_watch_provider_client(settings) as client:
                payload = client.get_watch_providers(movie.tmdb_id, movie.media_type)
        except Exception:
            logger.warning("TMDB watch-provider fetch failed for movie %s in %s", movie_id, region)
            payload = None

        parsed = parse_watch_providers(payload, region) if payload is not None else None
        if parsed is None:
            mark_watch_region_failed_sync(
                session,
                movie_id,
                region,
                attempt_started_at=attempt_started_at,
            )
            session.commit()
            return False

        upsert_watch_region_sync(session, movie_id, region, parsed)
        session.commit()
        return True


@celery_app.task(name="watchlog.watch.refresh_stale")
def refresh_stale_watch_providers() -> int:
    settings = get_settings()
    sessionmaker = get_worker_runtime().sessionmaker
    region = settings.default_region
    now = datetime.now(UTC)
    stale_before = now - timedelta(seconds=settings.watch_provider_ttl_seconds)
    backoff_before = now - timedelta(seconds=WATCH_FAILURE_BACKOFF_SECONDS)
    with sessionmaker() as session:
        movie_ids = list(
            session.scalars(
                select(GroupMovie.movie_id)
                .join(Movie, Movie.id == GroupMovie.movie_id)
                .outerjoin(
                    MovieWatchRegion,
                    and_(
                        MovieWatchRegion.movie_id == GroupMovie.movie_id,
                        MovieWatchRegion.region == region,
                    ),
                )
                .where(
                    Movie.tmdb_id.is_not(None),
                    or_(
                        MovieWatchRegion.fetched_at.is_(None),
                        MovieWatchRegion.fetched_at < stale_before,
                    ),
                    or_(
                        MovieWatchRegion.last_error.is_(None),
                        MovieWatchRegion.last_attempt_at.is_(None),
                        MovieWatchRegion.last_attempt_at < backoff_before,
                    ),
                )
                .distinct()
                .order_by(GroupMovie.movie_id)
                .limit(settings.provider_refresh_limit)
            )
        )
    queued = 0
    for movie_id in movie_ids:
        refresh_movie_watch_providers.delay(movie_id, region)
        queued += 1
    return queued


@celery_app.task(name="watchlog.watch.prefetch_finalists")
def prefetch_finalist_watch_providers(lobby_id: str, force: bool = False) -> int:
    settings = get_settings()
    sessionmaker = get_worker_runtime().sessionmaker
    queued = 0
    with sessionmaker() as session:
        lobby = session.get(Lobby, UUID(lobby_id))
        if lobby is None:
            return 0
        movie_ids = {int(movie_id) for movie_id in (lobby.finalists or [])}
        if lobby.winner_movie_id is not None:
            movie_ids.add(lobby.winner_movie_id)
    for movie_id in movie_ids:
        refresh_movie_watch_providers.delay(movie_id, settings.default_region, force)
        queued += 1
    return queued


@celery_app.task(name="watchlog.watch.prefetch_active_finalists")
def prefetch_active_finalists() -> int:
    sessionmaker = get_worker_runtime().sessionmaker
    with sessionmaker() as session:
        lobby_ids = list(session.scalars(select(Lobby.id).where(Lobby.status == "final_round")))
    for lobby_id in lobby_ids:
        prefetch_finalist_watch_providers.delay(str(lobby_id))
    return len(lobby_ids)
