import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session, SessionTransaction

from app.realtime.events import LobbyEvent
from app.services.lobby_finished import LobbyFinished, record_group_winner, record_group_winner_sync

logger = logging.getLogger(__name__)

BUFFER_KEY = "lobby_event_buffer"
PUBLISHER_KEY = "lobby_publisher"
LISTENER_KEY = "lobby_event_listener"

Publisher = Callable[[LobbyEvent], Awaitable[None]]


@dataclass
class LobbyEventBuffer:
    events: list[LobbyEvent] = field(default_factory=list)
    finished: list[LobbyFinished] = field(default_factory=list)
    changed: bool = False


def event_buffer(db: AsyncSession) -> LobbyEventBuffer:
    buffer = db.info.get(BUFFER_KEY)
    if not isinstance(buffer, LobbyEventBuffer):
        buffer = LobbyEventBuffer()
        db.info[BUFFER_KEY] = buffer
    return buffer


def event_buffer_sync(session: Session) -> LobbyEventBuffer:
    buffer = session.info.get(BUFFER_KEY)
    if not isinstance(buffer, LobbyEventBuffer):
        buffer = LobbyEventBuffer()
        session.info[BUFFER_KEY] = buffer
    return buffer


def has_pending_effects(db: AsyncSession) -> bool:
    buffer = db.info.get(BUFFER_KEY)
    return isinstance(buffer, LobbyEventBuffer) and bool(buffer.events or buffer.finished or buffer.changed)


def bind_publisher(db: AsyncSession, publisher: Publisher) -> None:
    db.info[PUBLISHER_KEY] = publisher
    _install_listener(db)


def bound_publisher(db: AsyncSession) -> Publisher | None:
    return db.info.get(PUBLISHER_KEY)


def queue_event(db: AsyncSession, lobby_event: LobbyEvent) -> None:
    _install_listener(db)
    event_buffer(db).events.append(lobby_event)


def queue_finished(db: AsyncSession, finished_event: LobbyFinished) -> None:
    _install_listener(db)
    event_buffer(db).finished.append(finished_event)


def queue_finished_sync(session: Session, finished_event: LobbyFinished) -> None:
    event_buffer_sync(session).finished.append(finished_event)


def _maybe_drop(db: AsyncSession, buffer: LobbyEventBuffer) -> None:
    if not buffer.events and not buffer.finished and not buffer.changed:
        db.info.pop(BUFFER_KEY, None)


def take_save_changed(db: AsyncSession) -> bool:
    buffer = db.info.get(BUFFER_KEY)
    if not isinstance(buffer, LobbyEventBuffer):
        return False
    changed = buffer.changed
    buffer.changed = False
    _maybe_drop(db, buffer)
    return changed


def clear_save_changed(db: AsyncSession) -> None:
    buffer = event_buffer(db)
    buffer.changed = False
    _maybe_drop(db, buffer)


async def flush_finished(db: AsyncSession) -> None:
    buffer = event_buffer(db)
    finished = list(buffer.finished)
    for finished_event in finished:
        await record_group_winner(db, finished_event)
    buffer.finished.clear()
    _maybe_drop(db, buffer)


def flush_finished_sync(session: Session) -> None:
    buffer = event_buffer_sync(session)
    finished = list(buffer.finished)
    buffer.finished.clear()
    for finished_event in finished:
        record_group_winner_sync(session, finished_event)


def discard_pending_events(db: AsyncSession) -> None:
    db.info.pop(BUFFER_KEY, None)


async def flush_pending_events(db: AsyncSession) -> None:
    buffer = event_buffer(db)
    events = list(buffer.events)
    for lobby_event in events:
        await publish(db, lobby_event)
    buffer.events.clear()
    _maybe_drop(db, buffer)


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
            sync_session.info.pop(BUFFER_KEY, None)

    event.listen(session, "after_soft_rollback", clear_after_rollback)
    session.info[LISTENER_KEY] = True
