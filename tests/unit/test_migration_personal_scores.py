import uuid
from datetime import UTC, datetime
from decimal import Decimal

import psycopg
from alembic.config import Config
from psycopg import sql
from sqlalchemy.engine import make_url

from alembic import command
from tests.conftest import ROOT, _admin_url

LEGACY_TIMESTAMPS = {
    "alice_g1": (datetime(2026, 1, 1, 0, tzinfo=UTC), datetime(2026, 1, 2, 0, tzinfo=UTC)),
    "alice_g2": (datetime(2026, 1, 1, 1, tzinfo=UTC), datetime(2026, 1, 3, 0, tzinfo=UTC)),
    "alice_g3": (datetime(2026, 1, 1, 2, tzinfo=UTC), datetime(2026, 1, 3, 0, tzinfo=UTC)),
    "bob_g1": (datetime(2026, 1, 1, 3, tzinfo=UTC), datetime(2026, 1, 1, 3, tzinfo=UTC)),
    "bob_g2": (datetime(2026, 1, 1, 4, tzinfo=UTC), datetime(2026, 1, 4, 0, tzinfo=UTC)),
}


def _insert_legacy_reviews(database_url: str) -> None:
    with psycopg.connect(database_url) as connection:
        cursor = connection.cursor()
        movie_ids = {}
        for tmdb_id, title in ((1, "Probe"), (2, "Second")):
            cursor.execute(
                "INSERT INTO movies (tmdb_id, title, media_type) VALUES (%s, %s, 'movie') RETURNING id",
                (tmdb_id, title),
            )
            movie_ids[title] = cursor.fetchone()[0]
        user_ids = {}
        for username in ("alice", "bob"):
            cursor.execute(
                "INSERT INTO users (username, password_hash) VALUES (%s, 'unused') RETURNING id",
                (username,),
            )
            user_ids[username] = cursor.fetchone()[0]
        group_ids = {}
        group_movie_ids = {}
        for index in (1, 2, 3):
            name = f"Club {index}"
            cursor.execute("INSERT INTO groups (id, name) VALUES (%s, %s) RETURNING id", (uuid.uuid4(), name))
            group_id = cursor.fetchone()[0]
            group_ids[name] = group_id
            for username in ("alice", "bob"):
                cursor.execute(
                    "INSERT INTO group_memberships (group_id, user_id) VALUES (%s, %s)",
                    (group_id, user_ids[username]),
                )
            for movie_id in movie_ids.values():
                cursor.execute(
                    "INSERT INTO group_movies (group_id, movie_id, status) VALUES (%s, %s, 'watched') RETURNING id",
                    (group_id, movie_id),
                )
                group_movie_ids[(name, movie_id)] = cursor.fetchone()[0]
        legacy_reviews = [
            ("alice", "Probe", "Club 1", Decimal("8.0"), "g1", False, "alice_g1"),
            ("alice", "Probe", "Club 2", Decimal("9.0"), "g2 spoiler", True, "alice_g2"),
            ("alice", "Probe", "Club 3", Decimal("7.0"), "g3", False, "alice_g3"),
            ("bob", "Second", "Club 1", Decimal("6.0"), "", False, "bob_g1"),
            ("bob", "Second", "Club 2", Decimal("8.5"), "bob", True, "bob_g2"),
        ]
        for username, title, group_name, score, comment, spoilers, timestamp_key in legacy_reviews:
            created_at, updated_at = LEGACY_TIMESTAMPS[timestamp_key]
            cursor.execute(
                """
                INSERT INTO reviews
                    (group_movie_id, user_id, score, comment, contains_spoilers, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    group_movie_ids[(group_name, movie_ids[title])],
                    user_ids[username],
                    score,
                    comment,
                    spoilers,
                    created_at,
                    updated_at,
                ),
            )
        connection.commit()


def test_migration_backfills_latest_personal_scores_and_group_comments(test_settings) -> None:
    database = f"watchlog_migration_pl03_{uuid.uuid4().hex[:12]}"
    admin_url = _admin_url(test_settings)
    with psycopg.connect(admin_url, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
    database_url = (
        make_url(test_settings.sqlalchemy_url)
        .set(drivername="postgresql", database=database)
        .render_as_string(hide_password=False)
    )
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url)
    config.attributes["configure_logging"] = False
    try:
        command.upgrade(config, "000o_personal_list")
        _insert_legacy_reviews(database_url)

        command.upgrade(config, "000p_group_comments")

        with psycopg.connect(database_url) as connection:
            assert connection.execute("SELECT to_regclass('public.reviews')").fetchone() == (None,)
            personal = connection.execute(
                """
                SELECT users.username, movies.tmdb_id, personal_entries.status,
                       personal_entries.score, personal_entries.created_at, personal_entries.updated_at
                FROM personal_entries
                JOIN users ON users.id = personal_entries.user_id
                JOIN movies ON movies.id = personal_entries.movie_id
                ORDER BY users.username, movies.tmdb_id
                """
            ).fetchall()
            assert personal == [
                ("alice", 1, "watched", Decimal("7.0"), *LEGACY_TIMESTAMPS["alice_g3"]),
                ("bob", 2, "watched", Decimal("8.5"), *LEGACY_TIMESTAMPS["bob_g2"]),
            ]
            comments = connection.execute(
                """
                SELECT users.username, movies.tmdb_id, groups.name,
                       group_comments.comment, group_comments.contains_spoilers,
                       group_comments.created_at, group_comments.updated_at
                FROM group_comments
                JOIN group_movies ON group_movies.id = group_comments.group_movie_id
                JOIN groups ON groups.id = group_movies.group_id
                JOIN movies ON movies.id = group_movies.movie_id
                JOIN users ON users.id = group_comments.user_id
                ORDER BY users.username, movies.tmdb_id, groups.name
                """
            ).fetchall()
            assert comments == [
                ("alice", 1, "Club 1", "g1", False, *LEGACY_TIMESTAMPS["alice_g1"]),
                ("alice", 1, "Club 2", "g2 spoiler", True, *LEGACY_TIMESTAMPS["alice_g2"]),
                ("alice", 1, "Club 3", "g3", False, *LEGACY_TIMESTAMPS["alice_g3"]),
                ("bob", 2, "Club 1", "", False, *LEGACY_TIMESTAMPS["bob_g1"]),
                ("bob", 2, "Club 2", "bob", True, *LEGACY_TIMESTAMPS["bob_g2"]),
            ]

        command.downgrade(config, "000o_personal_list")

        with psycopg.connect(database_url) as connection:
            assert connection.execute("SELECT to_regclass('public.group_comments')").fetchone() == (None,)
            restored = connection.execute(
                """
                SELECT users.username, movies.tmdb_id, groups.name, reviews.score,
                       reviews.comment, reviews.contains_spoilers
                FROM reviews
                JOIN group_movies ON group_movies.id = reviews.group_movie_id
                JOIN groups ON groups.id = group_movies.group_id
                JOIN movies ON movies.id = group_movies.movie_id
                JOIN users ON users.id = reviews.user_id
                ORDER BY users.username, movies.tmdb_id, groups.name
                """
            ).fetchall()
            assert restored == [
                ("alice", 1, "Club 1", Decimal("7.0"), "g1", False),
                ("alice", 1, "Club 2", Decimal("7.0"), "g2 spoiler", True),
                ("alice", 1, "Club 3", Decimal("7.0"), "g3", False),
                ("bob", 2, "Club 1", Decimal("8.5"), "", False),
                ("bob", 2, "Club 2", Decimal("8.5"), "bob", True),
                ("bob", 2, "Club 3", Decimal("8.5"), "", False),
            ]
            connection.execute("DELETE FROM groups WHERE name = 'Club 1'")
            remaining = connection.execute(
                """
                SELECT users.username, groups.name
                FROM reviews
                JOIN group_movies ON group_movies.id = reviews.group_movie_id
                JOIN groups ON groups.id = group_movies.group_id
                JOIN users ON users.id = reviews.user_id
                ORDER BY users.username, groups.name
                """
            ).fetchall()
            assert remaining == [
                ("alice", "Club 2"),
                ("alice", "Club 3"),
                ("bob", "Club 2"),
                ("bob", "Club 3"),
            ]
    finally:
        with psycopg.connect(admin_url, autocommit=True) as connection:
            connection.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database)))
