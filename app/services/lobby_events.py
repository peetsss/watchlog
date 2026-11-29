import logging
from collections.abc import Awaitable, Callable
from enum import Enum

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session, SessionTransaction

from app.core.events import PENDING_LOBBY_EVENTS_KEY
from app.realtime.events import LobbyEvent

logger = logging.getLogger(__name__)

PENDING_EVENTS_KEY = PENDING_LOBBY_EVENTS_KEY
PUBLISHER_KEY = "lobby_publisher"
LISTENER_KEY = "lobby_event_listener"
DEFER_COMMIT_KEY = "lobby_defer_commit"

Publisher = Callable[[LobbyEvent], Awaitable[None]]


class LobbyEventPolicy(Enum):
    PUBLISH = "publish"
    QUEUE = "queue"
    NONE = "none"


def bind_publisher(db: AsyncSession, publisher: Publisher) -> None:
    db.info[PUBLISHER_KEY] = publisher


def has_publisher(db: AsyncSession) -> bool:
    return db.info.get(PUBLISHER_KEY) is not None


def defer_commits(db: AsyncSession) -> None:
    db.info[DEFER_COMMIT_KEY] = True


def commits_deferred(db: AsyncSession) -> bool:
    return bool(db.info.get(DEFER_COMMIT_KEY))


def effective_policy(db: AsyncSession, policy: LobbyEventPolicy) -> LobbyEventPolicy:
    if policy is LobbyEventPolicy.PUBLISH and commits_deferred(db):
        return LobbyEventPolicy.QUEUE
    return policy


def queue_event(db: AsyncSession, lobby_event: LobbyEvent) -> None:
    _install_listener(db)
    db.info.setdefault(PENDING_EVENTS_KEY, []).append(lobby_event)


def discard_pending_events(db: AsyncSession, keep: int = 0) -> None:
    if keep > 0:
        db.info[PENDING_EVENTS_KEY] = db.info.get(PENDING_EVENTS_KEY, [])[:keep]
    else:
        db.info.pop(PENDING_EVENTS_KEY, None)


async def flush_pending_events(db: AsyncSession) -> None:
    events = list(db.info.get(PENDING_EVENTS_KEY, []))
    for lobby_event in events:
        await publish(db, lobby_event)
    db.info.pop(PENDING_EVENTS_KEY, None)


async def publish(db: AsyncSession, lobby_event: LobbyEvent) -> None:
    publisher = db.info.get(PUBLISHER_KEY)
    if publisher is None:
        raise RuntimeError("No lobby publisher is bound to this session")
    try:
        await publisher(lobby_event)
    except Exception:
        logger.exception("Failed to publish a lobby event")


def _install_listener(db: AsyncSession) -> None:
    session = db.sync_session
    if session.info.get(LISTENER_KEY):
        return

    def clear_after_rollback(sync_session: Session, previous: SessionTransaction) -> None:
        if previous.nested:
            return
        if not sync_session.in_transaction():
            sync_session.info.pop(PENDING_EVENTS_KEY, None)

    event.listen(session, "after_soft_rollback", clear_after_rollback)
    session.info[LISTENER_KEY] = True


def _truncate(session: Session, count: int) -> None:
    events = session.info.get(PENDING_EVENTS_KEY, [])
    if count > 0:
        session.info[PENDING_EVENTS_KEY] = events[:count]
    else:
        session.info.pop(PENDING_EVENTS_KEY, None)
