import logging
from collections.abc import Callable
from uuid import UUID

from app.core.config import Settings

logger = logging.getLogger(__name__)


def _noop(_lobby_id: UUID) -> None:
    return None


def _enqueue(lobby_id: UUID) -> None:
    from app.tasks.watch_providers import prefetch_finalist_watch_providers

    try:
        prefetch_finalist_watch_providers.delay(str(lobby_id))
    except Exception:
        logger.exception("Failed to enqueue finalist watch-provider prefetch")


def prefetch_finalists_for(settings: Settings) -> Callable[[UUID], None]:
    if settings.env == "test":
        return _noop
    return _enqueue
