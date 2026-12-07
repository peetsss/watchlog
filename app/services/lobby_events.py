import logging
from collections.abc import Awaitable, Callable

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session, SessionTransaction

from app.core.events import PENDING_LOBBY_EVENTS_KEY
from app.realtime.events import LobbyEvent
from app.services.lobby_finished import LobbyFinished, record_group_winner, record_group_winner_sync

logger = logging.getLogger(__name__)

PENDING_EVENTS_KEY = PENDING_LOBBY_EVENTS_KEY
PENDING_FINISHED_KEY = "lobby_pending_finished"
PUBLISHER_KEY = "lobby_publisher"
LISTENER_KEY = "lobby_event_listener"
SAVE_CHANGED_KEY = "lobby_save_changed"

Publisher = Callable[[LobbyEvent], Awaitable[None]]


def bind_publisher(db: AsyncSession, publisher: Publisher) -> None:
    db.info[PUBLISHER_KEY] = publisher
    _install_listener(db)


def bound_publisher(db: AsyncSession) -> Publisher | None:
    return db.info.get(PUBLISHER_KEY)


def queue_event(db: AsyncSession, lobby_event: LobbyEvent) -> None:
    _install_listener(db)
    db.info.setdefault(PENDING_EVENTS_KEY, []).append(lobby_event)


def queue_finished(db: AsyncSession, event: LobbyFinished) -> None:
    _install_listener(db)
    db.info.setdefault(PENDING_FINISHED_KEY, []).append(event)


def queue_finished_sync(session: Session, event: LobbyFinished) -> None:
    session.info.setdefault(PENDING_FINISHED_KEY, []).append(event)


async def flush_finished(db: AsyncSession) -> None:
    events = list(db.info.get(PENDING_FINISHED_KEY, []))
    for finished in events:
        await record_group_winner(db, finished)
    db.info.pop(PENDING_FINISHED_KEY, None)


def flush_finished_sync(session: Session) -> None:
    events = list(session.info.get(PENDING_FINISHED_KEY, []))
    for finished in events:
        record_group_winner_sync(session, finished)
    session.info.pop(PENDING_FINISHED_KEY, None)


def discard_pending_events(db: AsyncSession) -> None:
    db.info.pop(PENDING_EVENTS_KEY, None)
    db.info.pop(PENDING_FINISHED_KEY, None)
    db.info.pop(SAVE_CHANGED_KEY, None)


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

    def clear_after_rollback(sync_session: Session, _previous: SessionTransaction) -> None:
        if not sync_session.in_transaction():
            sync_session.info.pop(PENDING_EVENTS_KEY, None)
            sync_session.info.pop(PENDING_FINISHED_KEY, None)

    event.listen(session, "after_soft_rollback", clear_after_rollback)
    session.info[LISTENER_KEY] = True
