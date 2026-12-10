import logging

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def enqueue_movie_embedding(movie_id: int) -> None:
    if not get_settings().embedding_refresh_enabled:
        return
    from app.tasks.embeddings import refresh_movie_embedding

    try:
        refresh_movie_embedding.delay(movie_id)
    except Exception:
        logger.exception("Failed to enqueue movie embedding refresh for movie %s", movie_id)
