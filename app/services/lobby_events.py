import logging
from enum import Enum

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.events import PENDING_LOBBY_EVENTS_KEY
from app.realtime.events import LobbyChanged, LobbyRestarted

logger = logging.getLogger(__name__)

PENDING_EVENTS_KEY = PENDING_LOBBY_EVENTS_KEY
PUBLISHER_KEY = "lobby_publisher"
ROLLBACK_LISTENER_KEY = "lobby_event_rollback_listener"

LobbyEvent = LobbyChanged | LobbyRestarted


class LobbyEventPolicy(Enum):
    PUBLISH = "publish"
    QUEUE = "queue"
    NONE = "none"


def has_publisher(db: AsyncSession) -> bool:
    return db.info.get(PUBLISHER_KEY) is not None


def queue_event(db: AsyncSession, event: LobbyEvent) -> None:
    _install_rollback_listener(db)
    db.info.setdefault(PENDING_EVENTS_KEY, []).append(event)


def discard_pending_events(db: AsyncSession, keep: int = 0) -> None:
    if keep > 0:
        db.info[PENDING_EVENTS_KEY] = db.info.get(PENDING_EVENTS_KEY, [])[:keep]
    else:
        db.info.pop(PENDING_EVENTS_KEY, None)


async def flush_pending_events(db: AsyncSession) -> None:
    events = db.info.pop(PENDING_EVENTS_KEY, [])
    for lobby_event in events:
        await publish(db, lobby_event)


async def publish(db: AsyncSession, lobby_event: LobbyEvent) -> None:
    publisher = db.info.get(PUBLISHER_KEY)
    if publisher is None:
        raise RuntimeError("No lobby publisher is bound to this session")
    try:
        await publisher(lobby_event)
    except Exception:
        logger.exception("Failed to publish a lobby event")


def _install_rollback_listener(db: AsyncSession) -> None:
    session = db.sync_session
    if session.info.get(ROLLBACK_LISTENER_KEY):
        return

    def clear_pending(rolled_back: Session) -> None:
        rolled_back.info.pop(PENDING_EVENTS_KEY, None)

    event.listen(session, "after_rollback", clear_pending)
    session.info[ROLLBACK_LISTENER_KEY] = True
