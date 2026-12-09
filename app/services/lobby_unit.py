from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession

from app.realtime.events import LobbyEvent
from app.services.effects_guard import clear_pending_effects, mark_pending_effects
from app.services.lobby_events import Publisher, publish
from app.services.lobby_finished import LobbyFinished, record_group_winner
from app.services.lobby_store import SaveOutcome


class LobbyUnit:
    def __init__(self, db: AsyncSession, publisher: Publisher) -> None:
        self.db = db
        self._publisher = publisher
        self._events: list[LobbyEvent] = []
        self._finished: list[LobbyFinished] = []

    def record(self, outcome: SaveOutcome) -> None:
        if outcome.event is not None:
            self._events.append(outcome.event)
        if outcome.finished is not None:
            self._finished.append(outcome.finished)
        if outcome.event is not None or outcome.finished is not None:
            mark_pending_effects(self.db)

    def record_event(self, event: LobbyEvent) -> None:
        self._events.append(event)
        mark_pending_effects(self.db)

    async def flush_changes(self) -> None:
        await self.db.flush()

    @asynccontextmanager
    async def transaction(self):
        try:
            yield self
            await self.commit_and_publish()
        except Exception:
            await self.rollback()
            raise

    async def commit_and_publish(self) -> None:
        await self.db.flush()
        for finished in self._finished:
            await record_group_winner(self.db, finished)
        await self.db.commit()
        for event in self._events:
            await publish(event, self._publisher)
        self._events.clear()
        self._finished.clear()
        clear_pending_effects(self.db)

    async def rollback(self) -> None:
        self._events.clear()
        self._finished.clear()
        clear_pending_effects(self.db)
        await self.db.rollback()
