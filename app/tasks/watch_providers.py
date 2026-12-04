import logging
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select

from app.celery_app import celery_app
from app.clients.tmdb import sync_watch_provider_client
from app.core.config import get_settings
from app.domain.lobby import rules
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.user import User
from app.services.watch_providers import (
    RefreshOutcome,
    mark_watch_region_failed_sync,
    refresh_watch_availability_sync,
    stale_watch_movie_ids,
)
from app.workers.runtime import get_worker_runtime

logger = logging.getLogger(__name__)


@celery_app.task(name="watchlog.watch.refresh_movie")
def refresh_movie_watch_providers(movie_id: int, region: str, force: bool = False) -> bool:
    settings = get_settings()
    sessionmaker = get_worker_runtime().sessionmaker
    with sessionmaker() as session:
        movie = session.get(Movie, movie_id)
        if movie is None:
            return False
        attempt_started_at = datetime.now(UTC)
        try:
            with sync_watch_provider_client(settings) as client:
                outcome = refresh_watch_availability_sync(
                    session,
                    movie,
                    region,
                    client,
                    ttl_seconds=settings.watch_provider_ttl_seconds,
                    force=force,
                    now=attempt_started_at,
                )
        except Exception:
            logger.warning("TMDB watch-provider fetch failed for movie %s in %s", movie_id, region)
            session.rollback()
            mark_watch_region_failed_sync(
                session,
                movie_id,
                region,
                attempt_started_at=attempt_started_at,
            )
            outcome = RefreshOutcome.FAILED

        if outcome in {RefreshOutcome.UPDATED, RefreshOutcome.FAILED}:
            session.commit()
        return outcome is RefreshOutcome.UPDATED


@celery_app.task(name="watchlog.watch.refresh_stale")
def refresh_stale_watch_providers() -> int:
    settings = get_settings()
    sessionmaker = get_worker_runtime().sessionmaker
    region = settings.default_region
    with sessionmaker() as session:
        movie_ids = stale_watch_movie_ids(
            session,
            region=region,
            ttl_seconds=settings.watch_provider_ttl_seconds,
            limit=settings.provider_refresh_limit,
        )
    for movie_id in movie_ids:
        refresh_movie_watch_providers.delay(movie_id, region)
    return len(movie_ids)


@celery_app.task(name="watchlog.watch.prefetch_finalists")
def prefetch_finalist_watch_providers(lobby_id: str, force: bool = False) -> int:
    settings = get_settings()
    sessionmaker = get_worker_runtime().sessionmaker
    with sessionmaker() as session:
        lobby = session.get(Lobby, UUID(lobby_id))
        if lobby is None:
            return 0
        movie_ids = {int(movie_id) for movie_id in (lobby.finalists or [])}
        if lobby.winner_movie_id is not None:
            movie_ids.add(lobby.winner_movie_id)
        user_ids = {
            int(participant.user_id)
            for participant in session.scalars(
                select(LobbyParticipant).where(
                    LobbyParticipant.lobby_id == lobby.id,
                    LobbyParticipant.user_id.is_not(None),
                )
            )
            if participant.user_id is not None
        }
        regions = {settings.default_region}
        if user_ids:
            regions.update(session.scalars(select(User.region).where(User.id.in_(user_ids))))
    queued = 0
    for region in sorted(regions):
        for movie_id in movie_ids:
            refresh_movie_watch_providers.delay(movie_id, region, force)
            queued += 1
    return queued


@celery_app.task(name="watchlog.watch.prefetch_active_finalists")
def prefetch_active_finalists() -> int:
    sessionmaker = get_worker_runtime().sessionmaker
    with sessionmaker() as session:
        lobby_ids = list(session.scalars(select(Lobby.id).where(Lobby.status == rules.FINAL_ROUND)))
    for lobby_id in lobby_ids:
        prefetch_finalist_watch_providers.delay(str(lobby_id))
    return len(lobby_ids)
