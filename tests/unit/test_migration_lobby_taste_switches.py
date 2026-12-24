import uuid

import psycopg
import pytest

from alembic import command
from tests.migrations import migration_target


def test_migration_backfills_taste_switches_and_downgrades(test_settings) -> None:
    with migration_target(test_settings, prefix="watchlog_migration_pl05") as (config, database_url):
        command.upgrade(config, "000t_guest_seen_log")
        group_id = uuid.uuid4()
        with psycopg.connect(database_url) as connection:
            connection.execute("INSERT INTO groups (id, name) VALUES (%s, %s)", (group_id, "Friday Film Club"))
            connection.execute(
                "INSERT INTO lobbies (id, group_id, type, status) VALUES (%s, %s, 'group', 'ready')",
                (uuid.uuid4(), group_id),
            )
            connection.execute(
                "INSERT INTO lobbies (id, group_id, type, status) VALUES (%s, NULL, 'open', 'ready')",
                (uuid.uuid4(),),
            )
            connection.commit()

        command.upgrade(config, "000u_lobby_taste_switches")

        with psycopg.connect(database_url) as connection:
            switches = connection.execute(
                "SELECT type, use_group_taste, use_member_taste FROM lobbies ORDER BY type"
            ).fetchall()
            assert switches == [
                ("group", True, True),
                ("open", False, True),
            ]
            with pytest.raises(psycopg.errors.CheckViolation, match="ck_lobbies_open_group_taste"):
                connection.execute("UPDATE lobbies SET use_group_taste = true WHERE type = 'open'")
            connection.rollback()

        command.downgrade(config, "000t_guest_seen_log")
        with psycopg.connect(database_url) as connection:
            columns = connection.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_name = 'lobbies' AND column_name IN ('use_group_taste', 'use_member_taste')
                """
            ).fetchall()
            assert columns == []
            constraints = connection.execute(
                "SELECT conname FROM pg_constraint WHERE conname = 'ck_lobbies_open_group_taste'"
            ).fetchall()
            assert constraints == []
            assert connection.execute("SELECT COUNT(*) FROM lobbies").fetchone()[0] == 2

        command.upgrade(config, "000u_lobby_taste_switches")
        with psycopg.connect(database_url) as connection:
            switches = connection.execute(
                "SELECT type, use_group_taste, use_member_taste FROM lobbies ORDER BY type"
            ).fetchall()
            assert switches == [
                ("group", True, True),
                ("open", False, True),
            ]
