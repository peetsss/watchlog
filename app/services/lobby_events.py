import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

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
SCOPES_KEY = "lobby_event_scopes"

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
    db.info.pop(SCOPES_KEY, None)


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


@dataclass
class _SavepointScope:
    transaction: SessionTransaction
    events_length: int
    finished_length: int
    rolled_back: bool = False


def _truncate(info: dict[str, object], key: str, length: int) -> None:
    values = info.get(key)
    if values is None:
        return
    if length <= 0:
        info.pop(key, None)
    else:
        info[key] = values[:length]


def _install_listener(db: AsyncSession) -> None:
    session = db.sync_session
    if session.info.get(LISTENER_KEY):
        return

    def push_scope(sync_session: Session, transaction: SessionTransaction) -> None:
        if not transaction.nested:
            return
        scopes = sync_session.info.setdefault(SCOPES_KEY, [])
        if any(scope.transaction is transaction for scope in scopes):
            return
        scopes.append(
            _SavepointScope(
                transaction=transaction,
                events_length=len(sync_session.info.get(PENDING_EVENTS_KEY, [])),
                finished_length=len(sync_session.info.get(PENDING_FINISHED_KEY, [])),
            )
        )

    def mark_rollback(sync_session: Session) -> None:
        scopes = sync_session.info.get(SCOPES_KEY, [])
        if scopes:
            scopes[-1].rolled_back = True

    def pop_scope(sync_session: Session, transaction: SessionTransaction) -> None:
        scopes = sync_session.info.get(SCOPES_KEY, [])
        if scopes and scopes[-1].transaction is transaction and not scopes[-1].rolled_back:
            scopes.pop()
        if not scopes:
            sync_session.info.pop(SCOPES_KEY, None)

    def clear_after_rollback(sync_session: Session, previous: SessionTransaction) -> None:
        if previous.nested:
            scopes = sync_session.info.get(SCOPES_KEY, [])
            if scopes and scopes[-1].transaction is previous:
                scope = scopes.pop()
                _truncate(sync_session.info, PENDING_EVENTS_KEY, scope.events_length)
                _truncate(sync_session.info, PENDING_FINISHED_KEY, scope.finished_length)
            if not scopes:
                sync_session.info.pop(SCOPES_KEY, None)
            return
        if not sync_session.in_transaction():
            sync_session.info.pop(PENDING_EVENTS_KEY, None)
            sync_session.info.pop(PENDING_FINISHED_KEY, None)

    event.listen(session, "after_transaction_create", push_scope)
    event.listen(session, "after_rollback", mark_rollback)
    event.listen(session, "after_transaction_end", pop_scope)
    event.listen(session, "after_soft_rollback", clear_after_rollback)
    session.info[LISTENER_KEY] = True

    nested = session.get_nested_transaction()
    open_scopes = []
    while nested is not None:
        open_scopes.append(nested)
        parent = nested.parent
        nested = parent if parent is not None and parent.nested else None
    for transaction in reversed(open_scopes):
        push_scope(session, transaction)
