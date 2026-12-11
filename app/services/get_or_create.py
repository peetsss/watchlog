from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement


async def get_or_create[T](
    db: AsyncSession,
    model: type[T],
    where: tuple[ColumnElement[bool], ...],
    factory: Callable[[], T],
) -> T:
    existing = await db.scalar(select(model).where(*where))
    if existing is not None:
        return existing
    created = factory()
    try:
        async with db.begin_nested():
            db.add(created)
            await db.flush()
    except IntegrityError:
        existing = await db.scalar(select(model).where(*where))
        if existing is None:
            raise
        return existing
    return created
