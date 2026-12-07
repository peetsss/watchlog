import logging
from collections.abc import Callable
from uuid import UUID

logger = logging.getLogger(__name__)


def _enqueue(lobby_id: UUID) -> None:
    from app.tasks.watch_providers import prefetch_finalist_watch_providers

    try:
        prefetch_finalist_watch_providers.delay(str(lobby_id))
    except Exception:
        logger.exception("Failed to enqueue finalist watch-provider prefetch")


def prefetch_finalists() -> Callable[[UUID], None]:
    return _enqueue
