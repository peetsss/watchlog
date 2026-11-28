from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import rules
from app.models.group import Group, GroupMovie
from app.models.movie import Movie


class PoolSelector(Protocol):
    async def select(self, db: AsyncSession, group: Group | None, size: int) -> list[int]: ...


class RandomPoolSelector:
    async def select(self, db: AsyncSession, group: Group | None, size: int) -> list[int]:
        if size < 1:
            raise ValueError(f"Pool size must be at least 1, got {size}")
        statement = select(Movie.id).where(Movie.adult.is_(False))
        if group is not None:
            statement = statement.where(
                Movie.id.not_in(select(GroupMovie.movie_id).where(GroupMovie.group_id == group.id))
            )
        statement = statement.order_by(func.random()).limit(size)
        return list(await db.scalars(statement))


async def resolve_pool(
    db: AsyncSession,
    group: Group | None = None,
    size: int = rules.POOL_SIZE,
    selector: PoolSelector | None = None,
) -> list[int]:
    return await (selector or RandomPoolSelector()).select(db, group, size)
