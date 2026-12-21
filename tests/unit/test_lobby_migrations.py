from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
from alembic.config import Config
from psycopg import sql
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from alembic import command
from app.core.config import Settings
from app.models.lobby import Lobby, LobbyParticipant, LobbyPick
from app.models.movie import Movie
from app.models.user import User
from tests.migrations import load_migration

ROOT = Path(__file__).resolve().parents[2]
DEDUPLICATE_PICKS_SQL = load_migration("000o_lobby_picks_multi").DEDUPLICATE_PICKS_SQL
LEGACY_MOVIE_NIGHT_BACKFILL_SQL = load_migration("000j_group_movie_source").BACKFILL_MOVIE_NIGHT_SOURCES_SQL


def _database_url(settings: Settings, database: str) -> str:
    return (
        make_url(settings.sqlalchemy_url)
        .set(drivername="postgresql", database=database)
        .render_as_string(hide_password=False)
    )


async def test_drop_picks_key_deduplicates_to_lowest_movie_per_participant(
    db_session: AsyncSession,
) -> None:
    users = [
        User(username="migration-a", password_hash="unused"),
        User(username="migration-b", password_hash="unused"),
    ]
    movies = [Movie(tmdb_id=960000 + index, title=f"Movie {index}", media_type="movie") for index in range(3)]
    db_session.add_all([*users, *movies])
    await db_session.flush()
    lobby = Lobby(
        type="open",
        status="final_round",
        pool=[],
        finalists=[movie.id for movie in movies],
        version=0,
    )
    db_session.add(lobby)
    await db_session.flush()
    seats = [LobbyParticipant(lobby_id=lobby.id, user_id=user.id, display_name=user.username) for user in users]
    db_session.add_all(seats)
    await db_session.flush()
    first, second, third = movies
    db_session.add_all(
        [
            LobbyPick(lobby_id=lobby.id, participant_id=seats[0].id, movie_id=third.id),
            LobbyPick(lobby_id=lobby.id, participant_id=seats[0].id, movie_id=first.id),
            LobbyPick(lobby_id=lobby.id, participant_id=seats[1].id, movie_id=second.id),
        ]
    )
    await db_session.flush()

    await db_session.execute(text(DEDUPLICATE_PICKS_SQL))
    await db_session.flush()

    picks = list(await db_session.scalars(select(LobbyPick).where(LobbyPick.lobby_id == lobby.id)))
    assert {(pick.participant_id, pick.movie_id) for pick in picks} == {
        (seats[0].id, first.id),
        (seats[1].id, second.id),
    }


def test_legacy_movie_night_backfill_and_winner_list_migration(test_database: Settings) -> None:
    database_name = f"watchlog_migration_data_{uuid4().hex[:10]}"
    admin_url = _database_url(test_database, "postgres")
    database_url = _database_url(test_database, database_name)
    with psycopg.connect(admin_url, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name)))
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url)
    config.attributes["configure_logging"] = False
    finished_at = datetime(2026, 12, 12, 20, 0, tzinfo=UTC)
    try:
        command.upgrade(config, "000o_lobby_picks_multi")
        with psycopg.connect(database_url, autocommit=True) as connection:
            host_id = connection.execute(
                "INSERT INTO users (username, password_hash) VALUES ('host', 'unused') RETURNING id"
            ).fetchone()[0]
            winner_id = connection.execute(
                "INSERT INTO movies (tmdb_id, title, media_type) VALUES (950001, 'Winner', 'movie') RETURNING id"
            ).fetchone()[0]
            manual_id = connection.execute(
                "INSERT INTO movies (tmdb_id, title, media_type) VALUES (950002, 'Manual', 'movie') RETURNING id"
            ).fetchone()[0]
            group_id = connection.execute(
                "INSERT INTO groups (id, name, description) VALUES (gen_random_uuid(), 'Friday Film Club', 'Weekly') RETURNING id"
            ).fetchone()[0]
            lobby_id = connection.execute(
                """
                INSERT INTO lobbies (id, group_id, type, status, pool, finalists, winner_movie_id, version, finished_at)
                VALUES (gen_random_uuid(), %s::uuid, 'group', 'finished', '[]'::jsonb, %s::jsonb, %s, 0, %s)
                RETURNING id
                """,
                (group_id, f"[{winner_id}]", winner_id, finished_at),
            ).fetchone()[0]
            participant_id = connection.execute(
                """
                INSERT INTO lobby_participants (id, lobby_id, user_id, display_name)
                VALUES (gen_random_uuid(), %s::uuid, %s, 'host')
                RETURNING id
                """,
                (lobby_id, host_id),
            ).fetchone()[0]
            connection.execute(
                "UPDATE lobbies SET host_participant_id = %s WHERE id = %s",
                (participant_id, lobby_id),
            )
            connection.execute(
                """
                INSERT INTO group_movies (id, group_id, movie_id, suggested_by_id, status, source, added_at)
                VALUES
                    (1, %s::uuid, %s, %s, 'up_next', 'member', %s),
                    (2, %s::uuid, %s, %s, 'up_next', 'member', %s)
                """,
                (
                    group_id,
                    winner_id,
                    host_id,
                    finished_at + timedelta(seconds=1),
                    group_id,
                    manual_id,
                    host_id,
                    finished_at - timedelta(minutes=10),
                ),
            )
            connection.execute(LEGACY_MOVIE_NIGHT_BACKFILL_SQL)
            sources = dict(connection.execute("SELECT movie_id, source FROM group_movies").fetchall())
            assert sources == {winner_id: "movie_night", manual_id: "member"}
        command.upgrade(config, "000p_lobby_winners")
        with psycopg.connect(database_url) as connection:
            winner_ids = connection.execute(
                "SELECT winner_movie_ids FROM lobbies WHERE id = %s",
                (lobby_id,),
            ).fetchone()[0]
            assert winner_ids == [winner_id]
        command.upgrade(config, "head")
        with psycopg.connect(database_url) as connection:
            columns = {
                row[0]
                for row in connection.execute(
                    "SELECT column_name FROM information_schema.columns WHERE table_name = 'lobbies'"
                ).fetchall()
            }
            assert "winner_movie_id" not in columns
            winner_ids = connection.execute(
                "SELECT winner_movie_ids FROM lobbies WHERE id = %s",
                (lobby_id,),
            ).fetchone()[0]
            assert winner_ids == [winner_id]
    finally:
        with psycopg.connect(admin_url, autocommit=True) as connection:
            connection.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database_name)))
