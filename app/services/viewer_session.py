from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.sessions import SessionData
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


def viewer_region(viewer: Viewer, settings: Settings) -> str:
    return viewer.user.region if viewer.user is not None else settings.default_region


async def resolve_viewer(db: AsyncSession, data: SessionData | None, settings: Settings) -> Viewer | None:
    if data is None:
        return None
    if data.kind == "member" and data.user_id is not None:
        user = await db.get(User, data.user_id)
        if user is None or not user_is_active(user):
            return None
        return Viewer.for_user(user)
    if data.kind == "guest" and data.guest_id is not None:
        guest = await db.get(Guest, data.guest_id)
        if guest is None or not guest_is_active(guest):
            return None
        await touch_guest(db, guest, settings.guest_session_ttl_seconds)
        return Viewer.for_guest(guest)
    return None
