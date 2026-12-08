from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.sessions import MemorySessionStore, SessionData, new_session
from app.models.guest import Guest
from app.models.user import User
from app.services.identity import Viewer
from app.services.viewer_session import guest_is_active, refresh_session, resolve_viewer, viewer_region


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


async def test_refresh_session_bumps_last_seen_after_the_touch_interval(test_settings: Settings) -> None:
    store = MemorySessionStore()
    stale = new_session("member", user_id=1, session_epoch=1).model_copy(
        update={"last_seen": datetime.now(UTC) - timedelta(seconds=test_settings.session_touch_interval_seconds + 1)}
    )
    session_id = await store.create(stale, ttl=60)

    result = await refresh_session(store, session_id, stale, test_settings)

    assert result is not None
    assert result.refreshed is True
    assert result.data.last_seen > stale.last_seen
    stored = await store.get(session_id)
    assert stored is not None
    assert stored.last_seen == result.data.last_seen


async def test_refresh_session_keeps_a_recent_last_seen(test_settings: Settings) -> None:
    store = MemorySessionStore()
    recent = new_session("member", user_id=1, session_epoch=1)
    session_id = await store.create(recent, ttl=60)

    result = await refresh_session(store, session_id, recent, test_settings)

    assert result is not None
    assert result.refreshed is False
    assert result.data.last_seen == recent.last_seen


async def test_refresh_session_touch_extends_the_ttl(test_settings: Settings) -> None:
    now = [1000.0]
    store = MemorySessionStore(clock=lambda: now[0])
    recent = new_session("member", user_id=1, session_epoch=1)
    session_id = await store.create(recent, 1)

    await refresh_session(store, session_id, recent, test_settings)
    now[0] += 2

    assert await store.get(session_id) is not None


async def test_refresh_session_returns_none_for_a_missing_session(test_settings: Settings) -> None:
    store = MemorySessionStore()
    stale = new_session("member", user_id=1, session_epoch=1).model_copy(
        update={"last_seen": datetime.now(UTC) - timedelta(seconds=test_settings.session_touch_interval_seconds + 1)}
    )

    assert await refresh_session(store, "missing", stale, test_settings) is None


async def test_refresh_session_does_not_recreate_a_rotated_session(test_settings: Settings) -> None:
    store = MemorySessionStore()
    stale = new_session("member", user_id=1, session_epoch=1).model_copy(
        update={"last_seen": datetime.now(UTC) - timedelta(seconds=test_settings.session_touch_interval_seconds + 1)}
    )
    old_session_id = await store.create(stale, 60)
    new_session_id = await store.rotate(old_session_id, new_session("member", user_id=1, session_epoch=1), 60)

    assert await refresh_session(store, old_session_id, stale, test_settings) is None
    assert await store.get(old_session_id) is None
    assert await store.get(new_session_id) is not None


async def test_resolve_viewer_returns_a_member(db_session: AsyncSession, test_settings: Settings) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    db_session.add(user)
    await db_session.commit()

    viewer = await resolve_viewer(
        db_session, new_session("member", user_id=user.id, session_epoch=user.session_epoch), test_settings
    )

    assert viewer is not None
    assert viewer.user_id == user.id


async def test_resolve_viewer_rejects_a_stale_session_epoch(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    db_session.add(user)
    await db_session.commit()

    stale = new_session("member", user_id=user.id, session_epoch=user.session_epoch + 1)

    assert await resolve_viewer(db_session, stale, test_settings) is None


async def test_resolve_viewer_rejects_a_session_without_an_epoch(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    db_session.add(user)
    await db_session.commit()

    payload = new_session("member", user_id=user.id, session_epoch=user.session_epoch).model_dump_json(
        exclude={"session_epoch"}
    )
    legacy = SessionData.model_validate_json(payload)

    assert legacy.session_epoch is None
    assert await resolve_viewer(db_session, legacy, test_settings) is None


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

    assert (
        await resolve_viewer(
            db_session, new_session("member", user_id=user.id, session_epoch=user.session_epoch), test_settings
        )
        is None
    )


async def test_resolve_viewer_can_skip_guest_touch(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    expires_at = datetime.now(UTC) + timedelta(seconds=10)
    guest = Guest(display_name="Riley", expires_at=expires_at)
    db_session.add(guest)
    await db_session.commit()

    viewer = await resolve_viewer(db_session, new_session("guest", guest_id=guest.id), test_settings, touch=False)
    await db_session.refresh(guest)

    assert viewer is not None
    assert guest.expires_at == expires_at


async def test_resolve_viewer_extends_an_expiring_guest(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(seconds=10))
    db_session.add(guest)
    await db_session.commit()

    await resolve_viewer(db_session, new_session("guest", guest_id=guest.id), test_settings)
    assert guest not in db_session.dirty
    await db_session.refresh(guest)

    assert guest.expires_at is not None
    assert guest.expires_at > datetime.now(UTC) + timedelta(seconds=test_settings.guest_session_ttl_seconds // 2)


async def test_resolve_viewer_does_not_commit_pending_request_writes(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(seconds=10))
    db_session.add(guest)
    await db_session.commit()
    pending = User(username="pending", email="pending@example.com", password_hash="unused")
    db_session.add(pending)
    await db_session.flush()

    await resolve_viewer(db_session, new_session("guest", guest_id=guest.id), test_settings)

    async with async_sessionmaker(db_session.bind, expire_on_commit=False)() as other:
        count = await other.scalar(select(func.count()).select_from(User).where(User.username == "pending"))
    assert count == 0
    await db_session.rollback()


async def test_resolve_viewer_survives_a_keepalive_failure(
    db_session: AsyncSession,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(seconds=10))
    db_session.add(guest)
    await db_session.commit()

    async def fail(self: object, guest: Guest, ttl_seconds: int) -> None:
        raise RuntimeError("keepalive failed")

    monkeypatch.setattr("app.services.viewer_session.GuestKeepalive.touch", fail)

    viewer = await resolve_viewer(db_session, new_session("guest", guest_id=guest.id), test_settings)

    assert viewer is not None
    assert viewer.guest_id == guest.id
