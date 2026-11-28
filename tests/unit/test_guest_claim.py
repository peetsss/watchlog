from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby.exceptions import NotJoinableError
from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyParticipant
from app.models.user import User
from app.realtime.events import LobbyChanged
from app.services import lobby as lobby_service
from app.services.guest import claim_guest
from app.services.identity import Viewer
from app.services.viewer_session import guest_is_active


async def test_claim_guest_publishes_the_room_change(db_session: AsyncSession) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(hours=1))
    db_session.add_all([user, guest])
    await db_session.flush()
    lobby = Lobby(type="open", status="ready", pool=[], finalists=[], version=0)
    db_session.add(lobby)
    await db_session.flush()
    participant = LobbyParticipant(lobby_id=lobby.id, guest_id=guest.id, display_name=guest.display_name)
    db_session.add(participant)
    await db_session.flush()
    lobby.host_participant_id = participant.id
    await db_session.commit()
    published: list[LobbyChanged] = []

    async def publisher(event: LobbyChanged) -> None:
        published.append(event)

    db_session.info["lobby_publisher"] = publisher

    claimed = await claim_guest(db_session, guest.id, user)

    assert claimed is not None
    assert len(published) == 1
    assert published[0].lobby_id == lobby.id
    assert published[0].reason == "guest_claim"
    assert await claim_guest(db_session, guest.id, user) is None
    assert len(published) == 1


async def test_claim_guest_converts_every_seat(db_session: AsyncSession) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(hours=1))
    db_session.add_all([user, guest])
    await db_session.flush()
    lobbies = [Lobby(type="open", status="ready", pool=[], finalists=[], version=0) for _ in range(2)]
    db_session.add_all(lobbies)
    await db_session.flush()
    seats = [
        LobbyParticipant(lobby_id=lobby.id, guest_id=guest.id, display_name=guest.display_name) for lobby in lobbies
    ]
    db_session.add_all(seats)
    await db_session.flush()
    for lobby, seat in zip(lobbies, seats, strict=True):
        lobby.host_participant_id = seat.id
    await db_session.commit()
    published: list[LobbyChanged] = []

    async def publisher(event: LobbyChanged) -> None:
        published.append(event)

    db_session.info["lobby_publisher"] = publisher

    claimed = await claim_guest(db_session, guest.id, user)

    assert claimed is not None
    assert len(published) == 2
    for seat in seats:
        await db_session.refresh(seat)
        assert seat.user_id == user.id
        assert seat.guest_id is None


async def test_claimed_guest_cannot_join_another_room(db_session: AsyncSession) -> None:
    host = User(username="alice", email="alice@example.com", password_hash="unused")
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(hours=1))
    db_session.add_all([host, guest])
    await db_session.flush()
    lobby = Lobby(type="open", status="ready", pool=[], finalists=[], version=0)
    db_session.add(lobby)
    await db_session.flush()
    seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    db_session.add(seat)
    await db_session.flush()
    lobby.host_participant_id = seat.id
    await db_session.commit()
    await claim_guest(db_session, guest.id, host)

    with pytest.raises(NotJoinableError):
        await lobby_service.join_lobby(db_session, lobby.id, Viewer.for_guest(guest))


async def test_claim_guest_skips_a_participant_that_left(db_session: AsyncSession) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(hours=1))
    db_session.add_all([user, guest])
    await db_session.flush()
    lobby = Lobby(type="open", status="ready", pool=[], finalists=[], version=0)
    db_session.add(lobby)
    await db_session.flush()
    participant = LobbyParticipant(lobby_id=lobby.id, guest_id=guest.id, display_name=guest.display_name)
    db_session.add(participant)
    await db_session.flush()
    lobby.host_participant_id = participant.id
    await db_session.commit()
    await db_session.delete(participant)
    await db_session.commit()
    published: list[LobbyChanged] = []

    async def publisher(event: LobbyChanged) -> None:
        published.append(event)

    db_session.info["lobby_publisher"] = publisher

    claimed = await claim_guest(db_session, guest.id, user)

    assert claimed is not None
    assert claimed.claimed_by_user_id == user.id
    assert claimed.expires_at is not None
    assert guest_is_active(claimed) is False
    assert published == []


async def test_expired_guest_cannot_be_claimed(db_session: AsyncSession) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) - timedelta(minutes=1))
    db_session.add_all([user, guest])
    await db_session.commit()

    claimed = await claim_guest(db_session, guest.id, user)

    assert claimed is None
    refreshed = await db_session.get(Guest, guest.id)
    assert refreshed is not None
    assert refreshed.claimed_by_user_id is None


async def test_claimed_guest_stays_inactive_after_user_deletion(db_session: AsyncSession) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(hours=1))
    db_session.add_all([user, guest])
    await db_session.commit()

    claimed = await claim_guest(db_session, guest.id, user)
    assert claimed is not None

    claimed.claimed_by_user_id = None
    await db_session.flush()

    assert guest_is_active(claimed) is False
