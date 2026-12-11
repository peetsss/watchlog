import asyncio
from typing import Any

import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.lobby import Lobby, LobbyParticipant
from app.models.user import User
from app.realtime.lobby_broadcast import LobbyBroadcast
from app.services import lobby_projection
from app.services.identity import Viewer


async def add_lobby(db_session: AsyncSession) -> tuple[User, User, Lobby]:
    host = User(username="host", password_hash="unused")
    member = User(username="member", password_hash="unused")
    db_session.add_all([host, member])
    await db_session.flush()
    lobby = Lobby(type="open", status="ready", pool=[], finalists=[], version=0)
    db_session.add(lobby)
    await db_session.flush()
    host_seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    db_session.add(host_seat)
    db_session.add(LobbyParticipant(lobby_id=lobby.id, user_id=member.id, display_name=member.username))
    await db_session.flush()
    lobby.host_participant_id = host_seat.id
    await db_session.commit()
    return host, member, lobby


def count_loads(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls = [0]
    original = lobby_projection.LobbySnapshot.load.__func__

    async def counted(cls: type, *args: Any, **kwargs: Any) -> Any:
        calls[0] += 1
        return await original(cls, *args, **kwargs)

    monkeypatch.setattr(lobby_projection.LobbySnapshot, "load", classmethod(counted))
    return calls


async def test_broadcast_loads_one_snapshot_for_concurrent_viewers(
    db_session: AsyncSession,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host, member, lobby = await add_lobby(db_session)
    lobby_id = lobby.id
    loads = count_loads(monkeypatch)
    broadcast = LobbyBroadcast(app.state.sessionmaker, app.state.settings)

    states = await asyncio.gather(
        *(broadcast.state(lobby_id, Viewer.for_user(host), version=0) for _ in range(4)),
        broadcast.state(lobby_id, Viewer.for_user(member), version=0),
    )

    assert loads[0] == 1
    assert [state.viewer_is_host for state in states] == [True, True, True, True, False]
    assert states[4].viewer_id != states[0].viewer_id


async def test_broadcast_reuses_the_cached_version_and_reloads_on_demand(
    db_session: AsyncSession,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host, member, lobby = await add_lobby(db_session)
    lobby_id = lobby.id
    version = lobby.version
    loads = count_loads(monkeypatch)
    broadcast = LobbyBroadcast(app.state.sessionmaker, app.state.settings)

    await broadcast.state(lobby_id, Viewer.for_user(host), version=0)
    await broadcast.state(lobby_id, Viewer.for_user(member), version=version)
    assert loads[0] == 1

    await broadcast.state(lobby_id, Viewer.for_user(host))
    assert loads[0] == 2
