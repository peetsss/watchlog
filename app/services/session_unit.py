from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.lobby_events import (
    PENDING_EVENTS_KEY,
    PENDING_FINISHED_KEY,
    SAVE_CHANGED_KEY,
    discard_pending_events,
)


class SessionUnit:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    @asynccontextmanager
    async def transaction(self):
        try:
            yield self
            await self.commit()
        except Exception:
            await self.rollback()
            raise

    async def commit(self) -> None:
        if (
            PENDING_EVENTS_KEY in self.db.info
            or PENDING_FINISHED_KEY in self.db.info
            or SAVE_CHANGED_KEY in self.db.info
        ):
            raise RuntimeError("Lobby events require a LobbyUnit")
        await self.db.commit()

    async def rollback(self) -> None:
        discard_pending_events(self.db)
        await self.db.rollback()
