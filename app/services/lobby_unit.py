from sqlalchemy.ext.asyncio import AsyncSession

from app.services.lobby_events import (
    Publisher,
    bind_publisher,
    defer_commits,
    discard_pending_events,
    flush_pending_events,
)


class LobbyUnit:
    def __init__(self, db: AsyncSession, publisher: Publisher | None = None) -> None:
        self._db = db
        if publisher is not None:
            bind_publisher(db, publisher)
        defer_commits(db)

    async def flush_changes(self) -> None:
        await self._db.flush()

    async def commit_and_publish(self) -> None:
        await self._db.commit()
        await flush_pending_events(self._db)

    async def rollback(self) -> None:
        discard_pending_events(self._db)
        await self._db.rollback()
