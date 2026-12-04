from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.sessions import SessionData, SessionStore, ttl_for
from app.models.guest import Guest
from app.models.user import User
from app.services.guest import touch_guest
from app.services.identity import Viewer


def guest_is_active(guest: Guest | None, now: datetime | None = None) -> bool:
    if guest is None or guest.claimed_by_user_id is not None:
        return False
    moment = now or datetime.now(UTC)
    return guest.expires_at is None or guest.expires_at > moment


def user_is_active(user: User | None) -> bool:
    return user is not None and user.is_active


async def lock_active_guest(db: AsyncSession, guest_id: UUID) -> Guest | None:
    guest = await db.scalar(
        select(Guest).where(Guest.id == guest_id).with_for_update().execution_options(populate_existing=True)
    )
    if guest is None or not guest_is_active(guest):
        return None
    return guest


@dataclass(frozen=True)
class SessionRefresh:
    data: SessionData
    refreshed: bool


async def refresh_session(
    store: SessionStore,
    session_id: str,
    data: SessionData,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> SessionRefresh | None:
    ttl = ttl_for(data.kind, settings)
    moment = now or datetime.now(UTC)
    if (moment - data.last_seen).total_seconds() >= settings.session_touch_interval_seconds:
        refreshed = data.model_copy(update={"last_seen": moment})
        if not await store.refresh(session_id, refreshed, ttl):
            return None
        return SessionRefresh(refreshed, True)
    await store.touch(session_id, ttl)
    return SessionRefresh(data, False)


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
) -> Guest | None:
    if data is None or data.kind != "guest" or data.guest_id is None:
        return None
    guest = await db.get(Guest, data.guest_id)
    if guest is None or not guest_is_active(guest):
        return None
    if touch:
        await touch_guest(db, guest, settings.guest_session_ttl_seconds)
    return guest


async def resolve_viewer(
    db: AsyncSession,
    data: SessionData | None,
    settings: Settings,
    *,
    touch: bool = True,
) -> Viewer | None:
    user = await resolve_member(db, data)
    if user is not None:
        return Viewer.for_user(user)
    guest = await resolve_guest(db, data, settings, touch=touch)
    if guest is not None:
        return Viewer.for_guest(guest)
    return None
