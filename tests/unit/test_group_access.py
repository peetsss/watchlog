import pytest
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.group import Group, GroupMembership
from app.models.user import User
from app.services import group_access, groups, invites


async def _group_with_admin(db_session: AsyncSession) -> tuple[Group, User]:
    admin = User(username="admin", password_hash="unused")
    group = Group(name="Friday Film Club")
    db_session.add_all([admin, group])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=admin.id))
    await db_session.commit()
    return group, admin


async def _unverified_user(db_session: AsyncSession) -> User:
    user = User(username="unverified", email="unverified@example.com", password_hash="unused")
    db_session.add(user)
    await db_session.commit()
    return user


async def _membership_count(db_session: AsyncSession, user_id: int) -> int:
    return int(
        await db_session.scalar(
            select(func.count()).select_from(GroupMembership).where(GroupMembership.user_id == user_id)
        )
        or 0
    )


async def test_legacy_join_rejects_an_unverified_user(db_session: AsyncSession) -> None:
    group, _ = await _group_with_admin(db_session)
    user = await _unverified_user(db_session)
    user_id = user.id

    with pytest.raises(AppError) as exc_info:
        await groups.join_group(db_session, user, group.id, require_verified=True)

    assert exc_info.value.code == "email_unverified"
    assert exc_info.value.status_code == 403
    await db_session.rollback()
    assert await _membership_count(db_session, user_id) == 0


async def test_invite_join_rejects_an_unverified_user(db_session: AsyncSession) -> None:
    group, admin = await _group_with_admin(db_session)
    token = await invites.create_invite(db_session, group, admin)
    user = await _unverified_user(db_session)
    user_id = user.id

    with pytest.raises(AppError) as exc_info:
        await invites.join_invite(db_session, token, user, require_verified=True)

    assert exc_info.value.code == "email_unverified"
    assert exc_info.value.status_code == 403
    await db_session.rollback()
    assert await _membership_count(db_session, user_id) == 0


async def test_join_locks_the_group_before_reading_membership(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group, admin = await _group_with_admin(db_session)
    order: list[str] = []
    original_execute = db_session.execute
    original_scalar = db_session.scalar

    async def execute(statement: object, *args: object, **kwargs: object) -> object:
        text = str(statement).lower()
        if "from groups" in text and "for update" in text:
            order.append("group")
        return await original_execute(statement, *args, **kwargs)

    async def scalar(statement: object, *args: object, **kwargs: object) -> object:
        if "from group_memberships" in str(statement).lower():
            order.append("membership")
        return await original_scalar(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "execute", execute)
    monkeypatch.setattr(db_session, "scalar", scalar)

    await groups.join_group(db_session, admin, group.id, require_verified=False)

    assert order[0] == "group"
    assert "membership" in order


async def test_try_join_recovers_from_a_concurrent_membership(
    app: FastAPI,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group, _ = await _group_with_admin(db_session)
    user = await _unverified_user(db_session)
    user_id = user.id
    original_flush = db_session.flush
    recomputed: list[object] = []
    original_recompute = group_access.recompute_watched_statuses

    async def recompute(db: AsyncSession, group_id: object, *, lock_group: bool = True) -> None:
        recomputed.append((group_id, lock_group))
        await original_recompute(db, group_id, lock_group=lock_group)

    monkeypatch.setattr(group_access, "recompute_watched_statuses", recompute)

    async def racing_flush(*args: object, **kwargs: object) -> None:
        async with app.state.sessionmaker() as other:
            other.add(GroupMembership(group_id=group.id, user_id=user_id))
            await other.commit()
        await original_flush(*args, **kwargs)

    monkeypatch.setattr(db_session, "flush", racing_flush)

    await group_access.try_join_locked(db_session, group, user, require_verified=False)

    assert await _membership_count(db_session, user_id) == 1
    assert recomputed == [(group.id, False)]


async def test_try_join_does_not_commit(db_session: AsyncSession) -> None:
    group, _ = await _group_with_admin(db_session)
    user = await _unverified_user(db_session)
    user_id = user.id

    await group_access.try_join_locked(db_session, group, user, require_verified=False)
    await db_session.rollback()

    assert await _membership_count(db_session, user_id) == 0
