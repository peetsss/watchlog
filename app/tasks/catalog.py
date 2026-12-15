import logging
from datetime import UTC, datetime, timedelta

from app.celery_app import celery_app
from app.clients.mdblist import mdblist_client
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
)
from app.services.catalog import (
    promote_catalogue as promote_catalogue_pass,
)
from app.services.catalog import (
    refresh_daily_popularity as refresh_daily_popularity_pass,
)
from app.services.mdblist import ExternalFillStats, fill_external_scores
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
        enqueue_embeddings=not settings.embedding_tier_enabled,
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
        stats, export_day = refresh_daily_popularity_pass(
            session,
            source,
            today,
            fallback_days=settings.signal_export_fallback_days,
            min_votes=settings.signal_popularity_min_votes,
            refreshed_at=datetime.now(UTC),
        )
        if export_day is not None:
            counters["export_date"] = export_day.isoformat()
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
        stats = promote_catalogue_pass(
            session,
            client,
            min_votes=settings.signal_promotion_min_votes,
            enqueue_embeddings=not settings.embedding_tier_enabled,
        )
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


def _fill_external_scores() -> dict[str, int]:
    settings = get_settings()
    sessionmaker = get_worker_runtime().sessionmaker
    with (
        run_logging(
            logger,
            "MDBList external score fill",
            warn_when_failed=True,
            max_batches=settings.mdblist_max_batches_per_run,
        ) as counters,
        mdblist_client(settings) as client,
        sessionmaker() as session,
    ):
        stats = fill_external_scores(session, client, max_batches=settings.mdblist_max_batches_per_run)
        counters.update(stats.to_dict())
        counters["failed"] = stats.failed_batches
        return stats.to_dict()


@celery_app.task(name="watchlog.catalog.fill_external_scores")
def fill_external_scores_task() -> dict[str, int]:
    if not get_settings().mdblist_fill_enabled:
        return ExternalFillStats().to_dict()
    return _fill_external_scores()
