from sqlalchemy.ext.asyncio import AsyncSession

from app.services.lobby_events import bound_publisher, discard_pending_events
from app.services.lobby_unit import LobbyUnit


class SessionUnit:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self._lobby = LobbyUnit(db) if bound_publisher(db) is not None else None

    async def flush(self) -> None:
        await self.db.flush()

    async def commit(self) -> None:
        if self._lobby is not None:
            await self._lobby.commit_and_publish()
        else:
            await self.db.commit()

    async def rollback(self) -> None:
        if self._lobby is not None:
            await self._lobby.rollback()
        else:
            discard_pending_events(self.db)
            await self.db.rollback()
