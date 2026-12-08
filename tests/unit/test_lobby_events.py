from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import Group, GroupMovie
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.user import User
from app.realtime.events import LobbyChanged, LobbyRestarted
from app.services.lobby_finished import LobbyFinished
from app.services.lobby_store import SaveOutcome
from app.services.lobby_unit import LobbyUnit
from app.services.session_unit import SessionUnit


def _outcome(event: LobbyChanged | LobbyRestarted | None = None, finished: LobbyFinished | None = None) -> SaveOutcome:
    return SaveOutcome(
        lobby=Lobby(type="open", status="ready", pool=[], finalists=[], version=0),
        changed=event is not None,
        event=event,
        finished=finished,
    )


async def test_lobby_unit_publishes_only_after_commit(db_session: AsyncSession) -> None:
    published: list[object] = []

    async def publisher(event: object) -> None:
        assert db_session.in_transaction() is False
        published.append(event)

    unit = LobbyUnit(db_session, publisher)
    unit.record(_outcome(LobbyChanged(uuid4(), 1, "change")))

    await unit.flush_changes()
    assert published == []

    await unit.commit_and_publish()
    assert len(published) == 1


async def test_lobby_unit_rollback_discards_queued_events(db_session: AsyncSession) -> None:
    published: list[object] = []

    async def publisher(event: object) -> None:
        published.append(event)

    unit = LobbyUnit(db_session, publisher)
    unit.record(_outcome(LobbyChanged(uuid4(), 1, "change")))

    await unit.rollback()
    await unit.commit_and_publish()

    assert published == []


async def test_lobby_unit_records_finished_events_at_commit(db_session: AsyncSession) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    group = Group(name="Friday Film Club")
    movie = Movie(tmdb_id=910001, title="Dune", media_type="movie")
    db_session.add_all([user, group, movie])
    await db_session.flush()
    lobby = Lobby(
        type="group",
        group_id=group.id,
        status="finished",
        pool=[movie.id],
        finalists=[movie.id],
        winner_movie_id=movie.id,
        version=0,
    )
    db_session.add(lobby)
    await db_session.flush()
    seat = LobbyParticipant(lobby_id=lobby.id, user_id=user.id, display_name=user.username)
    db_session.add(seat)
    await db_session.flush()
    lobby.host_participant_id = seat.id
    await db_session.commit()

    async def publisher(event: object) -> None:
        return None

    unit = LobbyUnit(db_session, publisher)
    unit.record(
        SaveOutcome(
            lobby=lobby,
            changed=True,
            finished=LobbyFinished(lobby_id=lobby.id, group_id=group.id, winner_movie_id=movie.id),
        )
    )

    await unit.commit_and_publish()

    group_movie = await db_session.scalar(
        select(GroupMovie).where(GroupMovie.group_id == group.id, GroupMovie.movie_id == movie.id)
    )
    assert group_movie is not None
    assert group_movie.suggested_by_id == user.id


async def test_lobby_unit_rollback_discards_finished_events(db_session: AsyncSession) -> None:
    recorded: list[object] = []

    async def publisher(event: object) -> None:
        recorded.append(event)

    unit = LobbyUnit(db_session, publisher)
    unit.record(_outcome(finished=LobbyFinished(lobby_id=uuid4(), group_id=uuid4(), winner_movie_id=1)))

    await unit.rollback()
    await unit.commit_and_publish()

    assert recorded == []


async def test_finished_events_are_recorded_inside_the_commit_transaction(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def publisher(event: object) -> None:
        return None

    calls: list[bool] = []

    async def spy(db: AsyncSession, event: object) -> None:
        calls.append(db.in_transaction())

    monkeypatch.setattr("app.services.lobby_unit.record_group_winner", spy)
    await db_session.execute(select(1))
    unit = LobbyUnit(db_session, publisher)
    unit.record(_outcome(finished=LobbyFinished(lobby_id=uuid4(), group_id=uuid4(), winner_movie_id=1)))

    await unit.commit_and_publish()

    assert calls == [True]


async def test_session_unit_commits_without_lobby_effects(db_session: AsyncSession) -> None:
    unit = SessionUnit(db_session)
    async with unit.transaction():
        await db_session.execute(select(1))

    assert db_session.in_transaction() is False
