import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
import time_machine
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.domain.lobby.exceptions import NotJoinableError
from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.user import User
from app.realtime.events import LobbyChanged
from app.services import guest as guest_service
from app.services import lobby_membership
from app.services.guest import GuestClaimError, claim_guest, claim_guest_for_session
from app.services.identity import Viewer
from app.services.lobby_unit import LobbyUnit
from app.services.recommendations import PoolConfig
from app.services.viewer_session import guest_is_active
from tests.conftest import _database_url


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

    claimed, outcomes = await claim_guest(db_session, guest.id, user, pool_config=PoolConfig())
    unit = LobbyUnit(db_session, publisher)
    for outcome in outcomes:
        unit.record(outcome)
    await unit.commit_and_publish()

    assert claimed is not None
    assert len(published) == 1
    assert published[0].lobby_id == lobby.id
    assert published[0].reason == "guest_claim"
    claimed_again, again_outcomes = await claim_guest(db_session, guest.id, user, pool_config=PoolConfig())
    assert claimed_again is None
    assert again_outcomes == []
    assert len(published) == 1


async def test_claim_guest_retries_when_seen_log_changes_before_guest_lock(
    db_session: AsyncSession,
    test_database: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(hours=1))
    movie = Movie(tmdb_id=910001, title="Seen", media_type="movie")
    db_session.add_all([user, guest, movie])
    await db_session.commit()
    real_lock_movies = guest_service.locks.lock_movies
    calls = 0

    async def racing_lock_movies(db: AsyncSession, movie_ids: object) -> list[int]:
        nonlocal calls
        calls += 1
        if calls == 1:
            with psycopg.connect(_database_url(test_database)) as connection:
                connection.execute(
                    "INSERT INTO guest_seen_entries (guest_id, movie_id) VALUES (%s, %s)",
                    (guest.id, movie.id),
                )
                connection.commit()
        return await real_lock_movies(db, movie_ids)

    monkeypatch.setattr(guest_service.locks, "lock_movies", racing_lock_movies)

    claimed, _outcomes = await claim_guest(db_session, guest.id, user, pool_config=PoolConfig())
    await db_session.commit()

    entry = await db_session.scalar(select(PersonalEntry).where(PersonalEntry.user_id == user.id))
    assert claimed is not None
    assert calls >= 2
    assert entry is not None
    assert (entry.movie_id, entry.status, entry.score) == (movie.id, "seen", None)


async def test_claim_guest_fails_after_exhausting_seen_log_retries(
    db_session: AsyncSession,
    test_database: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(hours=1))
    movies = [Movie(tmdb_id=911000 + index, title=f"Seen {index}", media_type="movie") for index in range(5)]
    db_session.add_all([user, guest, *movies])
    await db_session.commit()
    guest_id = guest.id
    real_lock_movies = guest_service.locks.lock_movies
    calls = 0

    async def racing_lock_movies(db: AsyncSession, movie_ids: object) -> list[int]:
        nonlocal calls
        with psycopg.connect(_database_url(test_database)) as connection:
            connection.execute(
                "INSERT INTO guest_seen_entries (guest_id, movie_id) VALUES (%s, %s)",
                (guest_id, movies[calls].id),
            )
            connection.commit()
        calls += 1
        return await real_lock_movies(db, movie_ids)

    monkeypatch.setattr(guest_service.locks, "lock_movies", racing_lock_movies)

    with pytest.raises(GuestClaimError):
        await claim_guest(db_session, guest_id, user, pool_config=PoolConfig())

    assert calls == 5
    await db_session.rollback()
    stored_guest = await db_session.get(Guest, guest_id)
    assert stored_guest is not None
    assert stored_guest.claimed_by_user_id is None
    entries = list(await db_session.scalars(select(PersonalEntry)))
    assert entries == []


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

    claimed, outcomes = await claim_guest(db_session, guest.id, user, pool_config=PoolConfig())
    unit = LobbyUnit(db_session, publisher)
    for outcome in outcomes:
        unit.record(outcome)
    await unit.commit_and_publish()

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
    await claim_guest(db_session, guest.id, host, pool_config=PoolConfig())

    with pytest.raises(NotJoinableError):
        await lobby_membership.join_lobby(db_session, lobby.id, viewer, pool_config=PoolConfig())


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
    claimed, outcomes = await claim_guest(db_session, guest.id, user, pool_config=PoolConfig())

    assert claimed is not None
    assert claimed.claimed_by_user_id == user.id
    assert claimed.expires_at is not None
    assert claimed.expires_at <= datetime.now(UTC)
    assert outcomes == []


async def test_claim_guest_flushes_without_committing(db_session: AsyncSession) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(hours=1))
    db_session.add_all([user, guest])
    await db_session.commit()
    guest_id = guest.id

    claimed, outcomes = await claim_guest(db_session, guest_id, user, pool_config=PoolConfig())
    assert claimed is not None
    assert outcomes == []
    await db_session.rollback()

    refreshed = await db_session.get(Guest, guest_id)
    assert refreshed is not None
    await db_session.refresh(refreshed)
    assert refreshed.claimed_by_user_id is None


async def test_failed_claim_rolls_back_the_seat(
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

    async def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("save failed")

    monkeypatch.setattr("app.services.guest.lobby_store.save_game", fail)

    with pytest.raises(RuntimeError):
        await claim_guest(db_session, guest_id, user, pool_config=PoolConfig())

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
    claimed, outcomes = await claim_guest(db_session, guest.id, user, pool_config=PoolConfig())

    assert claimed is None
    assert outcomes == []
    refreshed = await db_session.get(Guest, guest.id)
    seat = await db_session.get(LobbyParticipant, participant.id)
    assert refreshed is not None
    assert seat is not None
    assert refreshed.claimed_by_user_id is None
    assert seat.guest_id == guest.id
    assert seat.user_id is None


async def test_guest_expiring_exactly_now_cannot_be_claimed(
    db_session: AsyncSession,
) -> None:
    frozen = datetime.now(UTC)
    with time_machine.travel(frozen, tick=False):
        user = User(username="alice", email="alice@example.com", password_hash="unused")
        guest = Guest(display_name="Riley", expires_at=frozen)
        db_session.add_all([user, guest])
        await db_session.commit()

        claimed, outcomes = await claim_guest(db_session, guest.id, user, pool_config=PoolConfig())

    assert claimed is None
    assert outcomes == []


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
        claim = asyncio.create_task(claim_guest(db_session, guest.id, user, pool_config=PoolConfig()))
        await asyncio.sleep(0.2)
        assert not claim.done()
        with time_machine.travel(expires_at + timedelta(minutes=1), tick=False):
            await other.rollback()
            claimed, outcomes = await claim

    assert claimed is None
    assert outcomes == []
    refreshed = await db_session.get(Guest, guest.id)
    assert refreshed is not None
    assert refreshed.claimed_by_user_id is None


async def test_claimed_guest_stays_inactive_after_user_deletion(db_session: AsyncSession) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(hours=1))
    db_session.add_all([user, guest])
    await db_session.commit()

    claimed, outcomes = await claim_guest(db_session, guest.id, user, pool_config=PoolConfig())
    assert claimed is not None
    assert outcomes == []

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
        await claim_guest_for_session(db_session, uuid4(), user, pool_config=PoolConfig())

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
        await claim_guest_for_session(db_session, uuid4(), user, pool_config=PoolConfig())

    assert exc_info.value.code == "guest_claim_failed"
