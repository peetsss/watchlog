from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.sessions import new_session
from app.models.guest import Guest
from app.models.user import User
from app.services.identity import Viewer
from app.services.viewer_session import guest_is_active, resolve_viewer, viewer_region


def test_guest_is_active_checks_claim_and_expiry() -> None:
    now = datetime.now(UTC)
    active = Guest(display_name="Riley", expires_at=now + timedelta(hours=1))
    expired = Guest(display_name="Riley", expires_at=now - timedelta(minutes=1))
    claimed = Guest(display_name="Riley", claimed_by_user_id=1, expires_at=now + timedelta(hours=1))
    no_expiry = Guest(display_name="Riley")

    assert guest_is_active(None) is False
    assert guest_is_active(active) is True
    assert guest_is_active(expired) is False
    assert guest_is_active(claimed) is False
    assert guest_is_active(no_expiry) is True


def test_viewer_region_uses_the_member_region(test_settings: Settings) -> None:
    user = User(username="alice", password_hash="unused", region="GB")
    guest = Guest(display_name="Riley")

    assert viewer_region(Viewer.for_user(user), test_settings) == "GB"
    assert viewer_region(Viewer.for_guest(guest), test_settings) == test_settings.default_region


async def test_resolve_viewer_returns_a_member(db_session: AsyncSession, test_settings: Settings) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    db_session.add(user)
    await db_session.commit()

    viewer = await resolve_viewer(db_session, new_session("member", user_id=user.id), test_settings)

    assert viewer is not None
    assert viewer.user_id == user.id


async def test_resolve_viewer_returns_an_active_guest(db_session: AsyncSession, test_settings: Settings) -> None:
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(hours=1))
    db_session.add(guest)
    await db_session.commit()

    viewer = await resolve_viewer(db_session, new_session("guest", guest_id=guest.id), test_settings)

    assert viewer is not None
    assert viewer.guest_id == guest.id


async def test_resolve_viewer_rejects_an_expired_guest(db_session: AsyncSession, test_settings: Settings) -> None:
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) - timedelta(minutes=1))
    db_session.add(guest)
    await db_session.commit()

    assert await resolve_viewer(db_session, new_session("guest", guest_id=guest.id), test_settings) is None


async def test_resolve_viewer_rejects_an_inactive_member(db_session: AsyncSession, test_settings: Settings) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused", is_active=False)
    db_session.add(user)
    await db_session.commit()

    assert await resolve_viewer(db_session, new_session("member", user_id=user.id), test_settings) is None


async def test_resolve_viewer_extends_an_expiring_guest(db_session: AsyncSession, test_settings: Settings) -> None:
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(seconds=10))
    db_session.add(guest)
    await db_session.commit()

    await resolve_viewer(db_session, new_session("guest", guest_id=guest.id), test_settings)
    await db_session.refresh(guest)

    assert guest.expires_at is not None
    assert guest.expires_at > datetime.now(UTC) + timedelta(seconds=test_settings.guest_session_ttl_seconds // 2)
