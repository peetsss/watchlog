import logging
from collections.abc import Awaitable, Callable

from sqlalchemy.orm import Session

from app.realtime.events import LobbyEvent
from app.services.lobby_finished import LobbyFinished, record_group_winner_sync

logger = logging.getLogger(__name__)

FINISHED_BUFFER_KEY = "lobby_finished_buffer"

Publisher = Callable[[LobbyEvent], Awaitable[None]]


def _finished_buffer(session: Session) -> list[LobbyFinished]:
    buffer = session.info.get(FINISHED_BUFFER_KEY)
    if not isinstance(buffer, list):
        buffer = []
        session.info[FINISHED_BUFFER_KEY] = buffer
    return buffer


def queue_finished_sync(session: Session, finished_event: LobbyFinished) -> None:
    _finished_buffer(session).append(finished_event)


def flush_finished_sync(session: Session) -> None:
    buffer = _finished_buffer(session)
    finished = list(buffer)
    buffer.clear()
    session.info.pop(FINISHED_BUFFER_KEY, None)
    for finished_event in finished:
        record_group_winner_sync(session, finished_event)


async def publish(lobby_event: LobbyEvent, publisher: Publisher) -> None:
    try:
        await publisher(lobby_event)
    except Exception:
        logger.exception("Failed to publish a lobby event")
