from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.lobby_events import (
    Publisher,
    bind_publisher,
    bound_publisher,
    clear_save_changed,
    discard_pending_events,
    flush_finished,
    flush_pending_events,
)


class LobbyUnit:
    def __init__(self, db: AsyncSession, publisher: Publisher | None = None) -> None:
        self.db = db
        self._db = db
        resolved = publisher if publisher is not None else bound_publisher(db)
        if resolved is None:
            raise RuntimeError("A lobby unit requires a publisher")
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
        await flush_finished(self._db)
        await self._db.commit()
        await flush_pending_events(self._db)
        clear_save_changed(self._db)

    async def rollback(self) -> None:
        discard_pending_events(self._db)
        await self._db.rollback()
