import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import Group, GroupMembership
from app.models.lobby import Lobby, LobbyParticipant
from app.models.user import User
from app.services.identity import Viewer
from app.services.lobby_actions import perform_action
from app.services.lobby_membership import join_lobby


def record_locks(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    order: list[str] = []
    original_execute = db_session.execute
    original_scalar = db_session.scalar

    async def execute(statement: object, *args: object, **kwargs: object) -> object:
        text = str(statement).lower()
        if "from groups" in text and "for update" in text:
            order.append("group")
        return await original_execute(statement, *args, **kwargs)

    async def scalar(statement: object, *args: object, **kwargs: object) -> object:
        text = str(statement).lower()
        if "from lobbies" in text and "for update" in text:
            order.append("lobby")
        return await original_scalar(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "execute", execute)
    monkeypatch.setattr(db_session, "scalar", scalar)
    return order


async def add_group_lobby(db_session: AsyncSession, status: str = "final_round") -> tuple[User, Lobby]:
    host = User(username="host", password_hash="unused")
    group = Group(name="Friday Film Club")
    db_session.add_all([host, group])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=host.id, role="admin"))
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
    db_session.add(GroupMembership(group_id=lobby.group_id, user_id=joiner.id, role="member"))
    await db_session.commit()
    order = record_locks(db_session, monkeypatch)

    await join_lobby(db_session, lobby.id, Viewer.for_user(joiner))

    assert order == ["group", "lobby"]


async def test_leave_locks_only_the_lobby(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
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

    await perform_action(db_session, lobby.id, Viewer.for_user(leaver), "leave", {})

    assert order == ["lobby"]
