from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import Group, GroupMovie
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.user import User
from app.realtime.events import LobbyChanged, LobbyRestarted
from app.services.lobby_events import (
    PENDING_EVENTS_KEY,
    PENDING_FINISHED_KEY,
    bind_publisher,
    discard_pending_events,
    flush_pending_events,
    publish,
    queue_event,
    queue_finished,
)
from app.services.lobby_finished import LobbyFinished
from app.services.lobby_unit import LobbyUnit


async def test_publish_requires_a_bound_publisher(db_session: AsyncSession) -> None:
    with pytest.raises(RuntimeError, match="publisher"):
        await publish(db_session, LobbyChanged(uuid4(), 1, "change"))


async def test_flush_requires_a_publisher_and_keeps_queued_events(db_session: AsyncSession) -> None:
    queue_event(db_session, LobbyChanged(uuid4(), 1, "change"))

    with pytest.raises(RuntimeError, match="publisher"):
        await flush_pending_events(db_session)

    assert PENDING_EVENTS_KEY in db_session.info


async def test_outer_rollback_discards_pending_events(db_session: AsyncSession) -> None:
    await db_session.execute(select(1))
    queue_event(db_session, LobbyChanged(uuid4(), 1, "change"))
    assert PENDING_EVENTS_KEY in db_session.info

    await db_session.rollback()

    assert PENDING_EVENTS_KEY not in db_session.info


async def test_savepoint_rollback_discards_only_its_events(db_session: AsyncSession) -> None:
    await db_session.execute(select(1))
    outer = LobbyChanged(uuid4(), 1, "outer")
    inner = LobbyChanged(uuid4(), 2, "inner")
    queue_event(db_session, outer)
    nested = await db_session.begin_nested()
    queue_event(db_session, inner)
    queue_finished(db_session, LobbyFinished(lobby_id=uuid4(), group_id=uuid4(), winner_movie_id=1))

    await nested.rollback()

    assert db_session.info[PENDING_EVENTS_KEY] == [outer]
    assert PENDING_FINISHED_KEY not in db_session.info

    discard_pending_events(db_session)
    assert PENDING_EVENTS_KEY not in db_session.info


async def test_bind_publisher_marks_the_session_publishable(db_session: AsyncSession) -> None:
    published: list[object] = []

    async def publisher(event: object) -> None:
        published.append(event)

    bind_publisher(db_session, publisher)

    await publish(db_session, LobbyRestarted(uuid4(), uuid4()))
    assert len(published) == 1


async def test_lobby_unit_publishes_only_after_commit(db_session: AsyncSession) -> None:
    published: list[object] = []

    async def publisher(event: object) -> None:
        assert db_session.in_transaction() is False
        published.append(event)

    unit = LobbyUnit(db_session, publisher)
    queue_event(db_session, LobbyChanged(uuid4(), 1, "change"))

    await unit.flush_changes()
    assert published == []

    await unit.commit_and_publish()
    assert len(published) == 1


async def test_lobby_unit_rollback_discards_queued_events(db_session: AsyncSession) -> None:
    async def publisher(event: object) -> None:
        return None

    unit = LobbyUnit(db_session, publisher)
    queue_event(db_session, LobbyChanged(uuid4(), 1, "change"))

    await unit.rollback()

    assert PENDING_EVENTS_KEY not in db_session.info


def test_lobby_unit_requires_a_publisher(db_session: AsyncSession) -> None:
    with pytest.raises(RuntimeError, match="publisher"):
        LobbyUnit(db_session)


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
    queue_finished(
        db_session,
        LobbyFinished(lobby_id=lobby.id, group_id=group.id, winner_movie_id=movie.id),
    )

    await unit.commit_and_publish()

    group_movie = await db_session.scalar(
        select(GroupMovie).where(GroupMovie.group_id == group.id, GroupMovie.movie_id == movie.id)
    )
    assert group_movie is not None
    assert group_movie.suggested_by_id == user.id
    assert PENDING_FINISHED_KEY not in db_session.info


async def test_lobby_unit_rollback_discards_finished_events(db_session: AsyncSession) -> None:
    async def publisher(event: object) -> None:
        return None

    unit = LobbyUnit(db_session, publisher)
    queue_finished(db_session, LobbyFinished(lobby_id=uuid4(), group_id=uuid4(), winner_movie_id=1))

    await unit.rollback()

    assert PENDING_FINISHED_KEY not in db_session.info


async def test_savepoint_rollback_discards_events_when_listener_installs_inside_it(db_session: AsyncSession) -> None:
    await db_session.execute(select(1))
    nested = await db_session.begin_nested()
    queue_event(db_session, LobbyChanged(uuid4(), 1, "inner"))

    await nested.rollback()

    assert PENDING_EVENTS_KEY not in db_session.info


async def test_nested_savepoints_discard_only_their_own_events(db_session: AsyncSession) -> None:
    await db_session.execute(select(1))
    outer = LobbyChanged(uuid4(), 1, "outer")
    middle = LobbyChanged(uuid4(), 2, "middle")
    inner = LobbyChanged(uuid4(), 3, "inner")
    queue_event(db_session, outer)
    middle_scope = await db_session.begin_nested()
    queue_event(db_session, middle)
    inner_scope = await db_session.begin_nested()
    queue_event(db_session, inner)

    await inner_scope.rollback()
    assert db_session.info[PENDING_EVENTS_KEY] == [outer, middle]

    await middle_scope.rollback()
    assert db_session.info[PENDING_EVENTS_KEY] == [outer]


async def test_savepoint_commit_keeps_its_events(db_session: AsyncSession) -> None:
    await db_session.execute(select(1))
    published: list[object] = []

    async def publisher(event: object) -> None:
        published.append(event)

    bind_publisher(db_session, publisher)
    nested = await db_session.begin_nested()
    event = LobbyChanged(uuid4(), 1, "kept")
    queue_event(db_session, event)

    await nested.commit()
    assert db_session.info[PENDING_EVENTS_KEY] == [event]

    await db_session.commit()
    await flush_pending_events(db_session)
    assert published == [event]


async def test_listener_tracks_two_savepoints_open_before_the_first_event(db_session: AsyncSession) -> None:
    await db_session.execute(select(1))
    outer_scope = await db_session.begin_nested()
    inner_scope = await db_session.begin_nested()
    queue_event(db_session, LobbyChanged(uuid4(), 1, "inner"))

    await inner_scope.rollback()
    assert PENDING_EVENTS_KEY not in db_session.info

    queue_event(db_session, LobbyChanged(uuid4(), 2, "outer"))
    await outer_scope.rollback()
    assert PENDING_EVENTS_KEY not in db_session.info


async def test_bind_publisher_tracks_savepoints_opened_later(db_session: AsyncSession) -> None:
    async def publisher(event: object) -> None:
        return None

    bind_publisher(db_session, publisher)
    await db_session.execute(select(1))
    nested = await db_session.begin_nested()
    queue_event(db_session, LobbyChanged(uuid4(), 1, "inner"))

    await nested.rollback()

    assert PENDING_EVENTS_KEY not in db_session.info


async def test_bind_publisher_while_two_savepoints_are_open(db_session: AsyncSession) -> None:
    await db_session.execute(select(1))
    outer_scope = await db_session.begin_nested()
    inner_scope = await db_session.begin_nested()

    async def publisher(event: object) -> None:
        return None

    bind_publisher(db_session, publisher)
    queue_event(db_session, LobbyChanged(uuid4(), 1, "inner"))

    await inner_scope.rollback()
    assert PENDING_EVENTS_KEY not in db_session.info

    queue_event(db_session, LobbyChanged(uuid4(), 2, "outer"))
    await outer_scope.rollback()
    assert PENDING_EVENTS_KEY not in db_session.info


async def test_finished_events_are_recorded_inside_the_commit_transaction(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def publisher(event: object) -> None:
        return None

    calls: list[bool] = []

    async def spy(db: AsyncSession, event: object) -> None:
        calls.append(db.in_transaction())

    monkeypatch.setattr("app.services.lobby_events.record_group_winner", spy)
    await db_session.execute(select(1))
    unit = LobbyUnit(db_session, publisher)
    queue_finished(db_session, LobbyFinished(lobby_id=uuid4(), group_id=uuid4(), winner_movie_id=1))

    await unit.commit_and_publish()

    assert calls == [True]
