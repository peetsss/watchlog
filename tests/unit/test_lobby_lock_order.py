from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.domain.lobby import rules
from app.models.group import Group, GroupMembership
from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.personal import GuestSeenEntry
from app.models.user import User
from app.services.guest import claim_guest
from app.services.identity import Viewer
from app.services.lobby_actions import perform_action
from app.services.lobby_membership import join_lobby


def _lock_label(statement: object) -> str | None:
    text = str(statement).lower()
    if "for update" not in text:
        return None
    if "from guests" in text:
        return "guest"
    if "from groups" in text:
        return "group"
    if "from lobbies" in text:
        return "lobby"
    if "from personal_entries" in text:
        return "personal"
    if "from guest_seen_entries" in text:
        return "guest_seen"
    return None


def record_locks(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    statements: list[str] | None = None,
) -> list[str]:
    order: list[str] = []
    original_execute = db_session.execute
    original_scalar = db_session.scalar
    original_scalars = db_session.scalars

    def record(statement: object) -> None:
        label = _lock_label(statement)
        if label is not None:
            order.append(label)
            if statements is not None:
                statements.append(str(statement).lower())

    async def execute(statement: object, *args: object, **kwargs: object) -> object:
        record(statement)
        return await original_execute(statement, *args, **kwargs)

    async def scalar(statement: object, *args: object, **kwargs: object) -> object:
        record(statement)
        return await original_scalar(statement, *args, **kwargs)

    async def scalars(statement: object, *args: object, **kwargs: object) -> object:
        return await original_scalars(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "execute", execute)
    monkeypatch.setattr(db_session, "scalar", scalar)
    monkeypatch.setattr(db_session, "scalars", scalars)
    return order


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


async def test_finalize_locks_group_before_lobby(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host, lobby = await add_group_lobby(db_session)
    order = record_locks(db_session, monkeypatch)

    await perform_action(db_session, lobby.id, Viewer.for_user(host), "finalize", {})

    assert order == ["group", "lobby"]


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
    order = record_locks(db_session, monkeypatch)

    await join_lobby(db_session, lobby.id, Viewer.for_user(joiner))

    assert order == ["group", "lobby"]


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
    order = record_locks(db_session, monkeypatch)

    await perform_action(db_session, lobby.id, Viewer.for_user(leaver), "leave", {}, settings=test_settings)

    assert order == ["lobby"]


async def test_member_vote_locks_group_lobby_then_personal_entry(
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
    order = record_locks(db_session, monkeypatch)

    await perform_action(
        db_session,
        lobby.id,
        Viewer.for_user(host),
        "vote",
        {"movie_id": movie.id, "choice": rules.WATCHED},
    )

    assert order == ["group", "lobby", "personal"]


async def test_guest_vote_locks_guest_then_lobby(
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
    order = record_locks(db_session, monkeypatch)

    await perform_action(
        db_session,
        lobby.id,
        Viewer.for_guest(guest),
        "vote",
        {"movie_id": movie.id, "choice": rules.WATCHED},
    )

    assert order == ["guest", "lobby"]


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
    statements: list[str] = []
    order = record_locks(db_session, monkeypatch, statements)
    claimed, _ = await claim_guest(db_session, guest.id, user)

    assert claimed is not None
    assert order == ["guest", "lobby", "personal", "guest_seen"]
    assert any("from lobbies" in statement and "order by lobbies.id" in statement for statement in statements)
