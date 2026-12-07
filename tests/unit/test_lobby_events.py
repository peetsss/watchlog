from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.realtime.events import LobbyChanged, LobbyRestarted
from app.services.lobby_events import (
    PENDING_EVENTS_KEY,
    LobbyEventPolicy,
    bind_publisher,
    commits_deferred,
    defer_commits,
    discard_pending_events,
    effective_policy,
    flush_pending_events,
    has_publisher,
    publish,
    queue_event,
)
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


async def test_savepoint_rollback_leaves_events_for_the_caller(db_session: AsyncSession) -> None:
    await db_session.execute(select(1))
    outer = LobbyChanged(uuid4(), 1, "outer")
    inner = LobbyChanged(uuid4(), 2, "inner")
    queue_event(db_session, outer)
    nested = await db_session.begin_nested()
    queue_event(db_session, inner)

    await nested.rollback()

    assert db_session.info[PENDING_EVENTS_KEY] == [outer, inner]

    discard_pending_events(db_session, keep=1)
    assert db_session.info[PENDING_EVENTS_KEY] == [outer]


async def test_bind_publisher_marks_the_session_publishable(db_session: AsyncSession) -> None:
    published: list[object] = []

    async def publisher(event: object) -> None:
        published.append(event)

    bind_publisher(db_session, publisher)

    assert has_publisher(db_session) is True
    await publish(db_session, LobbyRestarted(uuid4(), uuid4()))
    assert len(published) == 1


def test_deferred_commits_turn_publish_into_queue(db_session: AsyncSession) -> None:
    assert commits_deferred(db_session) is False
    assert effective_policy(db_session, LobbyEventPolicy.PUBLISH) is LobbyEventPolicy.PUBLISH

    defer_commits(db_session)

    assert commits_deferred(db_session) is True
    assert effective_policy(db_session, LobbyEventPolicy.PUBLISH) is LobbyEventPolicy.QUEUE
    assert effective_policy(db_session, LobbyEventPolicy.NONE) is LobbyEventPolicy.NONE


async def test_lobby_unit_publishes_only_after_commit(db_session: AsyncSession) -> None:
    published: list[object] = []

    async def publisher(event: object) -> None:
        published.append(event)

    unit = LobbyUnit(db_session, publisher)
    queue_event(db_session, LobbyChanged(uuid4(), 1, "change"))

    await unit.flush_changes()
    assert published == []

    await unit.commit_and_publish()
    assert len(published) == 1


async def test_lobby_unit_rollback_discards_queued_events(db_session: AsyncSession) -> None:
    unit = LobbyUnit(db_session)
    queue_event(db_session, LobbyChanged(uuid4(), 1, "change"))

    await unit.rollback()

    assert PENDING_EVENTS_KEY not in db_session.info
