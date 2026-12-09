from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.core.config import Settings
from app.core.errors import AppError
from app.core.sessions import SessionData, SessionStore, new_session
from app.models.user import User
from app.services.moderation import is_allowed_name
from app.services.passwords import hash_password, verify_dummy_password, verify_password
from app.services.session_service import SessionService
from app.services.viewer_session import user_is_active


def _normalize_email(email: str) -> str:
    return email.strip().lower()


async def create_user(db: AsyncSession, username: str, email: str, password: str) -> User:
    normalized_email = _normalize_email(email)
    if not is_allowed_name(username):
        raise AppError(
            "That username isn't allowed. Pick another one.",
            code="username_not_allowed",
            status_code=400,
        )
    if await db.scalar(select(User.id).where(User.username == username)) is not None:
        raise AppError("That username is already taken.", code="username_taken", status_code=409)
    if await db.scalar(select(User.id).where(User.email == normalized_email)) is not None:
        raise AppError("That email is already in use.", code="email_taken", status_code=409)

    user = User(
        username=username,
        email=normalized_email,
        password_hash=await hash_password(password),
    )
    try:
        async with db.begin_nested():
            db.add(user)
            await db.flush()
    except IntegrityError as exc:
        if await db.scalar(select(User.id).where(User.username == username)) is not None:
            raise AppError("That username is already taken.", code="username_taken", status_code=409) from exc
        if await db.scalar(select(User.id).where(User.email == normalized_email)) is not None:
            raise AppError("That email is already in use.", code="email_taken", status_code=409) from exc
        raise
    await db.refresh(user)
    return user


async def authenticate(db: AsyncSession, identifier: str, password: str) -> tuple[User, int] | None:
    user = await db.scalar(
        select(User).where(
            or_(
                User.username == identifier,
                func.lower(User.email) == identifier.lower(),
            )
        )
    )
    if user is None:
        await verify_dummy_password(password)
        return None
    if not user_is_active(user):
        return None
    if not await verify_password(password, user.password_hash):
        return None
    return user, user.session_epoch


async def set_password(db: AsyncSession, user: User, password: str) -> None:
    user.password_hash = await hash_password(password)
    await db.flush()


async def start_member_session(
    request: Request,
    store: SessionStore,
    settings: Settings,
    user: User,
    *,
    session_epoch: int,
) -> tuple[str, SessionData]:
    data = new_session("member", user_id=user.id, session_epoch=session_epoch)
    return await rotate_session(request, store, settings, data)


async def rotate_session(
    request: Request,
    store: SessionStore,
    settings: Settings,
    data: SessionData,
) -> tuple[str, SessionData]:
    old_session_id = getattr(request.state, "session_id", None)
    session_id = await SessionService(store, settings).rotate_or_create(old_session_id, data)
    request.state.session = data
    request.state.session_id = session_id
    return session_id, data


async def ensure_session(request: Request, store: SessionStore, settings: Settings) -> tuple[str, SessionData]:
    existing = getattr(request.state, "session", None)
    existing_id = getattr(request.state, "session_id", None)
    if existing is not None and existing_id is not None:
        return existing_id, existing
    data = new_session("anonymous")
    session_id = await SessionService(store, settings).rotate_or_create(None, data)
    request.state.session = data
    request.state.session_id = session_id
    return session_id, data
