import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import time_machine
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.lobby.exceptions import NotJoinableError
from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyParticipant
from app.models.user import User
from app.realtime.events import LobbyChanged
from app.services import lobby as lobby_service
from app.services.guest import GuestClaimError, claim_guest, claim_guest_for_session
from app.services.identity import Viewer
from app.services.lobby_events import flush_pending_events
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
    await db_session.commit()
    await flush_pending_events(db_session)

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
    await db_session.commit()
    await flush_pending_events(db_session)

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
    viewer = Viewer.for_guest(guest)
    await claim_guest(db_session, guest.id, host)

    with pytest.raises(NotJoinableError):
        await lobby_service.join_lobby(db_session, lobby.id, viewer)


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
    assert claimed.expires_at <= datetime.now(UTC)
    assert published == []


async def test_claim_guest_flushes_without_committing(db_session: AsyncSession) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(hours=1))
    db_session.add_all([user, guest])
    await db_session.commit()
    guest_id = guest.id

    claimed = await claim_guest(db_session, guest_id, user)
    assert claimed is not None
    await db_session.rollback()

    refreshed = await db_session.get(Guest, guest_id)
    assert refreshed is not None
    await db_session.refresh(refreshed)
    assert refreshed.claimed_by_user_id is None


async def test_failed_claim_rolls_back_seat_and_events(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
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
    guest_id = guest.id
    participant_id = participant.id
    published: list[object] = []

    async def publisher(event: object) -> None:
        published.append(event)

    async def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("save failed")

    db_session.info["lobby_publisher"] = publisher
    monkeypatch.setattr("app.services.guest.lobby_store.save_game", fail)

    with pytest.raises(RuntimeError):
        await claim_guest(db_session, guest_id, user)

    await db_session.rollback()
    seat = await db_session.get(LobbyParticipant, participant_id)
    guest_row = await db_session.get(Guest, guest_id)
    assert seat is not None
    assert guest_row is not None
    await db_session.refresh(seat)
    await db_session.refresh(guest_row)
    assert seat.guest_id == guest_id
    assert seat.user_id is None
    assert guest_row.claimed_by_user_id is None
    assert published == []


async def test_expired_guest_cannot_be_claimed(db_session: AsyncSession) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) - timedelta(minutes=1))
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
    published: list[object] = []

    async def publisher(event: object) -> None:
        published.append(event)

    db_session.info["lobby_publisher"] = publisher

    claimed = await claim_guest(db_session, guest.id, user)

    assert claimed is None
    refreshed = await db_session.get(Guest, guest.id)
    seat = await db_session.get(LobbyParticipant, participant.id)
    assert refreshed is not None
    assert seat is not None
    assert refreshed.claimed_by_user_id is None
    assert seat.guest_id == guest.id
    assert seat.user_id is None
    assert published == []


async def test_guest_expiring_exactly_now_cannot_be_claimed(
    db_session: AsyncSession,
) -> None:
    frozen = datetime.now(UTC)
    with time_machine.travel(frozen, tick=False):
        user = User(username="alice", email="alice@example.com", password_hash="unused")
        guest = Guest(display_name="Riley", expires_at=frozen)
        db_session.add_all([user, guest])
        await db_session.commit()

        claimed = await claim_guest(db_session, guest.id, user)

    assert claimed is None


async def test_guest_expiring_while_waiting_for_the_lock_cannot_be_claimed(
    db_session: AsyncSession,
) -> None:
    expires_at = datetime.now(UTC) + timedelta(minutes=1)
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    guest = Guest(display_name="Riley", expires_at=expires_at)
    db_session.add_all([user, guest])
    await db_session.commit()

    sessionmaker = async_sessionmaker(db_session.bind, expire_on_commit=False)
    async with sessionmaker() as other:
        await other.execute(select(Guest).where(Guest.id == guest.id).with_for_update())
        claim = asyncio.create_task(claim_guest(db_session, guest.id, user))
        await asyncio.sleep(0.2)
        assert not claim.done()
        with time_machine.travel(expires_at + timedelta(minutes=1), tick=False):
            await other.rollback()
            claimed = await claim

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


async def test_claim_guest_for_session_maps_failure(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    db_session.add(user)
    await db_session.flush()

    async def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("claim failed")

    monkeypatch.setattr("app.services.guest.claim_guest", fail)

    with pytest.raises(GuestClaimError) as exc_info:
        await claim_guest_for_session(db_session, uuid4(), user)

    assert exc_info.value.code == "guest_claim_failed"
    assert exc_info.value.status_code == 503


async def test_claim_guest_for_session_survives_a_rollback_during_claim(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    db_session.add(user)
    await db_session.flush()

    async def fail(db: AsyncSession, guest_id: object, user: object) -> None:
        await db.rollback()
        raise RuntimeError("flush failed")

    monkeypatch.setattr("app.services.guest.claim_guest", fail)

    with pytest.raises(GuestClaimError) as exc_info:
        await claim_guest_for_session(db_session, uuid4(), user)

    assert exc_info.value.code == "guest_claim_failed"
