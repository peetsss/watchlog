import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.lobby import LobbyParticipant
from app.models.user import User
from app.realtime.events import LobbyChanged
from app.services import lobby as lobby_service
from app.services import lobby_intents
from app.services.identity import Viewer
from app.services.lobby_events import PENDING_EVENTS_KEY


async def test_join_publishes_after_commit(db_session: AsyncSession, test_settings: Settings) -> None:
    host = User(username="host", email="host@example.com", password_hash="unused")
    newcomer = User(username="newcomer", email="newcomer@example.com", password_hash="unused")
    db_session.add_all([host, newcomer])
    await db_session.flush()
    lobby = await lobby_service.create_lobby(db_session, Viewer.for_user(host))
    published: list[LobbyChanged] = []

    async def publisher(event: LobbyChanged) -> None:
        published.append(event)

    await lobby_intents.join_lobby(
        db_session,
        publisher,
        lobby.id,
        Viewer.for_user(newcomer),
        test_settings,
    )

    assert [event.reason for event in published] == ["join"]
    assert published[0].lobby_id == lobby.id
    assert PENDING_EVENTS_KEY not in db_session.info


async def test_unknown_outcome_is_not_possible_for_a_leave(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    host = User(username="host", email="host@example.com", password_hash="unused")
    other = User(username="other", email="other@example.com", password_hash="unused")
    db_session.add_all([host, other])
    await db_session.flush()
    lobby = await lobby_service.create_lobby(db_session, Viewer.for_user(host))
    await lobby_service.join_lobby(db_session, lobby.id, Viewer.for_user(other))
    await db_session.commit()

    async def publisher(event: object) -> None:
        return None

    outcome = await lobby_intents.execute_action(
        db_session,
        publisher,
        lobby.id,
        Viewer.for_user(other),
        "leave",
        {},
        test_settings,
    )

    assert isinstance(outcome, lobby_intents.LeftOutcome)


async def test_commit_failure_rolls_back_and_discards_events(
    db_session: AsyncSession,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host = User(username="host", email="host@example.com", password_hash="unused")
    newcomer = User(username="newcomer", email="newcomer@example.com", password_hash="unused")
    db_session.add_all([host, newcomer])
    await db_session.flush()
    lobby = await lobby_service.create_lobby(db_session, Viewer.for_user(host))
    lobby_id = lobby.id
    await db_session.commit()

    async def fail() -> None:
        raise RuntimeError("commit failed")

    async def publisher(event: object) -> None:
        return None

    monkeypatch.setattr(db_session, "commit", fail)

    with pytest.raises(RuntimeError, match="commit failed"):
        await lobby_intents.join_lobby(
            db_session,
            publisher,
            lobby_id,
            Viewer.for_user(newcomer),
            test_settings,
        )

    assert PENDING_EVENTS_KEY not in db_session.info
    remaining = await db_session.scalar(
        select(func.count()).select_from(LobbyParticipant).where(LobbyParticipant.lobby_id == lobby_id)
    )
    assert remaining == 1
