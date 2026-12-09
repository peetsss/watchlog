from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import rules
from app.models.group import Group, GroupMovie
from app.models.movie import Movie


async def select_pool(
    db: AsyncSession,
    group: Group | None = None,
    size: int = rules.POOL_SIZE,
) -> list[int]:
    if size < 1:
        raise ValueError(f"Pool size must be at least 1, got {size}")
    statement = select(Movie.id).where(Movie.adult.is_(False))
    if group is not None:
        statement = statement.where(Movie.id.not_in(select(GroupMovie.movie_id).where(GroupMovie.group_id == group.id)))
    statement = statement.order_by(func.random()).limit(size)
    return list(await db.scalars(statement))
