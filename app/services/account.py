from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models.user import User
from app.services.auth import set_password
from app.services.email_identity import (
    can_resend_verification,
    can_reset_password,
    find_by_email,
    normalize_email,
    public_url,
    queue_verification,
)
from app.services.email_tokens import consume_email_token, issue_email_token
from app.services.mail import queue_email
from app.services.passwords import verify_password
from app.services.session_service import SessionRevocation
from app.services.viewer_session import user_is_active


async def queue_verification_email(db: AsyncSession, settings: Settings, user: User) -> None:
    if user.email is None:
        raise AppError("Add an email address before requesting verification.", code="email_missing", status_code=400)
    await queue_verification(db, settings, user, user.email)
    await db.flush()


async def resend_verification(db: AsyncSession, settings: Settings, email: str) -> None:
    user = await find_by_email(db, email)
    if not can_resend_verification(user):
        return
    await queue_verification(db, settings, user, user.email)
    await db.flush()


async def request_password_reset(db: AsyncSession, settings: Settings, email: str) -> None:
    user = await find_by_email(db, email)
    if not can_reset_password(user):
        return
    token = await issue_email_token(db, user, "reset_password")
    queue_email(
        db,
        template="reset_password",
        recipient=user.email,
        payload={
            "username": user.username,
            "public_url": public_url(settings),
            "token": token,
        },
    )
    await db.flush()


async def verify_email(db: AsyncSession, raw_token: str) -> User:
    token = await consume_email_token(db, raw_token, ("verify_email", "change_email"))
    user = await db.get(User, token.user_id)
    if user is None or not user_is_active(user):
        raise AppError("This link is invalid or has expired.", code="invalid_token", status_code=400)

    now = datetime.now(UTC)
    if token.purpose == "verify_email":
        user.email_verified_at = now
        user.pending_email = None
    else:
        target_email = token.target_email
        if target_email is None:
            raise AppError("This link is invalid or has expired.", code="invalid_token", status_code=400)
        existing = await find_by_email(db, target_email)
        if existing is not None and existing.id != user.id:
            raise AppError("That email is already in use.", code="email_taken", status_code=409)
        previous_email = user.email
        user.email = target_email.lower()
        user.email_verified_at = now
        user.pending_email = None
        if previous_email is not None:
            queue_email(
                db,
                template="email_changed",
                recipient=previous_email,
                payload={"username": user.username, "email": user.email},
            )

    await db.flush()
    return user


async def reset_password(db: AsyncSession, raw_token: str, new_password: str) -> SessionRevocation:
    token = await consume_email_token(db, raw_token, "reset_password")
    user = await db.scalar(
        select(User).where(User.id == token.user_id).with_for_update().execution_options(populate_existing=True)
    )
    if user is None or not user_is_active(user):
        raise AppError("This link is invalid or has expired.", code="invalid_token", status_code=400)
    await set_password(db, user, new_password)
    user.session_epoch += 1
    if user.email is not None:
        queue_email(
            db,
            template="password_changed",
            recipient=user.email,
            payload={"username": user.username},
        )
    await db.flush()
    return SessionRevocation(user_id=user.id)


async def change_password(
    db: AsyncSession,
    user: User,
    current_password: str,
    new_password: str,
) -> SessionRevocation:
    locked = await db.scalar(
        select(User).where(User.id == user.id).with_for_update().execution_options(populate_existing=True)
    )
    if locked is None or not user_is_active(locked):
        raise AppError("Authentication is required.", code="unauthorized", status_code=401)
    if not await verify_password(current_password, locked.password_hash):
        raise AppError("That password is not correct.", code="invalid_credentials", status_code=401)
    await set_password(db, locked, new_password)
    locked.session_epoch += 1
    if locked.email is not None:
        queue_email(
            db,
            template="password_changed",
            recipient=locked.email,
            payload={"username": locked.username},
        )
    await db.flush()
    return SessionRevocation(user_id=locked.id)


async def change_email(
    db: AsyncSession,
    settings: Settings,
    user: User,
    new_email: str,
    password: str,
) -> None:
    if not await verify_password(password, user.password_hash):
        raise AppError("That password is not correct.", code="invalid_credentials", status_code=401)
    normalized = normalize_email(new_email)
    if normalized == user.email:
        raise AppError("That is already your email.", code="email_unchanged", status_code=400)
    existing = await find_by_email(db, normalized)
    if existing is not None and existing.id != user.id:
        raise AppError("That email is already in use.", code="email_taken", status_code=409)

    user.pending_email = normalized
    await queue_verification(
        db,
        settings,
        user,
        normalized,
        purpose="change_email",
        target_email=normalized,
    )
    await db.flush()
