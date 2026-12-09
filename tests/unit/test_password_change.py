import asyncio

import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.core.sessions import new_session
from app.models.user import User
from app.services import account as account_service
from app.services.auth import authenticate
from app.services.email_tokens import issue_email_token
from app.services.passwords import hash_password
from app.services.viewer_session import resolve_viewer


async def _create_user(db_session: AsyncSession, username: str = "alice") -> User:
    user = User(
        username=username,
        email=f"{username}@example.com",
        password_hash=await hash_password("old password"),
    )
    db_session.add(user)
    await db_session.commit()
    return user


async def test_change_password_rejects_a_stale_current_password(
    app: FastAPI,
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session)

    async with app.state.sessionmaker() as other:
        reset_user = await other.get(User, user.id)
        assert reset_user is not None
        reset_user.password_hash = await hash_password("reset password")
        reset_user.session_epoch += 1
        await other.commit()

    with pytest.raises(AppError) as exc_info:
        await account_service.change_password(db_session, user, "old password", "new password")

    assert exc_info.value.code == "invalid_credentials"
    assert exc_info.value.status_code == 401


async def test_change_password_blocks_on_the_user_row_lock(
    app: FastAPI,
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session)

    async with app.state.sessionmaker() as reset_session:
        locked = await reset_session.scalar(select(User).where(User.id == user.id).with_for_update())
        assert locked is not None
        locked.password_hash = await hash_password("reset password")
        locked.session_epoch += 1

        task = asyncio.create_task(account_service.change_password(db_session, user, "old password", "new password"))
        await asyncio.sleep(0.1)
        assert not task.done()
        await reset_session.commit()

    with pytest.raises(AppError) as exc_info:
        await asyncio.wait_for(task, timeout=2)

    assert exc_info.value.code == "invalid_credentials"
    assert exc_info.value.status_code == 401


async def test_change_password_increments_the_epoch(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    user = await _create_user(db_session)
    old_epoch = user.session_epoch
    session = new_session("member", user_id=user.id, session_epoch=old_epoch)

    await account_service.change_password(db_session, user, "old password", "new password")

    assert user.session_epoch == old_epoch + 1
    assert await resolve_viewer(db_session, session, test_settings) is None


async def test_login_epoch_is_rejected_after_a_password_reset(
    app: FastAPI,
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    await _create_user(db_session)
    authenticated = await authenticate(db_session, "alice", "old password")
    assert authenticated is not None
    user, session_epoch = authenticated

    async with app.state.sessionmaker() as other:
        reset_user = await other.get(User, user.id)
        assert reset_user is not None
        reset_user.password_hash = await hash_password("reset password")
        reset_user.session_epoch += 1
        await other.commit()

    session = new_session("member", user_id=user.id, session_epoch=session_epoch)
    async with app.state.sessionmaker() as check:
        assert await resolve_viewer(check, session, test_settings) is None


async def test_reset_password_increments_the_epoch(
    db_session: AsyncSession,
) -> None:
    user = await _create_user(db_session)
    old_epoch = user.session_epoch
    token = await issue_email_token(db_session, user, "reset_password")

    await account_service.reset_password(db_session, token, "new password")

    assert user.session_epoch == old_epoch + 1
