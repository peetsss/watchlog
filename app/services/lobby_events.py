import logging
from collections.abc import Awaitable, Callable

from app.realtime.events import LobbyEvent

logger = logging.getLogger(__name__)

Publisher = Callable[[LobbyEvent], Awaitable[None]]


async def publish(lobby_event: LobbyEvent, publisher: Publisher) -> None:
    try:
        await publisher(lobby_event)
    except Exception:
        logger.exception("Failed to publish a lobby event")
