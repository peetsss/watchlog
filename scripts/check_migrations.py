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


def main() -> None:
    settings = Settings()
    _create_database(settings)
    config = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", _database_url(settings, CHECK_DATABASE))
    config.attributes["configure_logging"] = False
    try:
        command.upgrade(config, "head")
        command.check(config)
    finally:
        _drop_database(settings)
    print("migration check passed")


if __name__ == "__main__":
    main()
