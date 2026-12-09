from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.group import Group, GroupMembership
from app.models.user import User
from app.services.group_status import recompute_watched_statuses


@dataclass(frozen=True)
class Access:
    group: Group
    user: User
    membership: GroupMembership


async def get(db: AsyncSession, group_id: UUID) -> Group:
    group = await db.get(Group, group_id)
    if group is None:
        raise AppError("Group not found.", code="not_found", status_code=404)
    return group


async def lock(db: AsyncSession, group_id: UUID) -> None:
    await db.execute(select(Group.id).where(Group.id == group_id).with_for_update())


async def is_member(db: AsyncSession, group_id: UUID, user_id: int) -> bool:
    return (
        await db.scalar(
            select(GroupMembership.user_id).where(
                GroupMembership.group_id == group_id,
                GroupMembership.user_id == user_id,
            )
        )
        is not None
    )


async def active_member_ids(db: AsyncSession, group_id: UUID) -> set[int]:
    return set(
        await db.scalars(
            select(GroupMembership.user_id)
            .join(User, User.id == GroupMembership.user_id)
            .where(GroupMembership.group_id == group_id, User.is_active.is_(True))
        )
    )


async def member_group_ids(db: AsyncSession, user_id: int, group_ids: list[UUID]) -> set[UUID]:
    if not group_ids:
        return set()
    return set(
        await db.scalars(
            select(GroupMembership.group_id).where(
                GroupMembership.user_id == user_id,
                GroupMembership.group_id.in_(group_ids),
            )
        )
    )


async def require(db: AsyncSession, group_id: UUID, user: User) -> Access:
    group = await get(db, group_id)
    membership = await db.scalar(
        select(GroupMembership).where(
            GroupMembership.group_id == group.id,
            GroupMembership.user_id == user.id,
        )
    )
    if membership is None:
        raise AppError("You are not a member of this group.", code="not_a_member", status_code=403)
    return Access(group=group, user=user, membership=membership)


async def try_join(
    db: AsyncSession,
    group: Group,
    user: User,
    *,
    require_verified: bool,
) -> None:
    if require_verified and user.email_verified_at is None:
        raise AppError(
            "Verify your email before creating, inviting or joining a group.",
            code="email_unverified",
            status_code=403,
        )
    membership = await db.scalar(
        select(GroupMembership).where(
            GroupMembership.group_id == group.id,
            GroupMembership.user_id == user.id,
        )
    )
    if membership is not None:
        return
    try:
        async with db.begin_nested():
            db.add(GroupMembership(group_id=group.id, user_id=user.id, role="member"))
            await db.flush()
    except IntegrityError:
        membership = await db.scalar(
            select(GroupMembership).where(
                GroupMembership.group_id == group.id,
                GroupMembership.user_id == user.id,
            )
        )
        if membership is None:
            raise
        return
    await recompute_watched_statuses(db, group.id)
