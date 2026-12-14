import logging
from datetime import UTC, datetime, timedelta

from app.celery_app import celery_app
from app.clients.tmdb import sync_tmdb_client
from app.core.config import get_settings
from app.core.logging import run_logging
from app.services.catalog import CatalogSync, MediaType, SyncConfig
from app.workers.runtime import get_worker_runtime

logger = logging.getLogger(__name__)


def _sync_recent(media_type: MediaType) -> dict[str, int]:
    settings = get_settings()
    sessionmaker = get_worker_runtime().sessionmaker
    today = datetime.now(UTC).date()
    start = today - timedelta(days=settings.tmdb_sync_lookback_days)
    config = SyncConfig(
        max_pages=settings.tmdb_sync_max_pages,
        refresh_existing=True,
        min_votes=settings.tmdb_sync_min_vote_count,
    )
    with (
        run_logging(
            logger,
            "TMDB catalogue sync",
            warn_when_failed=True,
            media_type=media_type,
            window_start=start.isoformat(),
            window_end=today.isoformat(),
        ) as counters,
        sync_tmdb_client(settings) as client,
        sessionmaker() as session,
    ):
        stats = CatalogSync(client, config).run(session, media_type, start, today)
        counters.update(stats.to_dict())
        return stats.to_dict()


@celery_app.task(name="watchlog.catalog.sync_recent_movies")
def sync_recent_movies() -> dict[str, int]:
    return _sync_recent("movie")


@celery_app.task(name="watchlog.catalog.sync_recent_series")
def sync_recent_series() -> dict[str, int]:
    return _sync_recent("series")
