from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import PENDING_LOBBY_EVENTS_KEY


@asynccontextmanager
async def unit_of_work(db: AsyncSession) -> AsyncIterator[AsyncSession]:
    try:
        yield db
    except Exception:
        db.info.pop(PENDING_LOBBY_EVENTS_KEY, None)
        await db.rollback()
        raise
    else:
        await db.commit()
