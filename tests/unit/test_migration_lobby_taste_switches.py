import uuid

import psycopg
import pytest
from alembic.config import Config
from psycopg import sql
from sqlalchemy.engine import make_url

from alembic import command
from tests.conftest import ROOT, _admin_url


def test_migration_backfills_taste_switches_and_enforces_open_room_constraint(test_settings) -> None:
    database = f"watchlog_migration_pl05_{uuid.uuid4().hex[:12]}"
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

        command.upgrade(config, "head")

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
    finally:
        with psycopg.connect(admin_url, autocommit=True) as connection:
            connection.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database)))
