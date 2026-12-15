import logging

import httpx

from app.celery_app import celery_app
from app.core.config import get_settings
from app.core.logging import run_logging
from app.services.embeddings import backfill_embeddings
from app.workers.runtime import get_worker_runtime

logger = logging.getLogger(__name__)

EMPTY_EMBEDDING_STATS = {"scanned": 0, "stale": 0, "embedded": 0, "unchanged": 0, "failed": 0}


def _embed(movie_ids: list[int] | None, limit: int | None) -> dict[str, int]:
    settings = get_settings()
    with (
        run_logging(
            logger,
            "embedding refresh",
            warn_when_failed=True,
            movie_ids=movie_ids,
            limit=limit,
            model=settings.embedding_model,
        ) as counters,
        get_worker_runtime().sessionmaker() as session,
        httpx.Client() as client,
    ):
        stats = backfill_embeddings(
            session,
            client,
            model=settings.embedding_model,
            model_digest=settings.embedding_model_digest,
            dimensions=settings.embedding_dimensions,
            movie_ids=movie_ids,
            batch_size=settings.embedding_batch_size,
            limit=limit,
            ollama_url=settings.ollama_url,
            timeout=settings.embedding_timeout_seconds,
            tier_enabled=settings.embedding_tier_enabled,
        )
        counters.update(stats)
        return stats


@celery_app.task(name="watchlog.embeddings.refresh_movie")
def refresh_movie_embedding(movie_id: int) -> dict[str, int]:
    settings = get_settings()
    if not settings.embedding_refresh_enabled:
        return dict(EMPTY_EMBEDDING_STATS)
    return _embed([movie_id], 1)


@celery_app.task(name="watchlog.embeddings.sweep")
def sweep_movie_embeddings() -> dict[str, int]:
    settings = get_settings()
    if not settings.embedding_refresh_enabled:
        return dict(EMPTY_EMBEDDING_STATS)
    return _embed(None, settings.embedding_sweep_limit)
