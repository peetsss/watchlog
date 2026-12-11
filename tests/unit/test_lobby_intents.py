import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.domain.lobby.exceptions import InvalidActionError
from app.models.group import Group
from app.models.lobby import LobbyParticipant
from app.models.user import User
from app.realtime.events import LobbyChanged
from app.services import lobby_intents, lobby_membership
from app.services.identity import Viewer
from app.services.lobby_lifecycle import create_lobby


async def test_create_lobby_validates_before_taking_locks(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group = Group(name="Friday Film Club")
    host = User(username="host", password_hash="unused")
    db_session.add_all([group, host])
    await db_session.flush()

    async def fail_lock(*args: object, **kwargs: object) -> None:
        raise AssertionError("lock must not be taken before validation")

    monkeypatch.setattr("app.services.lobby_lifecycle.group_access.lock", fail_lock)

    with pytest.raises(ValueError, match="embedding model"):
        await create_lobby(
            db_session,
            Viewer.for_user(host),
            group=group,
            pool_strategy="taste",
            embedding_model=None,
            embedding_model_digest=None,
        )
    with pytest.raises(InvalidActionError, match="require a group"):
        await create_lobby(
            db_session,
            Viewer.for_user(host),
            pool_strategy="taste",
            embedding_model="model",
            embedding_model_digest="digest",
        )


async def test_join_publishes_after_commit(db_session: AsyncSession, test_settings: Settings) -> None:
    host = User(username="host", email="host@example.com", password_hash="unused")
    newcomer = User(username="newcomer", email="newcomer@example.com", password_hash="unused")
    db_session.add_all([host, newcomer])
    await db_session.flush()
    lobby = await create_lobby(db_session, Viewer.for_user(host))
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


async def test_leave_returns_a_left_outcome(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    host = User(username="host", email="host@example.com", password_hash="unused")
    other = User(username="other", email="other@example.com", password_hash="unused")
    db_session.add_all([host, other])
    await db_session.flush()
    lobby = await create_lobby(db_session, Viewer.for_user(host))
    await lobby_membership.join_lobby(db_session, lobby.id, Viewer.for_user(other))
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
        prefetch=lambda _: None,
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
    lobby = await create_lobby(db_session, Viewer.for_user(host))
    lobby_id = lobby.id
    await db_session.commit()

    async def fail() -> None:
        raise RuntimeError("commit failed")

    published: list[object] = []

    async def publisher(event: object) -> None:
        published.append(event)

    monkeypatch.setattr(db_session, "commit", fail)

    with pytest.raises(RuntimeError, match="commit failed"):
        await lobby_intents.join_lobby(
            db_session,
            publisher,
            lobby_id,
            Viewer.for_user(newcomer),
            test_settings,
        )

    assert published == []
    remaining = await db_session.scalar(
        select(func.count()).select_from(LobbyParticipant).where(LobbyParticipant.lobby_id == lobby_id)
    )
    assert remaining == 1
