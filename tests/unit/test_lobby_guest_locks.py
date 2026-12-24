from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.domain.lobby import rules
from app.domain.lobby.exceptions import NotJoinableError
from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.user import User
from app.realtime.events import LobbyRestarted
from app.services import lobby_projection, locks
from app.services.guest import claim_guest
from app.services.identity import Viewer
from app.services.lobby_actions import perform_action
from app.services.lobby_lifecycle import create_lobby, restart_lobby
from app.services.lobby_unit import LobbyUnit
from app.services.recommendations import PoolConfig
from app.services.viewer_session import lock_active_guest


def _guest(name: str, *, expires_in: timedelta = timedelta(hours=1)) -> Guest:
    return Guest(display_name=name, expires_at=datetime.now(UTC) + expires_in)


async def test_create_lobby_accepts_an_active_guest_host(db_session: AsyncSession) -> None:
    guest = _guest("Riley")
    db_session.add(guest)
    await db_session.commit()

    lobby = await create_lobby(db_session, Viewer.for_guest(guest), pool_config=PoolConfig())

    assert lobby.type == "open"
    seats = list(await db_session.scalars(select(LobbyParticipant).where(LobbyParticipant.lobby_id == lobby.id)))
    assert len(seats) == 1
    assert seats[0].guest_id == guest.id


async def test_create_lobby_rejects_a_claimed_guest_host(db_session: AsyncSession) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    guest = _guest("Riley")
    db_session.add_all([user, guest])
    await db_session.flush()
    viewer = Viewer.for_guest(guest)
    guest.claimed_by_user_id = user.id
    await db_session.commit()

    with pytest.raises(NotJoinableError):
        await create_lobby(db_session, viewer, pool_config=PoolConfig())


async def test_create_lobby_rejects_an_expired_guest_host(db_session: AsyncSession) -> None:
    guest = _guest("Riley")
    db_session.add(guest)
    await db_session.flush()
    viewer = Viewer.for_guest(guest)
    guest.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.commit()

    with pytest.raises(NotJoinableError):
        await create_lobby(db_session, viewer, pool_config=PoolConfig())


async def test_create_lobby_rejects_an_inactive_guest_override(db_session: AsyncSession) -> None:
    host = User(username="alice", email="alice@example.com", password_hash="unused")
    guest = _guest("Riley")
    db_session.add_all([host, guest])
    await db_session.flush()
    viewer = Viewer.for_guest(guest)
    guest.claimed_by_user_id = host.id
    await db_session.commit()
    lobbies_before = await db_session.scalar(select(func.count()).select_from(Lobby))

    with pytest.raises(NotJoinableError):
        await create_lobby(
            db_session,
            Viewer.for_user(host),
            participants_override=(viewer,),
            pool_config=PoolConfig(),
        )

    assert await db_session.scalar(select(func.count()).select_from(Lobby)) == lobbies_before


async def test_restart_open_lobby_copies_only_active_guests(db_session: AsyncSession) -> None:
    host = _guest("Host")
    active = _guest("Active")
    expired = _guest("Expired", expires_in=timedelta(minutes=-1))
    db_session.add_all([host, active, expired])
    await db_session.flush()
    lobby = Lobby(type="open", status="finished", pool=[], finalists=[], version=2)
    db_session.add(lobby)
    await db_session.flush()
    seats = [
        LobbyParticipant(lobby_id=lobby.id, guest_id=guest.id, display_name=guest.display_name)
        for guest in (host, active, expired)
    ]
    db_session.add_all(seats)
    await db_session.flush()
    lobby.host_participant_id = seats[0].id
    await db_session.commit()
    published: list[object] = []

    async def publisher(event: object) -> None:
        published.append(event)

    outcome = await restart_lobby(db_session, lobby.id, Viewer.for_guest(host), pool_config=PoolConfig())
    new_lobby = outcome.lobby
    unit = LobbyUnit(db_session, publisher)
    unit.record(outcome)
    await unit.commit_and_publish()

    new_seats = list(
        await db_session.scalars(select(LobbyParticipant).where(LobbyParticipant.lobby_id == new_lobby.id))
    )
    assert new_lobby.type == "open"
    assert {seat.display_name for seat in new_seats} == {"Host", "Active"}
    host_seat = next(seat for seat in new_seats if seat.display_name == "Host")
    assert new_lobby.host_participant_id == host_seat.id
    assert len(published) == 1
    assert isinstance(published[0], LobbyRestarted)
    assert published[0].lobby_id == lobby.id
    assert published[0].new_lobby_id == new_lobby.id


async def test_restart_publishes_after_the_successor_is_committed(db_session: AsyncSession) -> None:
    host = User(username="host", password_hash="unused")
    db_session.add(host)
    await db_session.flush()
    lobby = Lobby(type="open", status="finished", pool=[], finalists=[], version=0)
    db_session.add(lobby)
    await db_session.flush()
    seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    db_session.add(seat)
    await db_session.flush()
    lobby.host_participant_id = seat.id
    await db_session.commit()
    committed: list[bool] = []

    async def publisher(event: object) -> None:
        assert isinstance(event, LobbyRestarted)
        committed.append(await db_session.get(Lobby, event.new_lobby_id) is not None)

    outcome = await restart_lobby(db_session, lobby.id, Viewer.for_user(host), pool_config=PoolConfig())
    unit = LobbyUnit(db_session, publisher)
    unit.record(outcome)
    await unit.commit_and_publish()

    assert committed == [True]


async def test_restart_open_lobby_excludes_inactive_members(db_session: AsyncSession) -> None:
    host = User(username="host", password_hash="unused")
    inactive = User(username="inactive", password_hash="unused", is_active=False)
    db_session.add_all([host, inactive])
    await db_session.flush()
    lobby = Lobby(type="open", status="finished", pool=[], finalists=[], version=0)
    db_session.add(lobby)
    await db_session.flush()
    seats = [
        LobbyParticipant(lobby_id=lobby.id, user_id=user.id, display_name=user.username) for user in (host, inactive)
    ]
    db_session.add_all(seats)
    await db_session.flush()
    lobby.host_participant_id = seats[0].id
    await db_session.commit()

    outcome = await restart_lobby(db_session, lobby.id, Viewer.for_user(host), pool_config=PoolConfig())
    new_lobby = outcome.lobby

    new_seats = list(
        await db_session.scalars(select(LobbyParticipant).where(LobbyParticipant.lobby_id == new_lobby.id))
    )
    assert [seat.user_id for seat in new_seats] == [host.id]


async def test_lock_active_guest_refreshes_a_stale_identity_map(db_session: AsyncSession) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    guest = _guest("Riley")
    db_session.add_all([user, guest])
    await db_session.commit()
    loaded = await db_session.get(Guest, guest.id)
    assert loaded is not None
    assert loaded.claimed_by_user_id is None

    sessionmaker = async_sessionmaker(db_session.bind, expire_on_commit=False)
    async with sessionmaker() as other:
        await claim_guest(other, guest.id, user, pool_config=PoolConfig())
        await other.commit()

    assert await lock_active_guest(db_session, guest.id) is None


async def test_expired_guest_cannot_act(db_session: AsyncSession) -> None:
    host = User(username="host", password_hash="unused")
    guest = _guest("Riley")
    db_session.add_all([host, guest])
    await db_session.flush()
    lobby = Lobby(type="open", status="ready", pool=[], finalists=[], version=0)
    db_session.add(lobby)
    await db_session.flush()
    seats = [
        LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username),
        LobbyParticipant(lobby_id=lobby.id, guest_id=guest.id, display_name=guest.display_name),
    ]
    db_session.add_all(seats)
    await db_session.flush()
    lobby.host_participant_id = seats[0].id
    viewer = Viewer.for_guest(guest)
    guest.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.commit()

    with pytest.raises(NotJoinableError):
        await perform_action(db_session, lobby.id, viewer, "ready", {})


async def test_claimed_guest_cannot_act(db_session: AsyncSession) -> None:
    host = User(username="host", password_hash="unused")
    guest = _guest("Riley")
    db_session.add_all([host, guest])
    await db_session.flush()
    lobby = Lobby(type="open", status="ready", pool=[], finalists=[], version=0)
    db_session.add(lobby)
    await db_session.flush()
    seats = [
        LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username),
        LobbyParticipant(lobby_id=lobby.id, guest_id=guest.id, display_name=guest.display_name),
    ]
    db_session.add_all(seats)
    await db_session.flush()
    lobby.host_participant_id = seats[0].id
    viewer = Viewer.for_guest(guest)
    guest.claimed_by_user_id = host.id
    await db_session.commit()

    with pytest.raises(NotJoinableError):
        await perform_action(db_session, lobby.id, viewer, "ready", {})


async def test_expired_guest_cannot_leave(db_session: AsyncSession, test_settings: Settings) -> None:
    host = User(username="host", password_hash="unused")
    guest = _guest("Riley")
    db_session.add_all([host, guest])
    await db_session.flush()
    lobby = Lobby(type="open", status="ready", pool=[], finalists=[], version=0)
    db_session.add(lobby)
    await db_session.flush()
    seats = [
        LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username),
        LobbyParticipant(lobby_id=lobby.id, guest_id=guest.id, display_name=guest.display_name),
    ]
    db_session.add_all(seats)
    await db_session.flush()
    lobby.host_participant_id = seats[0].id
    viewer = Viewer.for_guest(guest)
    guest.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.commit()

    with pytest.raises(NotJoinableError):
        await perform_action(db_session, lobby.id, viewer, "leave", {}, settings=test_settings)


async def test_expired_guest_cannot_restart(db_session: AsyncSession) -> None:
    guest = _guest("Riley")
    db_session.add(guest)
    await db_session.flush()
    lobby = Lobby(type="open", status="finished", pool=[], finalists=[], version=0)
    db_session.add(lobby)
    await db_session.flush()
    seat = LobbyParticipant(lobby_id=lobby.id, guest_id=guest.id, display_name=guest.display_name)
    db_session.add(seat)
    await db_session.flush()
    lobby.host_participant_id = seat.id
    viewer = Viewer.for_guest(guest)
    guest.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.commit()

    with pytest.raises(NotJoinableError):
        await restart_lobby(db_session, lobby.id, viewer, pool_config=PoolConfig())


async def test_expired_guest_is_rejected_before_a_missing_lobby(db_session: AsyncSession) -> None:
    guest = _guest("Riley")
    db_session.add(guest)
    await db_session.flush()
    viewer = Viewer.for_guest(guest)
    guest.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    await db_session.commit()

    with pytest.raises(NotJoinableError):
        await perform_action(db_session, uuid4(), viewer, "ready", {})


async def test_vote_reloads_participants_claimed_after_pre_authorization(
    db_session: AsyncSession,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host = User(username="host", password_hash="unused")
    alice = User(username="alice", email="alice@example.com", password_hash="unused")
    guest = _guest("Riley")
    movie = Movie(tmdb_id=941001, title="Current", media_type="movie")
    db_session.add_all([host, alice, guest, movie])
    await db_session.flush()
    lobby = Lobby(
        type="open",
        status="playing",
        pool=[movie.id],
        pool_index=0,
        finalists=[],
        version=0,
        use_group_taste=False,
        use_member_taste=True,
    )
    db_session.add(lobby)
    await db_session.flush()
    host_seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    guest_seat = LobbyParticipant(lobby_id=lobby.id, guest_id=guest.id, display_name=guest.display_name)
    db_session.add_all([host_seat, guest_seat])
    await db_session.flush()
    lobby.host_participant_id = host_seat.id
    await db_session.commit()
    lobby_id, movie_id, guest_id, alice_id = lobby.id, movie.id, guest.id, alice.id
    sessionmaker = async_sessionmaker(db_session.bind, expire_on_commit=False)
    original_lock_movies = locks.lock_movies
    triggered = False

    async def racing_lock_movies(db: AsyncSession, movie_ids: Collection[int]) -> list[int]:
        nonlocal triggered
        if not triggered:
            triggered = True
            async with sessionmaker() as other:
                alice_row = await other.get(User, alice_id)
                assert alice_row is not None
                await claim_guest(other, guest_id, alice_row, pool_config=PoolConfig())
                await other.commit()
        return await original_lock_movies(db, movie_ids)

    monkeypatch.setattr(locks, "lock_movies", racing_lock_movies)

    await perform_action(
        db_session,
        lobby_id,
        Viewer.for_user(host),
        "vote",
        {"movie_id": movie_id, "choice": rules.INTERESTED},
    )

    state = await lobby_projection.get_state(db_session, lobby_id, Viewer.for_user(host), test_settings)
    players = {player.name: player for player in state.players}
    assert set(players) == {"host", "alice"}
    assert players["alice"].is_guest is False
