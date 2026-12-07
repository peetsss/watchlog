from sqlalchemy.ext.asyncio import AsyncSession

from app.services.lobby_events import (
    Publisher,
    bind_publisher,
    defer_commits,
    discard_pending_events,
    flush_pending_events,
)


class LobbyUnit:
    def __init__(self, db: AsyncSession, publisher: Publisher) -> None:
        self._db = db
        bind_publisher(db, publisher)
        defer_commits(db)

    async def commit(self) -> None:
        await self._db.commit()

    async def flush(self) -> None:
        await flush_pending_events(self._db)

    async def rollback(self) -> None:
        discard_pending_events(self._db)
        await self._db.rollback()
