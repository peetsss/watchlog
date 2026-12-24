from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.domain.lobby import rules
from app.domain.lobby.exceptions import InvalidStateError, NotAMemberError
from app.models.group import Group, GroupMembership
from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.personal import GuestSeenEntry, PersonalEntry
from app.models.user import User
from app.services import groups, invites
from app.services.guest import claim_guest
from app.services.identity import Viewer
from app.services.lobby_actions import perform_action
from app.services.lobby_lifecycle import restart_lobby
from app.services.lobby_membership import join_lobby
from app.services.recommendations import PoolConfig
from tests.unit.lock_order import labels, record_async_locks


class UnexpectedTmdbClient:
    async def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object] | None:
        raise AssertionError("existing local movie should not call TMDB")


async def add_group_lobby(db_session: AsyncSession, status: str = "final_round") -> tuple[User, Lobby]:
    host = User(username="host", password_hash="unused")
    group = Group(name="Friday Film Club")
    db_session.add_all([host, group])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=host.id))
    lobby = Lobby(
        type="group",
        group_id=group.id,
        status=status,
        pool=[],
        finalists=[],
        version=0,
    )
    db_session.add(lobby)
    await db_session.flush()
    participant = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    db_session.add(participant)
    await db_session.flush()
    lobby.host_participant_id = participant.id
    await db_session.commit()
    return host, lobby


async def test_finalize_locks_sorted_movies_before_group_and_lobby(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host, lobby = await add_group_lobby(db_session)
    other = User(username="other", password_hash="unused")
    later = Movie(tmdb_id=8202, title="Later", media_type="movie")
    earlier = Movie(tmdb_id=8201, title="Earlier", media_type="movie")
    db_session.add_all([other, later, earlier])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=lobby.group_id, user_id=other.id))
    db_session.add(LobbyParticipant(lobby_id=lobby.id, user_id=other.id, display_name=other.username))
    lobby.finalists = [later.id, earlier.id]
    await db_session.commit()
    records = record_async_locks(db_session, monkeypatch)

    await perform_action(db_session, lobby.id, Viewer.for_user(host), "finalize", {})

    assert labels(records) == ["user", "movie", "group", "lobby"]
    assert "order by users.id" in records[0].statement
    assert list(records[0].params) == sorted(records[0].params)
    assert set(records[0].params) == {host.id, other.id}
    assert "order by movies.id" in records[1].statement
    assert "for update of movies" in records[1].statement
    assert list(records[1].params) == sorted(records[1].params)
    assert set(records[1].params) == {earlier.id, later.id}


async def test_pick_locks_movie_before_lobby(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host, lobby = await add_group_lobby(db_session, status="final_round")
    movie = Movie(tmdb_id=8213, title="Finalist", media_type="movie")
    db_session.add(movie)
    await db_session.flush()
    lobby.finalists = [movie.id]
    await db_session.commit()
    records = record_async_locks(db_session, monkeypatch)

    await perform_action(db_session, lobby.id, Viewer.for_user(host), "pick", {"movie_ids": [movie.id]})

    assert labels(records) == ["movie", "lobby"]


async def test_taste_locks_group_before_lobby(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    test_settings: Settings,
) -> None:
    host, lobby = await add_group_lobby(db_session, status="ready")
    records = record_async_locks(db_session, monkeypatch)

    await perform_action(
        db_session,
        lobby.id,
        Viewer.for_user(host),
        "taste",
        {"use_group_taste": True, "use_member_taste": True},
        settings=test_settings,
    )

    assert labels(records) == ["group", "lobby"]


async def test_non_participant_pick_and_finalize_take_no_locks(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, lobby = await add_group_lobby(db_session, status="final_round")
    outsider = User(username="outsider", password_hash="unused")
    movie = Movie(tmdb_id=8214, title="Finalist", media_type="movie")
    db_session.add_all([outsider, movie])
    await db_session.flush()
    lobby.finalists = [movie.id]
    await db_session.commit()
    records = record_async_locks(db_session, monkeypatch)

    with pytest.raises(NotAMemberError):
        await perform_action(
            db_session,
            lobby.id,
            Viewer.for_user(outsider),
            "pick",
            {"movie_ids": [movie.id]},
        )
    with pytest.raises(NotAMemberError):
        await perform_action(db_session, lobby.id, Viewer.for_user(outsider), "finalize", {})

    assert labels(records) == []


@pytest.mark.parametrize("status", ["ready", "playing"])
async def test_finalize_rejects_non_final_round_without_prelocking(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    status: str,
) -> None:
    host, lobby = await add_group_lobby(db_session, status=status)
    if status == "playing":
        later = Movie(tmdb_id=8212, title="Later", media_type="movie")
        earlier = Movie(tmdb_id=8211, title="Earlier", media_type="movie")
        db_session.add_all([later, earlier])
        await db_session.flush()
        lobby.pool = [later.id, earlier.id]
        lobby.finalists = []
        await db_session.commit()
    records = record_async_locks(db_session, monkeypatch)

    with pytest.raises(InvalidStateError):
        await perform_action(db_session, lobby.id, Viewer.for_user(host), "finalize", {})

    assert labels(records) == []


async def test_join_locks_group_before_lobby(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, lobby = await add_group_lobby(db_session, status="ready")
    joiner = User(username="joiner", password_hash="unused")
    db_session.add(joiner)
    await db_session.flush()
    db_session.add(GroupMembership(group_id=lobby.group_id, user_id=joiner.id))
    await db_session.commit()
    records = record_async_locks(db_session, monkeypatch)

    await join_lobby(db_session, lobby.id, Viewer.for_user(joiner), pool_config=PoolConfig())

    assert labels(records) == ["group", "lobby"]


async def test_leave_locks_only_the_lobby(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    test_settings: Settings,
) -> None:
    host = User(username="host", password_hash="unused")
    leaver = User(username="leaver", password_hash="unused")
    db_session.add_all([host, leaver])
    await db_session.flush()
    lobby = Lobby(type="open", status="ready", pool=[], finalists=[], version=0)
    db_session.add(lobby)
    await db_session.flush()
    host_seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    db_session.add(host_seat)
    db_session.add(LobbyParticipant(lobby_id=lobby.id, user_id=leaver.id, display_name=leaver.username))
    await db_session.flush()
    lobby.host_participant_id = host_seat.id
    await db_session.commit()
    records = record_async_locks(db_session, monkeypatch)

    await perform_action(db_session, lobby.id, Viewer.for_user(leaver), "leave", {}, settings=test_settings)

    assert labels(records) == ["lobby"]


async def test_non_participant_vote_takes_no_locks(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, lobby = await add_group_lobby(db_session, status="playing")
    outsider = User(username="outsider", password_hash="unused")
    movie = Movie(tmdb_id=8105, title="Current", media_type="movie")
    db_session.add_all([outsider, movie])
    await db_session.flush()
    lobby.pool = [movie.id]
    lobby.pool_index = 0
    await db_session.commit()
    records = record_async_locks(db_session, monkeypatch)

    with pytest.raises(NotAMemberError):
        await perform_action(
            db_session,
            lobby.id,
            Viewer.for_user(outsider),
            "vote",
            {"movie_id": movie.id, "choice": rules.WATCHED},
        )

    assert labels(records) == []


async def test_member_seen_vote_locks_user_movie_group_lobby_then_personal_entry(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host, lobby = await add_group_lobby(db_session, status="playing")
    movie = Movie(tmdb_id=8101, title="Current", media_type="movie")
    db_session.add(movie)
    await db_session.flush()
    lobby.pool = [movie.id]
    lobby.pool_index = 0
    await db_session.commit()
    records = record_async_locks(db_session, monkeypatch)

    await perform_action(
        db_session,
        lobby.id,
        Viewer.for_user(host),
        "vote",
        {"movie_id": movie.id, "choice": rules.WATCHED},
    )

    assert labels(records) == ["user", "movie", "group", "lobby", "personal"]


async def test_member_vote_locks_movie_before_group_and_lobby(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host, lobby = await add_group_lobby(db_session, status="playing")
    movie = Movie(tmdb_id=8104, title="Current", media_type="movie")
    db_session.add(movie)
    await db_session.flush()
    lobby.pool = [movie.id]
    lobby.pool_index = 0
    await db_session.commit()
    records = record_async_locks(db_session, monkeypatch)

    await perform_action(
        db_session,
        lobby.id,
        Viewer.for_user(host),
        "vote",
        {"movie_id": movie.id, "choice": rules.INTERESTED},
    )

    assert labels(records) == ["movie", "group", "lobby"]


async def test_guest_vote_locks_movie_guest_then_lobby(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    guest = Guest(display_name="Riley")
    movie = Movie(tmdb_id=8102, title="Current", media_type="movie")
    db_session.add_all([guest, movie])
    await db_session.flush()
    lobby = Lobby(type="open", status="playing", pool=[movie.id], pool_index=0, finalists=[], version=0)
    db_session.add(lobby)
    await db_session.flush()
    seat = LobbyParticipant(lobby_id=lobby.id, guest_id=guest.id, display_name=guest.display_name)
    db_session.add(seat)
    await db_session.flush()
    lobby.host_participant_id = seat.id
    await db_session.commit()
    records = record_async_locks(db_session, monkeypatch)

    await perform_action(
        db_session,
        lobby.id,
        Viewer.for_guest(guest),
        "vote",
        {"movie_id": movie.id, "choice": rules.WATCHED},
    )

    assert labels(records) == ["movie", "guest", "lobby"]


async def test_guest_claim_locks_guest_then_sorted_lobbies_then_personal_entry(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    guest = Guest(display_name="Riley")
    movie = Movie(tmdb_id=8103, title="Seen", media_type="movie")
    db_session.add_all([user, guest, movie])
    await db_session.flush()
    lobbies = [
        Lobby(id=lobby_id, type="open", status="ready", pool=[], finalists=[], version=0)
        for lobby_id in (
            UUID("00000000-0000-0000-0000-000000000002"),
            UUID("00000000-0000-0000-0000-000000000001"),
        )
    ]
    db_session.add_all(lobbies)
    await db_session.flush()
    seats = [
        LobbyParticipant(lobby_id=lobby.id, guest_id=guest.id, display_name=guest.display_name) for lobby in lobbies
    ]
    db_session.add_all(seats)
    await db_session.flush()
    for lobby, seat in zip(lobbies, seats, strict=True):
        lobby.host_participant_id = seat.id
    db_session.add(GuestSeenEntry(guest_id=guest.id, movie_id=movie.id))
    await db_session.commit()
    records = record_async_locks(db_session, monkeypatch)
    claimed, _ = await claim_guest(db_session, guest.id, user, pool_config=PoolConfig())

    assert claimed is not None
    assert labels(records) == ["user", "movie", "guest", "lobby", "personal", "guest_seen"]
    assert any("from lobbies" in record.statement and "order by lobbies.id" in record.statement for record in records)


async def test_restart_open_lobby_locks_sorted_guests_before_old_lobby(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host = User(username="host", password_hash="unused")
    later = Guest(
        id=UUID("00000000-0000-0000-0000-000000000002"),
        display_name="Later",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    earlier = Guest(
        id=UUID("00000000-0000-0000-0000-000000000001"),
        display_name="Earlier",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    old = Lobby(
        id=UUID("00000000-0000-0000-0000-000000000010"),
        type="open",
        status="finished",
        pool=[],
        finalists=[],
        version=0,
    )
    db_session.add_all([host, later, earlier, old])
    await db_session.flush()
    seats = [
        LobbyParticipant(lobby_id=old.id, user_id=host.id, display_name=host.username),
        LobbyParticipant(lobby_id=old.id, guest_id=later.id, display_name=later.display_name),
        LobbyParticipant(lobby_id=old.id, guest_id=earlier.id, display_name=earlier.display_name),
    ]
    db_session.add_all(seats)
    await db_session.flush()
    old.host_participant_id = seats[0].id
    await db_session.commit()
    records = record_async_locks(db_session, monkeypatch)

    await restart_lobby(db_session, old.id, Viewer.for_user(host), pool_config=PoolConfig())

    assert labels(records) == ["guest", "guest", "lobby"]
    guest_locks = [record for record in records if record.label == "guest"]
    guest_ids = [next(value for value in record.params if isinstance(value, UUID)) for record in guest_locks]
    assert guest_ids == [earlier.id, later.id]


async def test_group_start_locks_group_before_lobby(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    test_settings: Settings,
) -> None:
    host, lobby = await add_group_lobby(db_session, status="ready")
    records = record_async_locks(db_session, monkeypatch)

    await perform_action(db_session, lobby.id, Viewer.for_user(host), "start", {}, settings=test_settings)

    assert labels(records) == ["group", "lobby"]


async def test_group_leave_locks_group_before_sorted_lobbies(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group = Group(name="Friday Film Club")
    host = User(username="host", password_hash="unused")
    member = User(username="member", password_hash="unused")
    db_session.add_all([group, host, member])
    await db_session.flush()
    db_session.add_all(
        [
            GroupMembership(group_id=group.id, user_id=host.id),
            GroupMembership(group_id=group.id, user_id=member.id),
        ]
    )
    lobby = Lobby(type="group", group_id=group.id, status="ready", pool=[], finalists=[], version=0)
    db_session.add(lobby)
    await db_session.flush()
    host_seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    member_seat = LobbyParticipant(lobby_id=lobby.id, user_id=member.id, display_name=member.username)
    db_session.add_all([host_seat, member_seat])
    await db_session.flush()
    lobby.host_participant_id = host_seat.id
    await db_session.commit()
    records = record_async_locks(db_session, monkeypatch)

    await groups.leave_group(db_session, group, member, pool_config=PoolConfig())

    assert labels(records) == ["group", "lobby"]
    assert any(record.label == "lobby" and "order by lobbies.id" in record.statement for record in records)


async def test_group_add_film_locks_group_before_personal_entry(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group = Group(name="Friday Film Club")
    member = User(username="member", password_hash="unused")
    movie = Movie(tmdb_id=930001, title="Dune", media_type="movie")
    db_session.add_all([group, member, movie])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=member.id))
    db_session.add(PersonalEntry(user_id=member.id, movie_id=movie.id, status="seen"))
    await db_session.commit()
    records = record_async_locks(db_session, monkeypatch)

    await groups.add_film(db_session, member, group, movie.tmdb_id, movie.media_type, UnexpectedTmdbClient())

    assert labels(records) == ["user", "movie", "group", "personal"]


async def test_group_join_locks_user_before_group(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host = User(username="host", password_hash="unused")
    joiner = User(username="joiner", password_hash="unused")
    group = Group(name="Friday Film Club")
    db_session.add_all([host, joiner, group])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=host.id))
    await db_session.commit()
    records = record_async_locks(db_session, monkeypatch)

    await groups.join_group(db_session, joiner, group.id, require_verified=False)

    assert labels(records) == ["user", "group"]


async def test_invite_join_locks_user_before_group(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host = User(username="host", password_hash="unused")
    joiner = User(username="joiner", password_hash="unused")
    group = Group(name="Friday Film Club")
    db_session.add_all([host, joiner, group])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=host.id))
    token = await invites.create_invite(db_session, group, host)
    await db_session.commit()
    records = record_async_locks(db_session, monkeypatch)

    await invites.join_invite(db_session, token, joiner, require_verified=False)

    assert labels(records) == ["user", "group"]


async def test_group_add_film_fetches_details_before_locks(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group = Group(name="Friday Film Club")
    member = User(username="member", password_hash="unused")
    db_session.add_all([group, member])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=member.id))
    await db_session.commit()
    records = record_async_locks(db_session, monkeypatch)
    fetched_labels: list[list[str]] = []

    class FetchingTmdbClient:
        async def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object]:
            fetched_labels.append(labels(records))
            return {"id": tmdb_id, "title": "Remote", "media_type": media_type}

    film = await groups.add_film(db_session, member, group, 930011, "movie", FetchingTmdbClient())

    assert fetched_labels == [[]]
    assert film.movie.title == "Remote"
    assert labels(records) == ["user", "movie", "group", "personal"]
