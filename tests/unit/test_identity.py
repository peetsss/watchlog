from datetime import UTC, datetime, timedelta

import pytest

from app.models.guest import Guest
from app.models.user import User
from app.services.identity import Viewer


def test_viewer_rejects_an_inactive_member() -> None:
    with pytest.raises(ValueError, match="inactive member"):
        Viewer.for_user(User(username="alice", password_hash="unused", is_active=False))


def test_viewer_rejects_a_claimed_guest() -> None:
    guest = Guest(display_name="Riley", claimed_by_user_id=1)

    with pytest.raises(ValueError, match="claimed guest"):
        Viewer.for_guest(guest)


def test_viewer_rejects_an_expired_guest() -> None:
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) - timedelta(minutes=1))

    with pytest.raises(ValueError, match="expired guest"):
        Viewer.for_guest(guest)


def test_viewer_accepts_an_active_guest() -> None:
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(hours=1))

    assert Viewer.for_guest(guest).display_name == "Riley"
