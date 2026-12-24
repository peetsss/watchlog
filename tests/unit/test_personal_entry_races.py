import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import psycopg
import pytest
from fastapi import FastAPI
from sqlalchemy import Engine, event, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.group import Group, GroupMembership, GroupMovie
from app.models.guest import Guest
from app.models.movie import Movie
from app.models.personal import GuestSeenEntry, PersonalEntry
from app.models.user import User
from app.services import groups, personal_list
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


def _gate_personal_lock_groups(monkeypatch: pytest.MonkeyPatch) -> tuple[asyncio.Event, asyncio.Event]:
    ready = asyncio.Event()
    release = asyncio.Event()
    original = personal_list.lock_groups

    async def gated(db: AsyncSession, group_ids: list[UUID]) -> list[UUID]:
        ready.set()
        await asyncio.wait_for(release.wait(), timeout=5)
        return await original(db, group_ids)

    monkeypatch.setattr(personal_list, "lock_groups", gated)
    return ready, release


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
        entry = await personal_list.ensure_seen_entry_locked(db_session, user.id, movie.id)
    finally:
        remove()

    assert entry.id == inserted["id"]
    assert entry.status == "seen"
    assert entry.score is None
    rows = list(await db_session.scalars(select(PersonalEntry).where(PersonalEntry.user_id == user.id)))
    assert [(row.id, row.status) for row in rows] == [(inserted["id"], "seen")]


async def test_set_personal_entry_recovers_from_a_concurrent_insert(
    db_session: AsyncSession,
    test_database: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = User(username="alice", password_hash="unused")
    movie = Movie(tmdb_id=8804, title="Dune", media_type="movie")
    db_session.add_all([user, movie])
    await db_session.commit()
    inserted: dict[str, int] = {}

    async def unlocked_user(db: AsyncSession, user_id: int) -> None:
        return None

    async def unlocked_movie(db: AsyncSession, movie_id: int) -> Movie | None:
        return await db.get(Movie, movie_id)

    monkeypatch.setattr(personal_list.locks, "lock_user", unlocked_user)
    monkeypatch.setattr(personal_list.locks, "lock_movie", unlocked_movie)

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
    assert (entry.status, entry.score) == ("watched", 8.5)
    rows = list(await db_session.scalars(select(PersonalEntry).where(PersonalEntry.user_id == user.id)))
    assert [(row.id, row.status, row.score) for row in rows] == [(inserted["id"], "watched", Decimal("8.5"))]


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
        await personal_list.record_guest_seen_entry_locked(db_session, guest.id, movie.id)
    finally:
        remove()

    assert "id" in inserted
    rows = list(await db_session.scalars(select(GuestSeenEntry).where(GuestSeenEntry.guest_id == guest.id)))
    assert [(row.id, row.movie_id) for row in rows] == [(inserted["id"], movie.id)]


class UnexpectedTmdbClient:
    async def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object] | None:
        raise AssertionError("existing local movie should not call TMDB")


async def test_personal_write_serializes_with_concurrent_join(
    db_session: AsyncSession,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alice = User(username="alice", password_hash="unused")
    bob = User(username="bob", password_hash="unused")
    group = Group(name="Friday Film Club")
    movie = Movie(tmdb_id=8810, title="Dune", media_type="movie")
    db_session.add_all([alice, bob, group, movie])
    await db_session.flush()
    db_session.add_all(
        [
            GroupMembership(group_id=group.id, user_id=bob.id),
            GroupMovie(group_id=group.id, movie_id=movie.id, status="watched"),
            PersonalEntry(user_id=bob.id, movie_id=movie.id, status="watched", score=8),
        ]
    )
    await db_session.commit()
    ready, release = _gate_personal_lock_groups(monkeypatch)
    task = asyncio.create_task(personal_list.set_personal_entry(db_session, alice, movie.id, "watched", 8))
    await asyncio.wait_for(ready.wait(), timeout=5)
    async with app.state.sessionmaker() as other:
        await other.execute(text("SET LOCAL lock_timeout = '100ms'"))
        with pytest.raises(DBAPIError):
            await groups.join_group(other, alice, group.id, require_verified=False)
        await other.rollback()
    release.set()
    entry = await task
    assert (entry.status, entry.score) == ("watched", 8.0)
    await db_session.commit()
    async with app.state.sessionmaker() as other:
        await groups.join_group(other, alice, group.id, require_verified=False)
        await other.commit()
    stored = await db_session.scalar(
        select(GroupMovie).where(GroupMovie.group_id == group.id, GroupMovie.movie_id == movie.id)
    )
    assert stored is not None
    await db_session.refresh(stored)
    assert stored.status == "watched"


async def test_personal_write_serializes_with_concurrent_add_film(
    db_session: AsyncSession,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alice = User(username="alice", password_hash="unused")
    bob = User(username="bob", password_hash="unused")
    group = Group(name="Friday Film Club")
    movie = Movie(tmdb_id=8811, title="Arrival", media_type="movie")
    db_session.add_all([alice, bob, group, movie])
    await db_session.flush()
    db_session.add_all(
        [
            GroupMembership(group_id=group.id, user_id=alice.id),
            GroupMembership(group_id=group.id, user_id=bob.id),
            PersonalEntry(user_id=bob.id, movie_id=movie.id, status="watched", score=8),
        ]
    )
    await db_session.commit()
    ready, release = _gate_personal_lock_groups(monkeypatch)
    task = asyncio.create_task(personal_list.set_personal_entry(db_session, alice, movie.id, "watched", 8))
    await asyncio.wait_for(ready.wait(), timeout=5)
    async with app.state.sessionmaker() as other:
        await other.execute(text("SET LOCAL lock_timeout = '100ms'"))
        with pytest.raises(DBAPIError):
            await groups.add_film(
                other,
                bob,
                group,
                movie.tmdb_id or 0,
                movie.media_type,
                UnexpectedTmdbClient(),
            )
        await other.rollback()
    release.set()
    entry = await task
    assert (entry.status, entry.score) == ("watched", 8.0)
    await db_session.commit()
    async with app.state.sessionmaker() as other:
        await groups.add_film(
            other,
            bob,
            group,
            movie.tmdb_id or 0,
            movie.media_type,
            UnexpectedTmdbClient(),
        )
        await other.commit()
    stored = await db_session.scalar(
        select(GroupMovie).where(GroupMovie.group_id == group.id, GroupMovie.movie_id == movie.id)
    )
    assert stored is not None
    await db_session.refresh(stored)
    assert stored.status == "watched"
