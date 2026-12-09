import os
import sys
from pathlib import Path

import psycopg
from alembic.config import Config
from psycopg import sql
from sqlalchemy.engine import make_url

from alembic import command

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import Settings  # noqa: E402

CHECK_DATABASE = f"watchlog_migration_check_{os.getpid()}"


def _database_url(settings: Settings, database: str) -> str:
    return (
        make_url(settings.sqlalchemy_url)
        .set(drivername="postgresql", database=database)
        .render_as_string(hide_password=False)
    )


def _create_database(settings: Settings) -> None:
    with psycopg.connect(_database_url(settings, "postgres"), autocommit=True) as connection:
        connection.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(CHECK_DATABASE)))
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(CHECK_DATABASE)))


def _drop_database(settings: Settings) -> None:
    with psycopg.connect(_database_url(settings, "postgres"), autocommit=True) as connection:
        connection.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(CHECK_DATABASE)))


def _assert_group_role_restored(database_url: str) -> None:
    with psycopg.connect(database_url) as connection:
        column = connection.execute(
            """
            SELECT column_default, is_nullable
            FROM information_schema.columns
            WHERE table_name = 'group_memberships' AND column_name = 'role'
            """
        ).fetchone()
        assert column is not None, "role column was not restored"
        default, nullable = column
        assert default is not None and "member" in default, default
        assert nullable == "NO", nullable
        constraint = connection.execute(
            """
            SELECT pg_get_constraintdef(oid)
            FROM pg_constraint
            WHERE conrelid = 'group_memberships'::regclass
              AND conname = 'ck_group_memberships_role'
            """
        ).fetchone()
        assert constraint is not None, "role check constraint was not restored"
        assert "admin" in constraint[0] and "member" in constraint[0], constraint[0]


def main() -> None:
    settings = Settings()
    _create_database(settings)
    config = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    database_url = _database_url(settings, CHECK_DATABASE)
    config.set_main_option("sqlalchemy.url", database_url)
    config.attributes["configure_logging"] = False
    try:
        command.upgrade(config, "head")
        command.check(config)
        command.downgrade(config, "000b_users_session_epoch")
        _assert_group_role_restored(database_url)
        command.upgrade(config, "head")
        command.check(config)
    finally:
        _drop_database(settings)
    print("migration check passed")


if __name__ == "__main__":
    main()
