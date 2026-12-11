import argparse
import sys
from pathlib import Path
from typing import Final

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import Settings  # noqa: E402

SOURCE_DATABASE: Final[str] = "watchlog_db"
TARGET_DATABASE: Final[str] = "watchlog_v2"
SOURCE_TABLE: Final[str] = "movies_movie"
TARGET_TABLE: Final[str] = "movies"

MOVIE_COLUMNS: Final[tuple[str, ...]] = (
    "id",
    "tmdb_id",
    "imdb_id",
    "title",
    "original_title",
    "media_type",
    "description",
    "tagline",
    "status",
    "runtime",
    "release_date",
    "adult",
    "genres",
    "keywords",
    "director",
    "writers",
    "actors",
    "country",
    "original_language",
    "spoken_languages",
    "production_companies",
    "poster_path",
    "backdrop_path",
    "awards",
    "revenue",
    "budget",
    "tmdb_score",
    "vote_count",
    "popularity",
    "imdb_score",
    "rottentomato_score",
    "metacritic_score",
    "filmweb_score",
    "imdb_url",
    "rottentomato_url",
    "metacritic_url",
    "filmweb_url",
    "homepage",
)


def _database_url(settings: Settings, database: str) -> str:
    return (
        make_url(settings.sqlalchemy_url)
        .set(drivername="postgresql", database=database)
        .render_as_string(hide_password=False)
    )


def _table(name: str) -> sql.Composed:
    return sql.SQL("{}.{}").format(sql.Identifier("public"), sql.Identifier(name))


def _copy(source: psycopg.Connection, target: psycopg.Connection, source_table: str) -> None:
    select_columns = sql.SQL(", ").join(sql.Identifier(column) for column in MOVIE_COLUMNS)
    export = sql.SQL("COPY (SELECT {} FROM {}) TO STDOUT WITH (FORMAT csv)").format(
        select_columns,
        _table(source_table),
    )
    insert_columns = sql.SQL(", ").join(sql.Identifier(column) for column in MOVIE_COLUMNS)
    import_statement = sql.SQL("COPY {} ({}) FROM STDIN WITH (FORMAT csv)").format(
        _table(TARGET_TABLE),
        insert_columns,
    )

    with source.cursor() as source_cursor, target.cursor() as target_cursor:
        with source_cursor.copy(export) as copy_out, target_cursor.copy(import_statement) as copy_in:
            while chunk := copy_out.read():
                copy_in.write(chunk)
    target.commit()


def _counts(connection: psycopg.Connection, table: str) -> int:
    query = sql.SQL("SELECT count(*) FROM {}").format(_table(table))
    row = connection.execute(query).fetchone()
    if row is None:
        raise RuntimeError(f"Could not count {table}")
    return int(row[0])


def _verify(source: psycopg.Connection, target: psycopg.Connection, source_table: str) -> None:
    source_count = _counts(source, source_table)
    target_count = _counts(target, TARGET_TABLE)
    print(f"source: {source_count} movies")
    print(f"target: {target_count} movies")

    if source_count != target_count:
        raise SystemExit("verification failed: row counts differ")
    print("verification passed; run `just embed` to rebuild the vectors")


def main() -> None:
    parser = argparse.ArgumentParser(description="Copy the movie catalog into the new schema.")
    parser.add_argument("--source-db", default=SOURCE_DATABASE)
    parser.add_argument("--target-db", default=TARGET_DATABASE)
    parser.add_argument("--source-table", default=SOURCE_TABLE)
    parser.add_argument("--truncate", action="store_true", help="Clear the target movies table before copying.")
    args = parser.parse_args()

    settings = Settings()
    if args.source_db == args.target_db:
        raise SystemExit("Source and target databases must differ")
    if args.target_db in {"watchlog_db", "watchlog_test"}:
        raise SystemExit(f"Refusing to copy movies into {args.target_db}")

    source_url = _database_url(settings, args.source_db)
    target_url = _database_url(settings, args.target_db)

    with psycopg.connect(source_url) as source, psycopg.connect(target_url) as target:
        if args.truncate:
            target.execute(sql.SQL("TRUNCATE TABLE {} RESTART IDENTITY CASCADE").format(_table(TARGET_TABLE)))
            target.commit()
        else:
            existing = _counts(target, TARGET_TABLE)
            if existing:
                raise SystemExit(f"{args.target_db}.{TARGET_TABLE} already has {existing} rows; pass --truncate")

        print(f"copying {args.source_db}.{args.source_table} -> {args.target_db}.{TARGET_TABLE}")
        _copy(source, target, args.source_table)
        target.execute(
            sql.SQL(
                "SELECT setval(pg_get_serial_sequence(%s, 'id'), COALESCE(MAX(id), 1), MAX(id) IS NOT NULL) FROM {}"
            ).format(_table(TARGET_TABLE)),
            ("public.movies",),
        )
        target.execute(sql.SQL("ANALYZE {}").format(_table(TARGET_TABLE)))
        target.commit()

        _verify(source, target, args.source_table)


if __name__ == "__main__":
    main()
