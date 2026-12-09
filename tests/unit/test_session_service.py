from datetime import timedelta

from app.core.config import Settings
from app.core.sessions import MemorySessionStore
from app.services.session_service import SessionService


async def test_issue_load_and_rotate(test_settings: Settings) -> None:
    store = MemorySessionStore()
    service = SessionService(store, test_settings)

    session_id, data = await service.issue("member", user_id=7, session_epoch=3)

    assert await service.load(session_id) == data
    new_id = await service.rotate_or_create(session_id, data)
    assert new_id != session_id
    assert await service.load(session_id) is None
    assert await service.load(new_id) == data


async def test_refresh_slides_the_timestamp(test_settings: Settings) -> None:
    store = MemorySessionStore()
    service = SessionService(store, test_settings)
    session_id, data = await service.issue("member", user_id=7, session_epoch=3)
    later = data.last_seen + timedelta(seconds=test_settings.session_touch_interval_seconds + 1)

    refreshed = await service.refresh(session_id, data, now=later)

    assert refreshed is not None
    assert refreshed.refreshed is True
    assert refreshed.data.last_seen == later
    assert await service.load(session_id) == refreshed.data


async def test_revoke_user_removes_sessions(test_settings: Settings) -> None:
    store = MemorySessionStore()
    service = SessionService(store, test_settings)
    session_id, _ = await service.issue("member", user_id=7, session_epoch=3)

    await service.revoke_user(7)

    assert await service.load(session_id) is None
