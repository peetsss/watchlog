from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import event, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.domain.lobby import engine, rules
from app.models.group import Group, GroupMembership, GroupMovie
from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.user import User
from app.services import lobby_finished
from app.services.lobby_finished import LobbyFinished, finished_event, record_group_winner, record_group_winner_sync
from app.services.lobby_store import prepare_save
from tests.migrations import MOVIE_NIGHT_SOURCE_BACKFILL_SQL
from tests.unit.lock_order import labels, record_sync_locks

BACKFILL_SQL = MOVIE_NIGHT_SOURCE_BACKFILL_SQL


def _finished_game(*winners: int) -> engine.Game:
    return engine.Game(
        status=rules.FINISHED,
        players=frozenset(),
        ready=frozenset(),
        pool=(),
        pool_index=0,
        winners=tuple(winners),
    )


def test_finished_event_requires_a_group_lobby() -> None:
    lobby = Lobby(type=rules.OPEN_LOBBY, status=rules.FINISHED, pool=[], finalists=[], version=0)

    assert finished_event(lobby, _finished_game(1)) is None


def test_finished_event_requires_winners() -> None:
    lobby = Lobby(
        type=rules.GROUP_LOBBY,
        group_id=uuid4(),
        status=rules.FINISHED,
        pool=[],
        finalists=[],
        version=0,
    )

    assert finished_event(lobby, _finished_game()) is None


def test_finished_event_requires_a_finished_game() -> None:
    lobby = Lobby(
        type=rules.GROUP_LOBBY,
        group_id=uuid4(),
        status=rules.FINISHED,
        pool=[],
        finalists=[],
        version=0,
    )

    assert finished_event(lobby, replace(_finished_game(1), status=rules.FINAL_ROUND)) is None


def test_finished_event_carries_all_winners() -> None:
    lobby = Lobby(
        type=rules.GROUP_LOBBY,
        group_id=uuid4(),
        status=rules.FINISHED,
        pool=[],
        finalists=[],
        version=0,
    )

    assert finished_event(lobby, _finished_game(7, 8, 9)) == LobbyFinished(
        lobby_id=lobby.id,
        group_id=lobby.group_id,
        winner_movie_ids=(7, 8, 9),
    )


async def test_record_group_winner_is_idempotent(db_session: AsyncSession) -> None:
    user = User(username="alice", email="alice@example.com", password_hash="unused")
    group = Group(name="Friday Film Club")
    movie = Movie(tmdb_id=920001, title="Dune", media_type="movie")
    db_session.add_all([user, group, movie])
    await db_session.flush()
    lobby = Lobby(
        type=rules.GROUP_LOBBY,
        group_id=group.id,
        status=rules.FINISHED,
        pool=[movie.id],
        finalists=[movie.id],
        winner_movie_ids=[movie.id],
        version=0,
    )
    db_session.add(lobby)
    await db_session.flush()
    seat = LobbyParticipant(lobby_id=lobby.id, user_id=user.id, display_name=user.username)
    db_session.add(seat)
    await db_session.flush()
    lobby.host_participant_id = seat.id
    await db_session.commit()
    event = LobbyFinished(lobby_id=lobby.id, group_id=group.id, winner_movie_ids=(movie.id,))

    await record_group_winner(db_session, event)
    await record_group_winner(db_session, event)

    count = await db_session.scalar(select(func.count()).select_from(GroupMovie).where(GroupMovie.group_id == group.id))
    group_movie = await db_session.scalar(select(GroupMovie).where(GroupMovie.group_id == group.id))
    assert count == 1
    assert group_movie is not None
    assert group_movie.suggested_by_id == user.id
    assert group_movie.source == "movie_night"


async def _winner_lobby(
    db_session: AsyncSession,
    *,
    active_members: int,
    scored_members: int,
    inactive_scored: bool = False,
) -> tuple[LobbyFinished, Group, Movie]:
    group = Group(name="Friday Film Club")
    movie = Movie(tmdb_id=920100, title="Winner", media_type="movie")
    users = [User(username=f"member{index}", password_hash="unused") for index in range(active_members)]
    inactive = User(username="inactive", password_hash="unused", is_active=False) if inactive_scored else None
    db_session.add_all([group, movie, *users, *([inactive] if inactive is not None else [])])
    await db_session.flush()
    for index, user in enumerate(users):
        db_session.add(GroupMembership(group_id=group.id, user_id=user.id))
        if index < scored_members:
            db_session.add(PersonalEntry(user_id=user.id, movie_id=movie.id, status="watched", score=8))
    if inactive is not None:
        db_session.add(GroupMembership(group_id=group.id, user_id=inactive.id))
        if inactive_scored:
            db_session.add(PersonalEntry(user_id=inactive.id, movie_id=movie.id, status="watched", score=9))
    lobby = Lobby(
        type=rules.GROUP_LOBBY,
        group_id=group.id,
        status=rules.FINISHED,
        pool=[movie.id],
        finalists=[movie.id],
        winner_movie_ids=[movie.id],
        version=0,
    )
    db_session.add(lobby)
    await db_session.flush()
    seat = LobbyParticipant(lobby_id=lobby.id, user_id=users[0].id, display_name=users[0].username)
    db_session.add(seat)
    await db_session.flush()
    lobby.host_participant_id = seat.id
    await db_session.commit()
    return LobbyFinished(lobby_id=lobby.id, group_id=group.id, winner_movie_ids=(movie.id,)), group, movie


async def test_record_group_winner_promotes_new_row_from_canonical_score(db_session: AsyncSession) -> None:
    event, group, movie = await _winner_lobby(db_session, active_members=1, scored_members=1)

    await record_group_winner(db_session, event)
    await record_group_winner(db_session, event)

    rows = list(await db_session.scalars(select(GroupMovie).where(GroupMovie.group_id == group.id)))
    assert len(rows) == 1
    assert rows[0].movie_id == movie.id
    assert rows[0].source == "movie_night"
    assert rows[0].status == "watched"


async def test_record_group_winner_keeps_new_row_up_next_below_threshold(db_session: AsyncSession) -> None:
    event, group, _ = await _winner_lobby(
        db_session,
        active_members=2,
        scored_members=1,
        inactive_scored=True,
    )

    await record_group_winner(db_session, event)

    group_movie = await db_session.scalar(select(GroupMovie).where(GroupMovie.group_id == group.id))
    assert group_movie is not None
    assert group_movie.status == "up_next"


async def test_record_group_winner_adds_missing_winners_and_preserves_existing_movies(
    db_session: AsyncSession,
) -> None:
    host = User(username="alice", email="alice@example.com", password_hash="unused")
    other = User(username="bob", email="bob@example.com", password_hash="unused")
    group = Group(name="Friday Film Club")
    first = Movie(tmdb_id=920101, title="First", media_type="movie")
    second = Movie(tmdb_id=920102, title="Second", media_type="movie")
    third = Movie(tmdb_id=920103, title="Third", media_type="movie")
    db_session.add_all([host, other, group, first, second, third])
    await db_session.flush()
    lobby = Lobby(
        type=rules.GROUP_LOBBY,
        group_id=group.id,
        status=rules.FINISHED,
        pool=[first.id, second.id, third.id],
        finalists=[first.id, second.id, third.id],
        winner_movie_ids=[first.id, second.id, third.id],
        version=0,
    )
    db_session.add(lobby)
    await db_session.flush()
    seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    db_session.add(seat)
    await db_session.flush()
    lobby.host_participant_id = seat.id
    db_session.add_all(
        [
            GroupMembership(group_id=group.id, user_id=other.id),
            PersonalEntry(user_id=other.id, movie_id=second.id, status="watched", score=8),
            GroupMovie(
                group_id=group.id,
                movie_id=second.id,
                status="watched",
                source="member",
                suggested_by_id=other.id,
            ),
        ]
    )
    await db_session.commit()
    event = LobbyFinished(
        lobby_id=lobby.id,
        group_id=group.id,
        winner_movie_ids=(first.id, second.id, third.id),
    )

    await record_group_winner(db_session, event)
    await record_group_winner(db_session, event)

    rows = list(
        await db_session.scalars(
            select(GroupMovie).where(GroupMovie.group_id == group.id).order_by(GroupMovie.movie_id)
        )
    )
    by_movie = {row.movie_id: row for row in rows}
    assert set(by_movie) == {first.id, second.id, third.id}
    assert by_movie[first.id].source == "movie_night"
    assert by_movie[first.id].suggested_by_id == host.id
    assert by_movie[first.id].status == "up_next"
    assert by_movie[second.id].source == "member"
    assert by_movie[second.id].suggested_by_id == other.id
    assert by_movie[second.id].status == "watched"
    assert by_movie[third.id].source == "movie_night"
    assert by_movie[third.id].suggested_by_id == host.id
    assert by_movie[third.id].status == "up_next"


def test_record_group_winner_recovers_from_a_concurrent_insert(
    sync_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host = User(username="alice", email="alice@example.com", password_hash="unused")
    group = Group(name="Friday Film Club")
    movie = Movie(tmdb_id=920104, title="Race", media_type="movie")
    sync_session.add_all([host, group, movie])
    sync_session.flush()
    lobby = Lobby(
        type=rules.GROUP_LOBBY,
        group_id=group.id,
        status=rules.FINISHED,
        pool=[movie.id],
        finalists=[movie.id],
        winner_movie_ids=[movie.id],
        version=0,
    )
    sync_session.add(lobby)
    sync_session.flush()
    seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    sync_session.add(seat)
    sync_session.flush()
    lobby.host_participant_id = seat.id
    sync_session.commit()
    bound_engine = sync_session.get_bind()
    fired = False

    def race(
        conn: object, cursor: object, statement: str, parameters: object, context: object, executemany: bool
    ) -> None:
        nonlocal fired
        if fired or "INSERT INTO group_movies" not in statement:
            return
        fired = True
        with Session(bind=bound_engine) as other:
            other.add(
                GroupMovie(
                    group_id=group.id,
                    movie_id=movie.id,
                    status="watched",
                    source="member",
                )
            )
            other.commit()

    monkeypatch.setattr(lobby_finished, "lock_movies_sync", lambda session, movie_ids: [])
    monkeypatch.setattr(lobby_finished, "lock_groups_sync", lambda session, group_ids: [])
    event.listen(bound_engine, "before_cursor_execute", race)
    try:
        record_group_winner_sync(
            sync_session,
            LobbyFinished(lobby_id=lobby.id, group_id=group.id, winner_movie_ids=(movie.id,)),
        )
        sync_session.commit()
    finally:
        event.remove(bound_engine, "before_cursor_execute", race)

    group_movie = sync_session.scalar(select(GroupMovie).where(GroupMovie.group_id == group.id))
    assert fired is True
    assert group_movie is not None
    assert group_movie.source == "member"
    assert group_movie.status == "watched"


def test_record_group_winner_sync_locks_host_user_before_movie_and_group(
    sync_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host = User(username="alice", email="alice@example.com", password_hash="unused")
    group = Group(name="Friday Film Club")
    movie = Movie(tmdb_id=920105, title="Hosted", media_type="movie")
    sync_session.add_all([host, group, movie])
    sync_session.flush()
    lobby = Lobby(
        type=rules.GROUP_LOBBY,
        group_id=group.id,
        status=rules.FINISHED,
        pool=[movie.id],
        finalists=[movie.id],
        winner_movie_ids=[movie.id],
        version=0,
    )
    sync_session.add(lobby)
    sync_session.flush()
    seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    sync_session.add(seat)
    sync_session.flush()
    lobby.host_participant_id = seat.id
    sync_session.commit()
    records = record_sync_locks(sync_session, monkeypatch)

    record_group_winner_sync(
        sync_session,
        LobbyFinished(lobby_id=lobby.id, group_id=group.id, winner_movie_ids=(movie.id,)),
    )

    assert labels(records) == ["user", "movie", "group"]
    assert list(records[0].params) == [host.id]


def test_backfill_marks_only_rows_created_at_the_finish(sync_session: Session) -> None:
    finished_at = datetime(2026, 12, 12, 20, 0, tzinfo=UTC)
    winner_group = Group(name="Winner night")
    manual_group = Group(name="Manual add")
    winner_movie = Movie(tmdb_id=920003, title="Winner", media_type="movie")
    manual_movie = Movie(tmdb_id=920004, title="Manual", media_type="movie")
    sync_session.add_all([winner_group, manual_group, winner_movie, manual_movie])
    sync_session.flush()
    sync_session.add_all(
        [
            Lobby(
                type=rules.GROUP_LOBBY,
                group_id=winner_group.id,
                status=rules.FINISHED,
                pool=[winner_movie.id],
                finalists=[winner_movie.id],
                winner_movie_ids=[winner_movie.id],
                finished_at=finished_at,
                version=0,
            ),
            Lobby(
                type=rules.GROUP_LOBBY,
                group_id=manual_group.id,
                status=rules.FINISHED,
                pool=[manual_movie.id],
                finalists=[manual_movie.id],
                winner_movie_ids=[manual_movie.id],
                finished_at=finished_at,
                version=0,
            ),
            GroupMovie(
                group_id=winner_group.id,
                movie_id=winner_movie.id,
                status="up_next",
                source="member",
                added_at=finished_at + timedelta(seconds=1),
            ),
            GroupMovie(
                group_id=manual_group.id,
                movie_id=manual_movie.id,
                status="up_next",
                source="member",
                added_at=finished_at - timedelta(minutes=10),
            ),
        ]
    )
    sync_session.commit()

    updated = sync_session.execute(text(BACKFILL_SQL)).rowcount
    sync_session.commit()

    assert updated == 1
    assert sync_session.scalar(select(GroupMovie.source).where(GroupMovie.group_id == winner_group.id)) == "movie_night"
    assert sync_session.scalar(select(GroupMovie.source).where(GroupMovie.group_id == manual_group.id)) == "member"


def test_backfill_marks_a_host_created_winner_row(sync_session: Session) -> None:
    finished_at = datetime(2026, 12, 12, 20, 0, tzinfo=UTC)
    host = User(username="winner-host", email="winner-host@example.com", password_hash="unused")
    group = Group(name="Host winner")
    movie = Movie(tmdb_id=920008, title="Host pick", media_type="movie")
    sync_session.add_all([host, group, movie])
    sync_session.flush()
    lobby = Lobby(
        type=rules.GROUP_LOBBY,
        group_id=group.id,
        status=rules.FINISHED,
        pool=[movie.id],
        finalists=[movie.id],
        winner_movie_ids=[movie.id],
        finished_at=finished_at,
        version=0,
    )
    sync_session.add(lobby)
    sync_session.flush()
    seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    sync_session.add(seat)
    sync_session.flush()
    lobby.host_participant_id = seat.id
    sync_session.add(
        GroupMovie(
            group_id=group.id,
            movie_id=movie.id,
            suggested_by_id=host.id,
            status="up_next",
            source="member",
            added_at=finished_at + timedelta(seconds=1),
        )
    )
    sync_session.commit()

    updated = sync_session.execute(text(BACKFILL_SQL)).rowcount
    sync_session.commit()

    assert updated == 1
    assert sync_session.scalar(select(GroupMovie.source).where(GroupMovie.group_id == group.id)) == "movie_night"


def test_backfill_respects_the_early_boundary(sync_session: Session) -> None:
    finished_at = datetime(2026, 12, 12, 20, 0, tzinfo=UTC)
    host = User(username="boundary-host", email="boundary-host@example.com", password_hash="unused")
    early_group = Group(name="Early add")
    inside_group = Group(name="Inside window")
    early_movie = Movie(tmdb_id=920009, title="Early", media_type="movie")
    inside_movie = Movie(tmdb_id=920010, title="Inside", media_type="movie")
    sync_session.add_all([host, early_group, inside_group, early_movie, inside_movie])
    sync_session.flush()
    for group, movie, added_at in (
        (early_group, early_movie, finished_at - timedelta(seconds=11)),
        (inside_group, inside_movie, finished_at - timedelta(seconds=9)),
    ):
        lobby = Lobby(
            type=rules.GROUP_LOBBY,
            group_id=group.id,
            status=rules.FINISHED,
            pool=[movie.id],
            finalists=[movie.id],
            winner_movie_ids=[movie.id],
            finished_at=finished_at,
            version=0,
        )
        sync_session.add(lobby)
        sync_session.flush()
        seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
        sync_session.add(seat)
        sync_session.flush()
        lobby.host_participant_id = seat.id
        sync_session.add(
            GroupMovie(
                group_id=group.id,
                movie_id=movie.id,
                suggested_by_id=host.id,
                status="up_next",
                source="member",
                added_at=added_at,
            )
        )
    sync_session.commit()

    updated = sync_session.execute(text(BACKFILL_SQL)).rowcount
    sync_session.commit()

    assert updated == 1
    assert sync_session.scalar(select(GroupMovie.source).where(GroupMovie.group_id == early_group.id)) == "member"
    assert sync_session.scalar(select(GroupMovie.source).where(GroupMovie.group_id == inside_group.id)) == "movie_night"


def test_backfill_leaves_another_members_in_window_add_manual(sync_session: Session) -> None:
    finished_at = datetime(2026, 12, 12, 20, 0, tzinfo=UTC)
    host = User(username="host", email="host@example.com", password_hash="unused")
    member = User(username="member", email="member@example.com", password_hash="unused")
    group = Group(name="Host picks")
    movie = Movie(tmdb_id=920005, title="Contested", media_type="movie")
    sync_session.add_all([host, member, group, movie])
    sync_session.flush()
    lobby = Lobby(
        type=rules.GROUP_LOBBY,
        group_id=group.id,
        status=rules.FINISHED,
        pool=[movie.id],
        finalists=[movie.id],
        winner_movie_ids=[movie.id],
        finished_at=finished_at,
        version=0,
    )
    sync_session.add(lobby)
    sync_session.flush()
    host_seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    sync_session.add(host_seat)
    sync_session.flush()
    lobby.host_participant_id = host_seat.id
    sync_session.add(
        GroupMovie(
            group_id=group.id,
            movie_id=movie.id,
            suggested_by_id=member.id,
            status="up_next",
            source="member",
            added_at=finished_at + timedelta(seconds=1),
        )
    )
    sync_session.commit()

    updated = sync_session.execute(text(BACKFILL_SQL)).rowcount
    sync_session.commit()

    assert updated == 0
    assert sync_session.scalar(select(GroupMovie.source).where(GroupMovie.group_id == group.id)) == "member"


def test_backfill_ignores_late_rows_and_unfinished_lobbies(sync_session: Session) -> None:
    finished_at = datetime(2026, 12, 12, 20, 0, tzinfo=UTC)
    late_group = Group(name="Late add")
    live_group = Group(name="Still playing")
    late_movie = Movie(tmdb_id=920006, title="Late", media_type="movie")
    live_movie = Movie(tmdb_id=920007, title="Live", media_type="movie")
    sync_session.add_all([late_group, live_group, late_movie, live_movie])
    sync_session.flush()
    sync_session.add_all(
        [
            Lobby(
                type=rules.GROUP_LOBBY,
                group_id=late_group.id,
                status=rules.FINISHED,
                pool=[late_movie.id],
                finalists=[late_movie.id],
                winner_movie_ids=[late_movie.id],
                finished_at=finished_at,
                version=0,
            ),
            Lobby(
                type=rules.GROUP_LOBBY,
                group_id=live_group.id,
                status=rules.PLAYING,
                pool=[live_movie.id],
                finalists=[],
                winner_movie_ids=[live_movie.id],
                version=0,
            ),
            GroupMovie(
                group_id=late_group.id,
                movie_id=late_movie.id,
                status="up_next",
                source="member",
                added_at=finished_at + timedelta(minutes=2),
            ),
            GroupMovie(
                group_id=live_group.id,
                movie_id=live_movie.id,
                status="up_next",
                source="member",
                added_at=finished_at + timedelta(seconds=1),
            ),
        ]
    )
    sync_session.commit()

    updated = sync_session.execute(text(BACKFILL_SQL)).rowcount
    sync_session.commit()

    assert updated == 0
    assert sync_session.scalar(select(GroupMovie.source).where(GroupMovie.group_id == late_group.id)) == "member"
    assert sync_session.scalar(select(GroupMovie.source).where(GroupMovie.group_id == live_group.id)) == "member"


async def test_record_group_winner_without_a_host(db_session: AsyncSession) -> None:
    group = Group(name="Friday Film Club")
    movie = Movie(tmdb_id=920002, title="Dune", media_type="movie")
    db_session.add_all([group, movie])
    await db_session.flush()
    lobby = Lobby(
        type=rules.GROUP_LOBBY,
        group_id=group.id,
        status=rules.FINISHED,
        pool=[movie.id],
        finalists=[movie.id],
        winner_movie_ids=[movie.id],
        version=0,
    )
    db_session.add(lobby)
    await db_session.commit()

    await record_group_winner(
        db_session,
        LobbyFinished(lobby_id=lobby.id, group_id=group.id, winner_movie_ids=(movie.id,)),
    )

    group_movie = await db_session.scalar(select(GroupMovie).where(GroupMovie.group_id == group.id))
    assert group_movie is not None
    assert group_movie.suggested_by_id is None


async def test_record_group_winner_with_a_guest_host_has_no_suggester(db_session: AsyncSession) -> None:
    guest = Guest(display_name="Riley")
    group = Group(name="Friday Film Club")
    movie = Movie(tmdb_id=920011, title="Dune", media_type="movie")
    db_session.add_all([guest, group, movie])
    await db_session.flush()
    lobby = Lobby(
        type=rules.GROUP_LOBBY,
        group_id=group.id,
        status=rules.FINISHED,
        pool=[movie.id],
        finalists=[movie.id],
        winner_movie_ids=[movie.id],
        version=0,
    )
    db_session.add(lobby)
    await db_session.flush()
    seat = LobbyParticipant(lobby_id=lobby.id, guest_id=guest.id, display_name=guest.display_name)
    db_session.add(seat)
    await db_session.flush()
    lobby.host_participant_id = seat.id
    await db_session.commit()

    await record_group_winner(
        db_session,
        LobbyFinished(lobby_id=lobby.id, group_id=group.id, winner_movie_ids=(movie.id,)),
    )

    group_movie = await db_session.scalar(select(GroupMovie).where(GroupMovie.group_id == group.id))
    assert group_movie is not None
    assert group_movie.suggested_by_id is None
    assert group_movie.source == "movie_night"


@pytest.mark.parametrize("existing", [False, True])
def test_record_group_winner_sync_locks_movie_before_group(
    sync_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    existing: bool,
) -> None:
    group = Group(name="Friday Film Club")
    movie = Movie(tmdb_id=920020, title="Winner", media_type="movie")
    sync_session.add_all([group, movie])
    sync_session.flush()
    if existing:
        sync_session.add(GroupMovie(group_id=group.id, movie_id=movie.id, source="member"))
        sync_session.commit()
    event = LobbyFinished(lobby_id=uuid4(), group_id=group.id, winner_movie_ids=(movie.id,))
    records = record_sync_locks(sync_session, monkeypatch)

    record_group_winner_sync(sync_session, event)

    assert labels(records) == ["movie", "group"]
    assert "for update of movies" in records[0].statement
    assert "for update of groups" in records[1].statement
    count = sync_session.scalar(select(func.count()).select_from(GroupMovie).where(GroupMovie.group_id == group.id))
    assert count == 1


def test_prepare_save_carries_the_finished_event() -> None:
    lobby = Lobby(
        type=rules.GROUP_LOBBY,
        group_id=uuid4(),
        status=rules.PLAYING,
        pool=[],
        finalists=[],
        version=0,
    )
    before = engine.Game(
        status=rules.PLAYING,
        players=frozenset(),
        ready=frozenset(),
        pool=(),
        pool_index=0,
    )
    after = replace(before, status=rules.FINISHED, winners=(42, 43))

    plan = prepare_save(lobby, before, after, "finish", force=False)

    assert plan.finished == LobbyFinished(
        lobby_id=lobby.id,
        group_id=lobby.group_id,
        winner_movie_ids=(42, 43),
    )
