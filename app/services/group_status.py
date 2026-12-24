from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from typing import Final
from uuid import UUID

from sqlalchemy import Select, and_, false, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.models.group import Group, GroupMembership, GroupMovie
from app.models.personal import PERSONAL_WATCHED, PersonalEntry
from app.models.user import User

UP_NEXT: Final[str] = "up_next"
WATCHED: Final[str] = "watched"


def active_score_rows(
    *,
    group_id: UUID | None = None,
    group_ids: list[UUID] | None = None,
    group_movie_ids: list[int] | None = None,
) -> Select[tuple[int, int, int, Decimal, datetime]]:
    statement = (
        select(
            PersonalEntry.id.label("personal_entry_id"),
            GroupMovie.id.label("group_movie_id"),
            PersonalEntry.user_id,
            PersonalEntry.score,
            PersonalEntry.updated_at,
        )
        .join(GroupMovie, GroupMovie.movie_id == PersonalEntry.movie_id)
        .join(
            GroupMembership,
            and_(
                GroupMembership.group_id == GroupMovie.group_id,
                GroupMembership.user_id == PersonalEntry.user_id,
            ),
        )
        .join(User, User.id == PersonalEntry.user_id)
        .where(
            PersonalEntry.status == PERSONAL_WATCHED,
            PersonalEntry.score.is_not(None),
            User.is_active.is_(True),
        )
    )
    if group_id is not None:
        statement = statement.where(GroupMovie.group_id == group_id)
    if group_ids is not None:
        statement = statement.where(GroupMovie.group_id.in_(group_ids) if group_ids else false())
    if group_movie_ids is not None:
        statement = statement.where(GroupMovie.id.in_(group_movie_ids) if group_movie_ids else false())
    return statement


def watched_threshold(member_count: int) -> int:
    return member_count // 2 + 1


def is_watched(score_count: int, member_count: int) -> bool:
    return member_count > 0 and score_count >= watched_threshold(member_count)


def status_for(score_count: int, member_count: int) -> str:
    return WATCHED if is_watched(score_count, member_count) else UP_NEXT


async def scored_movie_ids(db: AsyncSession, group_id: UUID) -> set[int]:
    active_scores = active_score_rows(group_id=group_id).subquery()
    rows = await db.scalars(
        select(GroupMovie.movie_id)
        .join(active_scores, active_scores.c.group_movie_id == GroupMovie.id)
        .where(GroupMovie.group_id == group_id)
        .distinct()
    )
    return {int(movie_id) for movie_id in rows}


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


def _apply_watched_statuses(session: Session, group_id: UUID, *, lock_group: bool = True) -> None:
    if lock_group:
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
    active_scores = active_score_rows(group_id=group_id).subquery()
    score_counts = dict(
        session.execute(
            select(active_scores.c.group_movie_id, func.count(active_scores.c.personal_entry_id))
            .group_by(active_scores.c.group_movie_id)
            .order_by(active_scores.c.group_movie_id)
        ).all()
    )
    group_movies = session.scalars(select(GroupMovie).where(GroupMovie.group_id == group_id))
    for group_movie in group_movies:
        group_movie.status = status_for(int(score_counts.get(group_movie.id, 0)), total_members)


async def recompute_watched_statuses(db: AsyncSession, group_id: UUID, *, lock_group: bool = True) -> None:
    await db.run_sync(lambda session: _apply_watched_statuses(session, group_id, lock_group=lock_group))


def recompute_watched_statuses_sync(session: Session, group_id: UUID, *, lock_group: bool = True) -> None:
    _apply_watched_statuses(session, group_id, lock_group=lock_group)


async def lock_groups(db: AsyncSession, group_ids: Iterable[UUID]) -> list[UUID]:
    ordered = sorted(set(group_ids))
    if not ordered:
        return ordered
    await db.execute(select(Group.id).where(Group.id.in_(ordered)).order_by(Group.id).with_for_update(of=Group))
    return ordered


def lock_groups_sync(session: Session, group_ids: Iterable[UUID]) -> list[UUID]:
    ordered = sorted(set(group_ids))
    if not ordered:
        return ordered
    session.execute(select(Group.id).where(Group.id.in_(ordered)).order_by(Group.id).with_for_update(of=Group))
    return ordered


async def recompute_locked_groups(db: AsyncSession, group_ids: Iterable[UUID]) -> None:
    for group_id in sorted(set(group_ids)):
        await recompute_watched_statuses(db, group_id, lock_group=False)


def recompute_locked_groups_sync(session: Session, group_ids: Iterable[UUID]) -> None:
    for group_id in sorted(set(group_ids)):
        recompute_watched_statuses_sync(session, group_id, lock_group=False)
