import uuid

import psycopg
import pytest

from alembic import command
from tests.migrations import migration_target


def test_migration_creates_guest_seen_log_with_unique_and_cascades(test_settings) -> None:
    with migration_target(test_settings, prefix="watchlog_migration_pl05t") as (config, database_url):
        command.upgrade(config, "000s_group_comments")
        with psycopg.connect(database_url) as connection:
            guest_ids = [
                connection.execute(
                    "INSERT INTO guests (id, display_name, expires_at) VALUES (%s, %s, now() + interval '1 hour') RETURNING id",
                    (uuid.uuid4(), f"Guest {index}"),
                ).fetchone()[0]
                for index in range(2)
            ]
            movie_ids = [
                connection.execute(
                    "INSERT INTO movies (tmdb_id, title, media_type) VALUES (%s, %s, 'movie') RETURNING id",
                    (992000 + index, f"Movie {index}"),
                ).fetchone()[0]
                for index in range(2)
            ]
            connection.commit()

        command.upgrade(config, "000t_guest_seen_log")

        with psycopg.connect(database_url) as connection:
            connection.execute(
                "INSERT INTO guest_seen_entries (guest_id, movie_id) VALUES (%s, %s), (%s, %s)",
                (guest_ids[0], movie_ids[0], guest_ids[1], movie_ids[1]),
            )
            connection.commit()
            with pytest.raises(psycopg.errors.UniqueViolation):
                connection.execute(
                    "INSERT INTO guest_seen_entries (guest_id, movie_id) VALUES (%s, %s)",
                    (guest_ids[0], movie_ids[0]),
                )
            connection.rollback()

            connection.execute("DELETE FROM guests WHERE id = %s", (guest_ids[0],))
            assert connection.execute("SELECT guest_id, movie_id FROM guest_seen_entries ORDER BY id").fetchall() == [
                (guest_ids[1], movie_ids[1])
            ]
            connection.execute("DELETE FROM movies WHERE id = %s", (movie_ids[1],))
            assert connection.execute("SELECT COUNT(*) FROM guest_seen_entries").fetchone()[0] == 0
            connection.commit()

        command.downgrade(config, "000s_group_comments")
        with psycopg.connect(database_url) as connection:
            assert connection.execute("SELECT to_regclass('public.guest_seen_entries')").fetchone() == (None,)
