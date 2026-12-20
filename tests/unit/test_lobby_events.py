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


async def _noop_publisher(event: object) -> None:
    return None


def _outcome(event: LobbyChanged | LobbyRestarted | None = None, finished: LobbyFinished | None = None) -> SaveOutcome:
    return SaveOutcome(
        lobby=Lobby(type="open", status="ready", pool=[], finalists=[], version=0),
        changed=event is not None or finished is not None,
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


async def test_lobby_unit_enqueues_prefetch_only_after_commit(db_session: AsyncSession) -> None:
    order: list[str] = []

    async def publisher(event: object) -> None:
        order.append("publish")

    def prefetch(lobby_id: object) -> None:
        assert db_session.in_transaction() is False
        order.append("prefetch")

    unit = LobbyUnit(db_session, publisher, prefetch=prefetch)
    lobby_id = uuid4()
    unit.record(_outcome(LobbyChanged(lobby_id, 1, "change")))
    unit.record_prefetch(lobby_id)

    await unit.flush_changes()
    assert order == []

    await unit.commit_and_publish()
    assert order == ["publish", "prefetch"]


async def test_lobby_unit_swallows_a_failing_prefetch(db_session: AsyncSession) -> None:
    published: list[object] = []

    async def publisher(event: object) -> None:
        published.append(event)

    def prefetch(_lobby_id: object) -> None:
        raise RuntimeError("broker down")

    unit = LobbyUnit(db_session, publisher, prefetch=prefetch)
    unit.record(_outcome(LobbyChanged(uuid4(), 1, "change")))

    await unit.commit_and_publish()

    assert len(published) == 1


async def test_lobby_unit_rollback_discards_queued_prefetch(db_session: AsyncSession) -> None:
    prefetched: list[object] = []

    unit = LobbyUnit(db_session, _noop_publisher, prefetch=prefetched.append)
    unit.record_prefetch(uuid4())

    await unit.rollback()
    await unit.commit_and_publish()

    assert prefetched == []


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
    other = Movie(tmdb_id=910002, title="Arrival", media_type="movie")
    db_session.add_all([user, group, movie, other])
    await db_session.flush()
    lobby = Lobby(
        type="group",
        group_id=group.id,
        status="finished",
        pool=[movie.id, other.id],
        finalists=[movie.id, other.id],
        winner_movie_ids=[movie.id, other.id],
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
            finished=LobbyFinished(
                lobby_id=lobby.id,
                group_id=group.id,
                winner_movie_ids=(movie.id, other.id),
            ),
        )
    )

    await unit.commit_and_publish()

    group_movies = list(
        await db_session.scalars(
            select(GroupMovie).where(GroupMovie.group_id == group.id).order_by(GroupMovie.movie_id)
        )
    )
    assert [row.movie_id for row in group_movies] == [movie.id, other.id]
    assert all(row.suggested_by_id == user.id for row in group_movies)
    assert all(row.source == "movie_night" for row in group_movies)


async def test_lobby_unit_rollback_discards_finished_events(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[object] = []

    async def spy(db: AsyncSession, event: object) -> None:
        calls.append(event)

    monkeypatch.setattr("app.services.lobby_unit.record_group_winner", spy)
    unit = LobbyUnit(db_session, _noop_publisher)
    unit.record(_outcome(finished=LobbyFinished(lobby_id=uuid4(), group_id=uuid4(), winner_movie_ids=(1,))))

    await unit.rollback()
    await unit.commit_and_publish()

    assert calls == []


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
    unit.record(_outcome(finished=LobbyFinished(lobby_id=uuid4(), group_id=uuid4(), winner_movie_ids=(1,))))

    await unit.commit_and_publish()

    assert calls == [True]


async def test_lobby_unit_publishes_events_in_record_order(db_session: AsyncSession) -> None:
    published: list[str] = []

    async def publisher(event: LobbyChanged) -> None:
        published.append(event.reason)

    unit = LobbyUnit(db_session, publisher)
    unit.record(_outcome(LobbyChanged(uuid4(), 1, "first")))
    unit.record(_outcome(LobbyChanged(uuid4(), 2, "second")))

    await unit.commit_and_publish()

    assert published == ["first", "second"]


async def test_lobby_unit_records_the_event_and_finished_effect_of_one_outcome(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    event = LobbyChanged(uuid4(), 1, "finish")
    finished = LobbyFinished(lobby_id=uuid4(), group_id=uuid4(), winner_movie_ids=(1,))
    published: list[object] = []
    winners: list[object] = []

    async def publisher(candidate: object) -> None:
        published.append(candidate)

    async def spy(db: AsyncSession, candidate: object) -> None:
        winners.append(candidate)

    monkeypatch.setattr("app.services.lobby_unit.record_group_winner", spy)
    unit = LobbyUnit(db_session, publisher)
    unit.record(_outcome(event, finished))

    await unit.commit_and_publish()

    assert published == [event]
    assert winners == [finished]


async def test_session_unit_rejects_pending_effects(db_session: AsyncSession) -> None:
    unit = LobbyUnit(db_session, _noop_publisher)
    unit.record(_outcome(LobbyChanged(uuid4(), 1, "change")))

    with pytest.raises(RuntimeError, match="publishes"):
        await SessionUnit(db_session).commit()


async def test_session_unit_rollback_clears_pending_effects(db_session: AsyncSession) -> None:
    lobby_unit = LobbyUnit(db_session, _noop_publisher)
    lobby_unit.record(_outcome(LobbyChanged(uuid4(), 1, "change")))
    session_unit = SessionUnit(db_session)

    await session_unit.rollback()
    await session_unit.commit()
