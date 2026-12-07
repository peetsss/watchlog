import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm.attributes import set_committed_value

from app.core.config import Settings
from app.core.sessions import SessionData
from app.models.guest import Guest
from app.models.user import User
from app.services.identity import Viewer
from app.services.session_service import SessionRefresh, refresh_session

logger = logging.getLogger(__name__)

__all__ = [
    "SessionRefresh",
    "guest_is_active",
    "lock_active_guest",
    "refresh_session",
    "resolve_guest",
    "resolve_member",
    "resolve_viewer",
    "user_is_active",
    "viewer_region",
]


def guest_is_active(guest: Guest | None, now: datetime | None = None) -> bool:
    if guest is None or guest.claimed_by_user_id is not None:
        return False
    moment = now or datetime.now(UTC)
    return guest.expires_at is None or guest.expires_at > moment


class GuestKeepalive:
    def __init__(
        self,
        db: AsyncSession,
        sessionmaker: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self._sessionmaker = sessionmaker
        if self._sessionmaker is None and db.bind is not None:
            self._sessionmaker = async_sessionmaker(db.bind, expire_on_commit=False)

    async def touch(self, guest: Guest, ttl_seconds: int) -> None:
        now = datetime.now(UTC)
        expires_at = now + timedelta(seconds=ttl_seconds)
        if guest.expires_at is not None and guest.expires_at > now + timedelta(seconds=ttl_seconds // 2):
            return
        if self._sessionmaker is None:
            return
        async with self._sessionmaker() as session:
            row = await session.get(Guest, guest.id, with_for_update=True)
            if row is None or not guest_is_active(row):
                return
            row.expires_at = expires_at
            await session.commit()
        set_committed_value(guest, "expires_at", expires_at)


def user_is_active(user: User | None) -> bool:
    return user is not None and user.is_active


async def lock_active_guest(db: AsyncSession, guest_id: UUID) -> Guest | None:
    guest = await db.scalar(
        select(Guest).where(Guest.id == guest_id).with_for_update().execution_options(populate_existing=True)
    )
    if guest is None or not guest_is_active(guest):
        return None
    return guest


def viewer_region(viewer: Viewer, settings: Settings) -> str:
    return viewer.user.region if viewer.user is not None else settings.default_region


async def resolve_member(db: AsyncSession, data: SessionData | None) -> User | None:
    if data is None or data.kind != "member" or data.user_id is None:
        return None
    user = await db.get(User, data.user_id)
    if not user_is_active(user):
        return None
    if data.session_epoch is None or data.session_epoch != user.session_epoch:
        return None
    return user


async def resolve_guest(
    db: AsyncSession,
    data: SessionData | None,
    settings: Settings,
    *,
    touch: bool,
    sessionmaker: async_sessionmaker[AsyncSession] | None = None,
) -> Guest | None:
    if data is None or data.kind != "guest" or data.guest_id is None:
        return None
    guest = await db.get(Guest, data.guest_id)
    if guest is None or not guest_is_active(guest):
        return None
    if touch:
        try:
            await GuestKeepalive(db, sessionmaker).touch(guest, settings.guest_session_ttl_seconds)
        except Exception:
            logger.warning("Failed to extend guest session %s", guest.id, exc_info=True)
    return guest


async def resolve_viewer(
    db: AsyncSession,
    data: SessionData | None,
    settings: Settings,
    *,
    touch: bool = True,
    sessionmaker: async_sessionmaker[AsyncSession] | None = None,
) -> Viewer | None:
    user = await resolve_member(db, data)
    if user is not None:
        return Viewer.for_user(user)
    guest = await resolve_guest(db, data, settings, touch=touch, sessionmaker=sessionmaker)
    if guest is not None:
        return Viewer.for_guest(guest)
    return None
