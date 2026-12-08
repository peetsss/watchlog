from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.effects_guard import clear_pending_effects, has_pending_effects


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
            raise RuntimeError("Pending effects require a unit that publishes them")
        await self.db.commit()

    async def rollback(self) -> None:
        clear_pending_effects(self.db)
        await self.db.rollback()
