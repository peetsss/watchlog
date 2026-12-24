from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.models.group import Group
from app.models.movie import Movie
from app.models.user import User


async def lock_user(db: AsyncSession, user_id: int) -> None:
    await db.execute(select(User.id).where(User.id == user_id).with_for_update())


async def lock_users(db: AsyncSession, user_ids: Iterable[int]) -> list[int]:
    ordered = sorted(set(user_ids))
    if not ordered:
        return ordered
    await db.execute(select(User.id).where(User.id.in_(ordered)).order_by(User.id).with_for_update(of=User))
    return ordered


def lock_user_sync(session: Session, user_id: int) -> None:
    session.execute(select(User.id).where(User.id == user_id).with_for_update())


async def lock_movie(db: AsyncSession, movie_id: int) -> Movie | None:
    return await db.scalar(
        select(Movie).where(Movie.id == movie_id).with_for_update().execution_options(populate_existing=True)
    )


async def lock_movies(db: AsyncSession, movie_ids: Iterable[int]) -> list[int]:
    ordered = sorted(set(movie_ids))
    if not ordered:
        return ordered
    await db.execute(select(Movie.id).where(Movie.id.in_(ordered)).order_by(Movie.id).with_for_update(of=Movie))
    return ordered


def lock_movies_sync(session: Session, movie_ids: Iterable[int]) -> list[int]:
    ordered = sorted(set(movie_ids))
    if not ordered:
        return ordered
    session.execute(select(Movie.id).where(Movie.id.in_(ordered)).order_by(Movie.id).with_for_update(of=Movie))
    return ordered


async def lock_group(db: AsyncSession, group_id: UUID) -> None:
    await db.execute(select(Group.id).where(Group.id == group_id).with_for_update())


def lock_group_sync(session: Session, group_id: UUID) -> None:
    session.execute(select(Group.id).where(Group.id == group_id).with_for_update())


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
