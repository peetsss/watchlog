import logging
from datetime import UTC, datetime, timedelta

from app.celery_app import celery_app
from app.clients.tmdb import sync_tmdb_client
from app.clients.tmdb_exports import tmdb_daily_export_client
from app.core.config import get_settings
from app.core.logging import run_logging
from app.services.catalog import (
    CatalogSync,
    MediaType,
    PopularityRefreshStats,
    PromotionStats,
    SyncConfig,
    open_daily_popularity,
    promote_catalogue,
    refresh_popularity_from_rows,
)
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


def _refresh_daily_popularity() -> dict[str, int]:
    settings = get_settings()
    sessionmaker = get_worker_runtime().sessionmaker
    today = datetime.now(UTC).date()
    with (
        run_logging(
            logger,
            "TMDB daily popularity refresh",
            warn_when_failed=True,
            requested_date=today.isoformat(),
        ) as counters,
        tmdb_daily_export_client() as source,
        sessionmaker() as session,
    ):
        opened = open_daily_popularity(source, today, fallback_days=settings.signal_export_fallback_days)
        if opened is None:
            stats = PopularityRefreshStats(failed=1)
        else:
            export_day, stream = opened
            counters["export_date"] = export_day.isoformat()
            with stream as rows:
                stats = refresh_popularity_from_rows(
                    session,
                    rows,
                    min_votes=settings.signal_popularity_min_votes,
                    refreshed_at=datetime.now(UTC),
                )
        counters.update(stats.to_dict())
        return stats.to_dict()


def _promote_catalogue() -> dict[str, int]:
    settings = get_settings()
    sessionmaker = get_worker_runtime().sessionmaker
    with (
        run_logging(
            logger,
            "TMDB catalogue promotion",
            warn_when_failed=True,
            min_votes=settings.signal_promotion_min_votes,
        ) as counters,
        sync_tmdb_client(settings) as client,
        sessionmaker() as session,
    ):
        stats = promote_catalogue(session, client, min_votes=settings.signal_promotion_min_votes)
        counters.update(stats.to_dict())
        return stats.to_dict()


@celery_app.task(name="watchlog.catalog.sync_recent_movies")
def sync_recent_movies() -> dict[str, int]:
    return _sync_recent("movie")


@celery_app.task(name="watchlog.catalog.sync_recent_series")
def sync_recent_series() -> dict[str, int]:
    return _sync_recent("series")


@celery_app.task(name="watchlog.catalog.refresh_daily_popularity")
def refresh_daily_popularity() -> dict[str, int]:
    if not get_settings().signal_daily_popularity_enabled:
        return PopularityRefreshStats().to_dict()
    return _refresh_daily_popularity()


@celery_app.task(name="watchlog.catalog.promote_catalogue")
def promote_catalogue_task() -> dict[str, int]:
    if not get_settings().signal_promotion_enabled:
        return PromotionStats().to_dict()
    return _promote_catalogue()
