from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.lobby_events import discard_pending_events, has_pending_effects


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
        if has_pending_effects(self.db):
            raise RuntimeError("Lobby events require a LobbyUnit")
        await self.db.commit()

    async def rollback(self) -> None:
        discard_pending_events(self.db)
        await self.db.rollback()
