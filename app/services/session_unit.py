from sqlalchemy.ext.asyncio import AsyncSession

from app.services.lobby_events import discard_pending_events


class SessionUnit:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def commit(self) -> None:
        await self.db.commit()

    async def rollback(self) -> None:
        discard_pending_events(self.db)
        await self.db.rollback()
