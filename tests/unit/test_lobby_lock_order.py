import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import Group, GroupMembership
from app.models.lobby import Lobby, LobbyParticipant
from app.models.user import User
from app.realtime.events import LobbyEvent
from app.services import lobby_events
from app.services.identity import Viewer
from app.services.lobby_actions import perform_action


async def test_finalize_locks_group_before_lobby(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host = User(username="host", password_hash="unused")
    group = Group(name="Friday Film Club")
    db_session.add_all([host, group])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=host.id, role="admin"))
    lobby = Lobby(
        type="group",
        group_id=group.id,
        status="final_round",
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

    async def publisher(event: LobbyEvent) -> None:
        return None

    lobby_events.bind_publisher(db_session, publisher)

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

    await perform_action(db_session, lobby.id, Viewer.for_user(host), "finalize", {})

    assert order == ["group", "lobby"]
