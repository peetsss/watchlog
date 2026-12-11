from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.user import User
from app.services.email_tokens import issue_email_token
from app.services.mail import queue_email
from app.services.viewer_session import user_is_active

VerificationPurpose = Literal["verify_email", "change_email"]


def normalize_email(value: str) -> str:
    return value.strip().lower()


def public_url(settings: Settings) -> str:
    return settings.public_url or ""


async def find_by_email(db: AsyncSession, email: str) -> User | None:
    return await db.scalar(select(User).where(func.lower(User.email) == normalize_email(email)))


def can_resend_verification(user: User | None) -> bool:
    return user is not None and user_is_active(user) and user.email is not None and user.email_verified_at is None


def can_reset_password(user: User | None) -> bool:
    return user is not None and user_is_active(user) and user.email is not None and user.email_verified_at is not None


async def queue_verification(
    db: AsyncSession,
    settings: Settings,
    user: User,
    email: str,
    *,
    purpose: VerificationPurpose = "verify_email",
    target_email: str | None = None,
) -> None:
    token = await issue_email_token(db, user, purpose, target_email)
    queue_email(
        db,
        template="verify_email",
        recipient=email,
        payload={
            "username": user.username,
            "public_url": public_url(settings),
            "token": token,
        },
    )
