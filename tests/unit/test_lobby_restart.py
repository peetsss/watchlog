import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby.exceptions import InvalidStateError, NotHostError
from app.models.group import Group, GroupMembership
from app.models.lobby import Lobby, LobbyParticipant
from app.models.user import User
from app.services import lobby_lifecycle
from app.services.identity import Viewer
from app.services.lobby_lifecycle import restart_lobby


async def _lobby_with_two_users(
    db: AsyncSession,
    *,
    status: str = "finished",
    group: Group | None = None,
) -> tuple[Lobby, User, User]:
    host = User(username="host", password_hash="unused")
    other = User(username="other", password_hash="unused")
    db.add_all([host, other])
    await db.flush()
    lobby = Lobby(
        type="group" if group is not None else "open",
        group_id=group.id if group is not None else None,
        status=status,
        pool=[],
        finalists=[],
        version=0,
    )
    db.add(lobby)
    await db.flush()
    host_seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    other_seat = LobbyParticipant(lobby_id=lobby.id, user_id=other.id, display_name=other.username)
    db.add_all([host_seat, other_seat])
    await db.flush()
    lobby.host_participant_id = host_seat.id
    await db.commit()
    return lobby, host, other


async def _lobby_count(db: AsyncSession) -> int:
    return await db.scalar(select(func.count()).select_from(Lobby)) or 0


async def test_restart_rejects_a_non_host(db_session: AsyncSession) -> None:
    lobby, _, other = await _lobby_with_two_users(db_session)
    lobbies_before = await _lobby_count(db_session)

    with pytest.raises(NotHostError):
        await restart_lobby(db_session, lobby.id, Viewer.for_user(other))

    assert await _lobby_count(db_session) == lobbies_before


async def test_restart_rejects_a_lobby_that_is_not_finished(db_session: AsyncSession) -> None:
    lobby, host, _ = await _lobby_with_two_users(db_session, status="playing")
    lobbies_before = await _lobby_count(db_session)

    with pytest.raises(InvalidStateError):
        await restart_lobby(db_session, lobby.id, Viewer.for_user(host))

    assert await _lobby_count(db_session) == lobbies_before


async def test_restart_revalidates_after_taking_the_locks(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lobby, host, _ = await _lobby_with_two_users(db_session)
    lobbies_before = await _lobby_count(db_session)
    calls: list[str] = []
    original = lobby_lifecycle._require_restartable

    def spy(current_lobby: Lobby, participants: list[LobbyParticipant], viewer: Viewer) -> None:
        calls.append("checked")
        if len(calls) == 2:
            raise InvalidStateError("changed under the lock")
        original(current_lobby, participants, viewer)

    monkeypatch.setattr(lobby_lifecycle, "_require_restartable", spy)

    with pytest.raises(InvalidStateError, match="under the lock"):
        await restart_lobby(db_session, lobby.id, Viewer.for_user(host))

    assert calls == ["checked", "checked"]
    assert await _lobby_count(db_session) == lobbies_before


async def test_restart_rejects_before_taking_group_locks(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group = Group(name="Friday Film Club")
    db_session.add(group)
    await db_session.flush()
    lobby, _, other = await _lobby_with_two_users(db_session, group=group)
    db_session.add(GroupMembership(group_id=group.id, user_id=other.id))
    await db_session.commit()

    async def fail_lock(db: AsyncSession, group_id: object) -> None:
        raise AssertionError("group lock must not be taken before the pre-check")

    monkeypatch.setattr("app.services.lobby_lifecycle.group_access.lock", fail_lock)

    with pytest.raises(NotHostError):
        await restart_lobby(db_session, lobby.id, Viewer.for_user(other))
