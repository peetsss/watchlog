from typing import Final
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import Group, GroupMembership, GroupMovie, Review
from app.models.user import User

UP_NEXT: Final[str] = "up_next"
WATCHED: Final[str] = "watched"


def watched_threshold(member_count: int) -> int:
    return member_count // 2 + 1


def is_watched(score_count: int, member_count: int) -> bool:
    return member_count > 0 and score_count >= watched_threshold(member_count)


def status_for(score_count: int, member_count: int) -> str:
    return WATCHED if is_watched(score_count, member_count) else UP_NEXT


def promote(current: str, score_count: int, member_count: int) -> str:
    return WATCHED if is_watched(score_count, member_count) else current


async def member_count(db: AsyncSession, group_id: UUID) -> int:
    return int(
        await db.scalar(
            select(func.count())
            .select_from(GroupMembership)
            .join(User, User.id == GroupMembership.user_id)
            .where(GroupMembership.group_id == group_id, User.is_active.is_(True))
        )
        or 0
    )


async def recompute_watched_statuses(db: AsyncSession, group_id: UUID) -> None:
    await db.execute(select(Group.id).where(Group.id == group_id).with_for_update())
    total_members = await member_count(db, group_id)
    member_reviews = (
        select(Review.group_movie_id, func.count(Review.id).label("score_count"))
        .join(
            GroupMembership,
            and_(GroupMembership.user_id == Review.user_id, GroupMembership.group_id == group_id),
        )
        .join(User, User.id == GroupMembership.user_id)
        .where(GroupMembership.group_id == group_id, User.is_active.is_(True))
        .group_by(Review.group_movie_id)
        .subquery()
    )
    rows = await db.execute(
        select(GroupMovie, func.coalesce(member_reviews.c.score_count, 0))
        .outerjoin(member_reviews, member_reviews.c.group_movie_id == GroupMovie.id)
        .where(GroupMovie.group_id == group_id)
    )
    for group_movie, score_count in rows:
        group_movie.status = status_for(int(score_count), total_members)
