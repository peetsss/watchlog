from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.domain.lobby import engine, rules
from app.models.group import Group, GroupMovie
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.user import User
from app.services.lobby_finished import LobbyFinished, finished_event, record_group_winner
from app.services.lobby_store import prepare_save
from tests.migrations import load_migration

BACKFILL_SQL = load_migration("000j_group_movie_source").BACKFILL_MOVIE_NIGHT_SOURCES_SQL


def _finished_game(winner: int | None) -> engine.Game:
    return engine.Game(
        status=rules.FINISHED,
        players=frozenset(),
        ready=frozenset(),
        pool=(),
        pool_index=0,
        winner=winner,
    )


def test_finished_event_requires_a_group_lobby() -> None:
    lobby = Lobby(type=rules.OPEN_LOBBY, status=rules.FINISHED, pool=[], finalists=[], version=0)

    assert finished_event(lobby, _finished_game(1)) is None


def test_finished_event_requires_a_winner() -> None:
    lobby = Lobby(
        type=rules.GROUP_LOBBY,
        group_id=uuid4(),
        status=rules.FINISHED,
        pool=[],
        finalists=[],
        version=0,
    )

    assert finished_event(lobby, _finished_game(None)) is None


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
    event = LobbyFinished(lobby_id=lobby.id, group_id=group.id, winner_movie_id=movie.id)

    await record_group_winner(db_session, event)
    await record_group_winner(db_session, event)

    count = await db_session.scalar(select(func.count()).select_from(GroupMovie).where(GroupMovie.group_id == group.id))
    group_movie = await db_session.scalar(select(GroupMovie).where(GroupMovie.group_id == group.id))
    assert count == 1
    assert group_movie is not None
    assert group_movie.suggested_by_id == user.id
    assert group_movie.source == "movie_night"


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
                winner_movie_id=winner_movie.id,
                finished_at=finished_at,
                version=0,
            ),
            Lobby(
                type=rules.GROUP_LOBBY,
                group_id=manual_group.id,
                status=rules.FINISHED,
                pool=[manual_movie.id],
                finalists=[manual_movie.id],
                winner_movie_id=manual_movie.id,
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
        winner_movie_id=movie.id,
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
            winner_movie_id=movie.id,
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
        winner_movie_id=movie.id,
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
                winner_movie_id=late_movie.id,
                finished_at=finished_at,
                version=0,
            ),
            Lobby(
                type=rules.GROUP_LOBBY,
                group_id=live_group.id,
                status=rules.PLAYING,
                pool=[live_movie.id],
                finalists=[],
                winner_movie_id=live_movie.id,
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
        winner_movie_id=movie.id,
        version=0,
    )
    db_session.add(lobby)
    await db_session.commit()

    await record_group_winner(
        db_session,
        LobbyFinished(lobby_id=lobby.id, group_id=group.id, winner_movie_id=movie.id),
    )

    group_movie = await db_session.scalar(select(GroupMovie).where(GroupMovie.group_id == group.id))
    assert group_movie is not None
    assert group_movie.suggested_by_id is None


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
    after = replace(before, status=rules.FINISHED, winner=42)

    plan = prepare_save(lobby, before, after, "finish", force=False)

    assert plan.finished == LobbyFinished(
        lobby_id=lobby.id,
        group_id=lobby.group_id,
        winner_movie_id=42,
    )
