from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.lobby_events import (
    Publisher,
    bind_publisher,
    bound_publisher,
    discard_pending_events,
    flush_finished,
    flush_pending_events,
    has_pending_effects,
)


class LobbyUnit:
    def __init__(self, db: AsyncSession, publisher: Publisher | None = None) -> None:
        self.db = db
        self._db = db
        resolved = publisher if publisher is not None else bound_publisher(db)
        self._publisher = resolved
        if resolved is not None:
            bind_publisher(db, resolved)

    async def flush_changes(self) -> None:
        await self._db.flush()

    @asynccontextmanager
    async def transaction(self):
        try:
            yield self
            await self.commit_and_publish()
        except Exception:
            await self.rollback()
            raise

    async def commit_and_publish(self) -> None:
        await self._db.flush()
        if self._publisher is None and has_pending_effects(self._db):
            raise RuntimeError("Lobby events require a publisher")
        await flush_finished(self._db)
        await self._db.commit()
        if self._publisher is not None:
            await flush_pending_events(self._db)

    async def rollback(self) -> None:
        discard_pending_events(self._db)
        await self._db.rollback()
