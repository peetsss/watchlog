import uuid
from collections.abc import Iterator
from contextlib import contextmanager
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
    "bob_probe_g1": (datetime(2026, 1, 1, 3, tzinfo=UTC), datetime(2026, 1, 1, 3, tzinfo=UTC)),
    "bob_g1": (datetime(2026, 1, 1, 4, tzinfo=UTC), datetime(2026, 1, 1, 4, tzinfo=UTC)),
    "bob_g2": (datetime(2026, 1, 1, 5, tzinfo=UTC), datetime(2026, 1, 4, 0, tzinfo=UTC)),
}

GROUP_MOVIE_STATUSES = {
    ("Club 1", "Probe"): "up_next",
    ("Club 1", "Second"): "up_next",
    ("Club 2", "Probe"): "watched",
    ("Club 2", "Second"): "watched",
    ("Club 3", "Probe"): "up_next",
    ("Club 3", "Second"): "watched",
}


@contextmanager
def _migration_target(test_settings) -> Iterator[tuple[Config, str]]:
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
        yield config, database_url
    finally:
        with psycopg.connect(admin_url, autocommit=True) as connection:
            connection.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database)))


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
                title = next(key for key, value in movie_ids.items() if value == movie_id)
                cursor.execute(
                    "INSERT INTO group_movies (group_id, movie_id, status) VALUES (%s, %s, %s) RETURNING id",
                    (group_id, movie_id, GROUP_MOVIE_STATUSES[(name, title)]),
                )
                group_movie_ids[(name, movie_id)] = cursor.fetchone()[0]
        legacy_reviews = [
            ("alice", "Probe", "Club 1", Decimal("8.0"), "g1", False, "alice_g1"),
            ("alice", "Probe", "Club 2", Decimal("9.0"), "g2 spoiler", True, "alice_g2"),
            ("alice", "Probe", "Club 3", Decimal("7.0"), "g3", False, "alice_g3"),
            ("bob", "Probe", "Club 1", Decimal("6.5"), "bob probe", False, "bob_probe_g1"),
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
                ("bob", 1, "watched", Decimal("6.5"), *LEGACY_TIMESTAMPS["bob_probe_g1"]),
                ("bob", 2, "watched", Decimal("8.5"), *LEGACY_TIMESTAMPS["bob_g2"]),
            ]
            statuses = connection.execute(
                """
                SELECT groups.name, movies.tmdb_id, group_movies.status
                FROM group_movies
                JOIN groups ON groups.id = group_movies.group_id
                JOIN movies ON movies.id = group_movies.movie_id
                ORDER BY groups.name, movies.tmdb_id
                """
            ).fetchall()
            assert statuses == [
                ("Club 1", 1, "watched"),
                ("Club 1", 2, "up_next"),
                ("Club 2", 1, "watched"),
                ("Club 2", 2, "up_next"),
                ("Club 3", 1, "watched"),
                ("Club 3", 2, "up_next"),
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
                ("bob", 1, "Club 1", "bob probe", False, *LEGACY_TIMESTAMPS["bob_probe_g1"]),
                ("bob", 2, "Club 1", "", False, *LEGACY_TIMESTAMPS["bob_g1"]),
                ("bob", 2, "Club 2", "bob", True, *LEGACY_TIMESTAMPS["bob_g2"]),
            ]
            connection.execute(
                """
                DELETE FROM group_memberships
                USING users, groups
                WHERE group_memberships.user_id = users.id
                  AND group_memberships.group_id = groups.id
                  AND users.username = 'bob'
                  AND groups.name = 'Club 2'
                """
            )
            connection.execute(
                """
                UPDATE personal_entries
                SET score = 9.5
                FROM users, movies
                WHERE personal_entries.user_id = users.id
                  AND personal_entries.movie_id = movies.id
                  AND users.username = 'alice'
                  AND movies.tmdb_id = 1
                """
            )
            connection.execute(
                """
                INSERT INTO personal_entries (user_id, movie_id, status, score)
                SELECT users.id, movies.id, 'watched', 8.0
                FROM users, movies
                WHERE users.username = 'alice' AND movies.tmdb_id = 2
                """
            )
            connection.commit()

        command.downgrade(config, "000o_personal_list")

        with psycopg.connect(database_url) as connection:
            assert connection.execute("SELECT to_regclass('public.group_comments')").fetchone() == (None,)
            restored = connection.execute(
                """
                SELECT users.username, movies.tmdb_id, groups.name, reviews.score,
                       reviews.comment, reviews.contains_spoilers,
                       reviews.created_at, reviews.updated_at
                FROM reviews
                JOIN group_movies ON group_movies.id = reviews.group_movie_id
                JOIN groups ON groups.id = group_movies.group_id
                JOIN movies ON movies.id = group_movies.movie_id
                JOIN users ON users.id = reviews.user_id
                ORDER BY users.username, movies.tmdb_id, groups.name
                """
            ).fetchall()
            assert restored == [
                ("alice", 1, "Club 1", Decimal("9.5"), "g1", False, *LEGACY_TIMESTAMPS["alice_g1"]),
                ("alice", 1, "Club 2", Decimal("9.5"), "g2 spoiler", True, *LEGACY_TIMESTAMPS["alice_g2"]),
                ("alice", 1, "Club 3", Decimal("9.5"), "g3", False, *LEGACY_TIMESTAMPS["alice_g3"]),
                ("bob", 1, "Club 1", Decimal("6.5"), "bob probe", False, *LEGACY_TIMESTAMPS["bob_probe_g1"]),
                ("bob", 2, "Club 1", Decimal("8.5"), "", False, *LEGACY_TIMESTAMPS["bob_g1"]),
                ("bob", 2, "Club 2", Decimal("8.5"), "bob", True, *LEGACY_TIMESTAMPS["bob_g2"]),
            ]
            connection.execute("DELETE FROM groups WHERE name = 'Club 1'")
            remaining = connection.execute(
                """
                SELECT users.username, movies.tmdb_id, groups.name
                FROM reviews
                JOIN group_movies ON group_movies.id = reviews.group_movie_id
                JOIN groups ON groups.id = group_movies.group_id
                JOIN movies ON movies.id = group_movies.movie_id
                JOIN users ON users.id = reviews.user_id
                ORDER BY users.username, movies.tmdb_id, groups.name
                """
            ).fetchall()
            assert remaining == [
                ("alice", 1, "Club 2"),
                ("alice", 1, "Club 3"),
                ("bob", 2, "Club 2"),
            ]
    finally:
        with psycopg.connect(admin_url, autocommit=True) as connection:
            connection.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database)))


def test_migration_recomputes_group_statuses_from_active_members_only(test_settings) -> None:
    with _migration_target(test_settings) as (config, database_url):
        command.upgrade(config, "000o_personal_list")
        _insert_legacy_reviews(database_url)
        with psycopg.connect(database_url) as connection:
            carol_id = connection.execute(
                "INSERT INTO users (username, password_hash) VALUES ('carol', 'unused') RETURNING id"
            ).fetchone()[0]
            club_one = connection.execute("SELECT id FROM groups WHERE name = 'Club 1'").fetchone()[0]
            connection.execute(
                "INSERT INTO group_memberships (group_id, user_id) VALUES (%s, %s)",
                (club_one, carol_id),
            )
            connection.execute("UPDATE users SET is_active = false WHERE username = 'bob'")
            connection.commit()

        command.upgrade(config, "000p_group_comments")

        with psycopg.connect(database_url) as connection:
            statuses = connection.execute(
                """
                SELECT groups.name, movies.tmdb_id, group_movies.status
                FROM group_movies
                JOIN groups ON groups.id = group_movies.group_id
                JOIN movies ON movies.id = group_movies.movie_id
                ORDER BY groups.name, movies.tmdb_id
                """
            ).fetchall()
            assert statuses == [
                ("Club 1", 1, "up_next"),
                ("Club 1", 2, "up_next"),
                ("Club 2", 1, "watched"),
                ("Club 2", 2, "up_next"),
                ("Club 3", 1, "watched"),
                ("Club 3", 2, "up_next"),
            ]
            bob_entries = connection.execute(
                """
                SELECT COUNT(*)
                FROM personal_entries
                JOIN users ON users.id = personal_entries.user_id
                WHERE users.username = 'bob'
                """
            ).fetchone()[0]
            assert bob_entries == 2


def test_migration_backfills_review_from_departed_member_and_restores_it(test_settings) -> None:
    created_at = datetime(2026, 1, 5, 0, tzinfo=UTC)
    updated_at = datetime(2026, 1, 6, 0, tzinfo=UTC)
    with _migration_target(test_settings) as (config, database_url):
        command.upgrade(config, "000o_personal_list")
        with psycopg.connect(database_url) as connection:
            movie_id = connection.execute(
                "INSERT INTO movies (tmdb_id, title, media_type) VALUES (501, 'Departed', 'movie') RETURNING id"
            ).fetchone()[0]
            user_id = connection.execute(
                "INSERT INTO users (username, password_hash) VALUES ('gone', 'unused') RETURNING id"
            ).fetchone()[0]
            group_id = connection.execute(
                "INSERT INTO groups (id, name) VALUES (%s, 'Club') RETURNING id", (uuid.uuid4(),)
            ).fetchone()[0]
            group_movie_id = connection.execute(
                "INSERT INTO group_movies (group_id, movie_id, status) VALUES (%s, %s, 'up_next') RETURNING id",
                (group_id, movie_id),
            ).fetchone()[0]
            connection.execute(
                """
                INSERT INTO reviews
                    (group_movie_id, user_id, score, comment, contains_spoilers, created_at, updated_at)
                VALUES (%s, %s, 8.0, 'left the group', true, %s, %s)
                """,
                (group_movie_id, user_id, created_at, updated_at),
            )
            connection.commit()

        command.upgrade(config, "000p_group_comments")

        with psycopg.connect(database_url) as connection:
            personal = connection.execute(
                """
                SELECT users.username, movies.tmdb_id, personal_entries.status, personal_entries.score,
                       personal_entries.created_at, personal_entries.updated_at
                FROM personal_entries
                JOIN users ON users.id = personal_entries.user_id
                JOIN movies ON movies.id = personal_entries.movie_id
                """
            ).fetchall()
            assert personal == [("gone", 501, "watched", Decimal("8.0"), created_at, updated_at)]
            comments = connection.execute(
                """
                SELECT users.username, movies.tmdb_id, group_comments.comment,
                       group_comments.contains_spoilers, group_comments.created_at, group_comments.updated_at
                FROM group_comments
                JOIN group_movies ON group_movies.id = group_comments.group_movie_id
                JOIN movies ON movies.id = group_movies.movie_id
                JOIN users ON users.id = group_comments.user_id
                """
            ).fetchall()
            assert comments == [("gone", 501, "left the group", True, created_at, updated_at)]

        command.downgrade(config, "000o_personal_list")

        with psycopg.connect(database_url) as connection:
            restored = connection.execute(
                """
                SELECT users.username, movies.tmdb_id, reviews.score, reviews.comment,
                       reviews.contains_spoilers, reviews.created_at, reviews.updated_at
                FROM reviews
                JOIN group_movies ON group_movies.id = reviews.group_movie_id
                JOIN movies ON movies.id = group_movies.movie_id
                JOIN users ON users.id = reviews.user_id
                """
            ).fetchall()
            assert restored == [("gone", 501, Decimal("8.0"), "left the group", True, created_at, updated_at)]


def test_migration_downgrade_skips_cleared_or_deleted_personal_entries(test_settings) -> None:
    timestamps = [
        (datetime(2026, 2, 1, 0, tzinfo=UTC), datetime(2026, 2, 1, 0, tzinfo=UTC)),
        (datetime(2026, 2, 2, 0, tzinfo=UTC), datetime(2026, 2, 2, 0, tzinfo=UTC)),
        (datetime(2026, 2, 3, 0, tzinfo=UTC), datetime(2026, 2, 3, 0, tzinfo=UTC)),
    ]
    with _migration_target(test_settings) as (config, database_url):
        command.upgrade(config, "000o_personal_list")
        with psycopg.connect(database_url) as connection:
            user_id = connection.execute(
                "INSERT INTO users (username, password_hash) VALUES ('alice', 'unused') RETURNING id"
            ).fetchone()[0]
            group_id = connection.execute(
                "INSERT INTO groups (id, name) VALUES (%s, 'Club') RETURNING id", (uuid.uuid4(),)
            ).fetchone()[0]
            for tmdb_id, title, comment, timestamp in zip(
                (601, 602, 603),
                ("Cleared", "Deleted", "Kept"),
                ("cleared comment", "deleted comment", "kept comment"),
                timestamps,
                strict=True,
            ):
                movie_id = connection.execute(
                    "INSERT INTO movies (tmdb_id, title, media_type) VALUES (%s, %s, 'movie') RETURNING id",
                    (tmdb_id, title),
                ).fetchone()[0]
                group_movie_id = connection.execute(
                    "INSERT INTO group_movies (group_id, movie_id, status) VALUES (%s, %s, 'up_next') RETURNING id",
                    (group_id, movie_id),
                ).fetchone()[0]
                connection.execute(
                    """
                    INSERT INTO reviews
                        (group_movie_id, user_id, score, comment, contains_spoilers, created_at, updated_at)
                    VALUES (%s, %s, 8.0, %s, false, %s, %s)
                    """,
                    (group_movie_id, user_id, comment, timestamp[0], timestamp[1]),
                )
            connection.commit()

        command.upgrade(config, "000p_group_comments")

        with psycopg.connect(database_url) as connection:
            connection.execute(
                """
                UPDATE personal_entries
                SET status = 'seen', score = NULL
                FROM movies
                WHERE personal_entries.movie_id = movies.id AND movies.tmdb_id = 601
                """
            )
            connection.execute(
                """
                DELETE FROM personal_entries
                USING movies
                WHERE personal_entries.movie_id = movies.id AND movies.tmdb_id = 602
                """
            )
            connection.commit()

        command.downgrade(config, "000o_personal_list")

        with psycopg.connect(database_url) as connection:
            restored = connection.execute(
                """
                SELECT users.username, movies.tmdb_id, reviews.score, reviews.comment,
                       reviews.contains_spoilers, reviews.created_at, reviews.updated_at
                FROM reviews
                JOIN group_movies ON group_movies.id = reviews.group_movie_id
                JOIN movies ON movies.id = group_movies.movie_id
                JOIN users ON users.id = reviews.user_id
                """
            ).fetchall()
            assert restored == [
                ("alice", 603, Decimal("8.0"), "kept comment", False, timestamps[2][0], timestamps[2][1]),
            ]
