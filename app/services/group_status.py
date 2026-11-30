from datetime import datetime
from decimal import Decimal
from typing import Final
from uuid import UUID

from sqlalchemy import Select, and_, false, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.models.group import Group, GroupMembership, GroupMovie, Review
from app.models.user import User

UP_NEXT: Final[str] = "up_next"
WATCHED: Final[str] = "watched"


def active_review_rows(
    *,
    group_id: UUID | None = None,
    group_ids: list[UUID] | None = None,
    group_movie_ids: list[int] | None = None,
) -> Select[tuple[int, int, int, Decimal, datetime]]:
    statement = (
        select(Review.id, Review.group_movie_id, Review.user_id, Review.score, Review.updated_at)
        .join(GroupMovie, GroupMovie.id == Review.group_movie_id)
        .join(
            GroupMembership,
            and_(
                GroupMembership.user_id == Review.user_id,
                GroupMembership.group_id == GroupMovie.group_id,
            ),
        )
        .join(User, User.id == Review.user_id)
        .where(User.is_active.is_(True))
    )
    if group_id is not None:
        statement = statement.where(GroupMovie.group_id == group_id)
    if group_ids is not None:
        statement = statement.where(GroupMovie.group_id.in_(group_ids) if group_ids else false())
    if group_movie_ids is not None:
        statement = statement.where(Review.group_movie_id.in_(group_movie_ids) if group_movie_ids else false())
    return statement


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
    active_reviews = active_review_rows(group_id=group_id).subquery()
    score_counts = dict(
        (
            await db.execute(
                select(active_reviews.c.group_movie_id, func.count(active_reviews.c.id))
                .group_by(active_reviews.c.group_movie_id)
                .order_by(active_reviews.c.group_movie_id)
            )
        ).all()
    )
    group_movies = await db.scalars(select(GroupMovie).where(GroupMovie.group_id == group_id))
    for group_movie in group_movies:
        group_movie.status = status_for(int(score_counts.get(group_movie.id, 0)), total_members)


def recompute_watched_statuses_sync(session: Session, group_id: UUID) -> None:
    session.execute(select(Group.id).where(Group.id == group_id).with_for_update())
    total_members = int(
        session.scalar(
            select(func.count())
            .select_from(GroupMembership)
            .join(User, User.id == GroupMembership.user_id)
            .where(GroupMembership.group_id == group_id, User.is_active.is_(True))
        )
        or 0
    )
    active_reviews = active_review_rows(group_id=group_id).subquery()
    score_counts = dict(
        session.execute(
            select(active_reviews.c.group_movie_id, func.count(active_reviews.c.id))
            .group_by(active_reviews.c.group_movie_id)
            .order_by(active_reviews.c.group_movie_id)
        ).all()
    )
    group_movies = session.scalars(select(GroupMovie).where(GroupMovie.group_id == group_id))
    for group_movie in group_movies:
        group_movie.status = status_for(int(score_counts.get(group_movie.id, 0)), total_members)
