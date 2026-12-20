from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import psycopg
from sqlalchemy import Engine, event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.guest import Guest
from app.models.movie import Movie
from app.models.personal import GuestSeenEntry, PersonalEntry
from app.models.user import User
from app.services import personal_list
from tests.conftest import _database_url


def _after_first_matching_statement(
    engine: Engine,
    predicate: Callable[[str], bool],
    action: Callable[[], None],
) -> Callable[[], None]:
    armed = True

    def listener(
        connection: object,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        executemany: bool,
    ) -> None:
        nonlocal armed
        if armed and predicate(statement.lower()):
            armed = False
            action()

    event.listen(engine, "after_cursor_execute", listener)

    def remove() -> None:
        event.remove(engine, "after_cursor_execute", listener)

    return remove


async def test_personal_entry_write_recovers_from_a_concurrent_insert(
    db_session: AsyncSession,
    test_database: Settings,
) -> None:
    user = User(username="alice", password_hash="unused")
    movie = Movie(tmdb_id=8801, title="Dune", media_type="movie")
    db_session.add_all([user, movie])
    await db_session.commit()
    inserted: dict[str, int] = {}

    def insert_row() -> None:
        with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
            row = connection.execute(
                """
                INSERT INTO personal_entries (user_id, movie_id, status, score)
                VALUES (%s, %s, 'want_to_watch', NULL)
                RETURNING id
                """,
                (user.id, movie.id),
            ).fetchone()
            assert row is not None
            inserted["id"] = int(row[0])

    remove = _after_first_matching_statement(
        db_session.bind.sync_engine,
        lambda statement: "from personal_entries" in statement and "for update" in statement,
        insert_row,
    )
    try:
        entry = await personal_list.set_personal_entry(db_session, user, movie.id, "watched", 8.5)
    finally:
        remove()

    assert entry.id == inserted["id"]
    assert entry.status == "watched"
    assert entry.score == 8.5
    rows = list(await db_session.scalars(select(PersonalEntry).where(PersonalEntry.user_id == user.id)))
    assert [(row.id, row.status, float(row.score)) for row in rows] == [(inserted["id"], "watched", 8.5)]


async def test_ensure_seen_entry_recovers_from_a_concurrent_append(
    db_session: AsyncSession,
    test_database: Settings,
) -> None:
    user = User(username="alice", password_hash="unused")
    movie = Movie(tmdb_id=8802, title="Arrival", media_type="movie")
    db_session.add_all([user, movie])
    await db_session.commit()
    inserted: dict[str, int] = {}

    def insert_row() -> None:
        with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
            row = connection.execute(
                """
                INSERT INTO personal_entries (user_id, movie_id, status, score)
                VALUES (%s, %s, 'want_to_watch', NULL)
                RETURNING id
                """,
                (user.id, movie.id),
            ).fetchone()
            assert row is not None
            inserted["id"] = int(row[0])

    remove = _after_first_matching_statement(
        db_session.bind.sync_engine,
        lambda statement: "from personal_entries" in statement and "for update" in statement,
        insert_row,
    )
    try:
        entry = await personal_list.ensure_seen_entry(db_session, user.id, movie.id)
    finally:
        remove()

    assert entry.id == inserted["id"]
    assert entry.status == "seen"
    assert entry.score is None
    rows = list(await db_session.scalars(select(PersonalEntry).where(PersonalEntry.user_id == user.id)))
    assert [(row.id, row.status) for row in rows] == [(inserted["id"], "seen")]


async def test_record_guest_seen_entry_recovers_from_a_duplicate_insert(
    db_session: AsyncSession,
    test_database: Settings,
) -> None:
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(hours=1))
    movie = Movie(tmdb_id=8803, title="Heat", media_type="movie")
    db_session.add_all([guest, movie])
    await db_session.commit()
    inserted: dict[str, int] = {}

    def insert_row() -> None:
        with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
            row = connection.execute(
                """
                INSERT INTO guest_seen_entries (guest_id, movie_id)
                VALUES (%s, %s)
                RETURNING id
                """,
                (guest.id, movie.id),
            ).fetchone()
            assert row is not None
            inserted["id"] = int(row[0])

    remove = _after_first_matching_statement(
        db_session.bind.sync_engine,
        lambda statement: "from guest_seen_entries" in statement and "for update" not in statement,
        insert_row,
    )
    try:
        await personal_list.record_guest_seen_entry(db_session, guest.id, movie.id)
    finally:
        remove()

    assert "id" in inserted
    rows = list(await db_session.scalars(select(GuestSeenEntry).where(GuestSeenEntry.guest_id == guest.id)))
    assert [(row.id, row.movie_id) for row in rows] == [(inserted["id"], movie.id)]
