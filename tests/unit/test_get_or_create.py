from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.group import Group, GroupMembership
from app.models.user import User
from app.services.get_or_create import get_or_create


async def _user_and_group(db: AsyncSession) -> tuple[User, Group]:
    user = User(username="alice", password_hash="unused")
    group = Group(name="Friday Film Club")
    db.add_all([user, group])
    await db.flush()
    return user, group


def _membership(group: Group, user: User) -> GroupMembership:
    return GroupMembership(group_id=group.id, user_id=user.id)


async def test_get_or_create_creates_a_missing_row(db_session: AsyncSession) -> None:
    user, group = await _user_and_group(db_session)

    membership = await get_or_create(
        db_session,
        GroupMembership,
        (GroupMembership.group_id == group.id, GroupMembership.user_id == user.id),
        lambda: _membership(group, user),
    )

    assert membership.group_id == group.id
    assert membership.user_id == user.id


async def test_get_or_create_returns_the_existing_row(db_session: AsyncSession) -> None:
    user, group = await _user_and_group(db_session)
    existing = _membership(group, user)
    existing.joined_at = datetime(2020, 1, 1, tzinfo=UTC)
    db_session.add(existing)
    await db_session.flush()

    membership = await get_or_create(
        db_session,
        GroupMembership,
        (GroupMembership.group_id == group.id, GroupMembership.user_id == user.id),
        lambda: _membership(group, user),
    )

    assert membership.group_id == group.id
    assert membership.user_id == user.id
    assert membership.joined_at == datetime(2020, 1, 1, tzinfo=UTC)


async def test_get_or_create_recovers_from_a_concurrent_insert(
    db_session: AsyncSession,
    monkeypatch,
) -> None:
    user, group = await _user_and_group(db_session)
    await db_session.commit()
    other_maker = async_sessionmaker(db_session.bind, expire_on_commit=False)
    original_flush = db_session.flush
    inserted = False

    async def flush_before_concurrent_insert(*args: object, **kwargs: object) -> None:
        nonlocal inserted
        if not inserted:
            inserted = True
            async with other_maker() as other:
                other.add(_membership(group, user))
                await other.commit()
        await original_flush(*args, **kwargs)

    monkeypatch.setattr(db_session, "flush", flush_before_concurrent_insert)

    membership = await get_or_create(
        db_session,
        GroupMembership,
        (GroupMembership.group_id == group.id, GroupMembership.user_id == user.id),
        lambda: _membership(group, user),
    )

    assert membership.group_id == group.id
    count = await db_session.scalar(
        select(func.count())
        .select_from(GroupMembership)
        .where(GroupMembership.group_id == group.id, GroupMembership.user_id == user.id)
    )
    assert count == 1
