from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.tmdb import AsyncMovieClient
from app.core.errors import AppError
from app.models.group import Group, GroupMembership, GroupMovie
from app.models.movie import Movie
from app.models.personal import (
    PERSONAL_SEEN,
    PERSONAL_WANT_TO_WATCH,
    PERSONAL_WATCHED,
    GuestSeenEntry,
)
from app.models.personal import PersonalEntry as PersonalEntryRecord
from app.models.user import User
from app.schemas.movies import MovieSummary
from app.schemas.personal_list import PersonalEntry, PersonalEntryList, PersonalEntryWrite, PersonalStatus
from app.services import locks
from app.services.group_status import lock_groups, recompute_locked_groups
from app.services.movies import (
    fetch_movie_details,
    find_movie_by_tmdb,
    get_or_create_movie_from_details,
)
from app.services.scores import round_score, score_decimal

MEDIA_TYPES: frozenset[str] = frozenset({"movie", "series"})


def normalize_entry_state(status: str, score: float | None) -> tuple[PersonalStatus, Decimal | None]:
    try:
        payload = PersonalEntryWrite(status=status, score=score)
    except ValidationError as exc:
        raise AppError("Invalid personal list entry.", code="invalid_request", status_code=422) from exc
    return payload.status, score_decimal(payload.score) if payload.score is not None else None


def _entry_schema(entry: PersonalEntryRecord, movie: Movie) -> PersonalEntry:
    return PersonalEntry(
        id=entry.id,
        movie=MovieSummary.model_validate(movie),
        status=entry.status,
        score=round_score(entry.score),
        created_at=entry.created_at,
        updated_at=entry.updated_at,
    )


async def _find_entry(
    db: AsyncSession, user_id: int, movie_id: int, *, lock: bool = False
) -> PersonalEntryRecord | None:
    statement = select(PersonalEntryRecord).where(
        PersonalEntryRecord.user_id == user_id,
        PersonalEntryRecord.movie_id == movie_id,
    )
    if lock:
        statement = statement.with_for_update()
    return await db.scalar(statement)


async def _insert_entry(
    db: AsyncSession,
    user_id: int,
    movie_id: int,
    status: PersonalStatus,
    score: Decimal | None,
    now: datetime,
) -> PersonalEntryRecord:
    entry = PersonalEntryRecord(
        user_id=user_id,
        movie_id=movie_id,
        status=status,
        score=score,
        created_at=now,
        updated_at=now,
    )
    try:
        async with db.begin_nested():
            db.add(entry)
            await db.flush()
    except IntegrityError:
        existing = await _find_entry(db, user_id, movie_id, lock=True)
        if existing is None:
            raise
        return existing
    return entry


async def _write_entry(
    db: AsyncSession,
    user_id: int,
    movie_id: int,
    normalized_status: PersonalStatus,
    score_value: Decimal | None,
) -> PersonalEntryRecord:
    now = datetime.now(UTC)
    entry = await _find_entry(db, user_id, movie_id, lock=True)
    if entry is not None:
        entry.status = normalized_status
        entry.score = score_value
        entry.updated_at = now
        await db.flush()
        return entry
    entry = await _insert_entry(db, user_id, movie_id, normalized_status, score_value, now)
    if entry.status != normalized_status or entry.score != score_value:
        entry.status = normalized_status
        entry.score = score_value
        entry.updated_at = now
        await db.flush()
    return entry


async def _promote_to_seen(db: AsyncSession, entry: PersonalEntryRecord, now: datetime) -> PersonalEntryRecord:
    if entry.status == PERSONAL_WANT_TO_WATCH:
        entry.status = PERSONAL_SEEN
        entry.score = None
        entry.updated_at = now
        await db.flush()
    return entry


async def ensure_seen_entry_locked(db: AsyncSession, user_id: int, movie_id: int) -> PersonalEntryRecord:
    now = datetime.now(UTC)
    entry = await _find_entry(db, user_id, movie_id, lock=True)
    if entry is not None:
        return await _promote_to_seen(db, entry, now)
    entry = await _insert_entry(db, user_id, movie_id, PERSONAL_SEEN, None, now)
    return await _promote_to_seen(db, entry, now)


async def record_guest_seen_entry_locked(db: AsyncSession, guest_id: UUID, movie_id: int) -> None:
    existing = await db.scalar(
        select(GuestSeenEntry).where(GuestSeenEntry.guest_id == guest_id, GuestSeenEntry.movie_id == movie_id)
    )
    if existing is not None:
        return
    now = datetime.now(UTC)
    entry = GuestSeenEntry(guest_id=guest_id, movie_id=movie_id, created_at=now, updated_at=now)
    try:
        async with db.begin_nested():
            db.add(entry)
            await db.flush()
    except IntegrityError:
        existing = await db.scalar(
            select(GuestSeenEntry).where(GuestSeenEntry.guest_id == guest_id, GuestSeenEntry.movie_id == movie_id)
        )
        if existing is None:
            raise


async def merge_guest_seen_entries_locked(db: AsyncSession, guest_id: UUID, user_id: int) -> None:
    rows = list(
        await db.scalars(
            select(GuestSeenEntry)
            .where(GuestSeenEntry.guest_id == guest_id)
            .order_by(GuestSeenEntry.movie_id, GuestSeenEntry.id)
        )
    )
    for row in rows:
        await ensure_seen_entry_locked(db, user_id, row.movie_id)
    if rows:
        locked_rows = list(
            await db.scalars(
                select(GuestSeenEntry)
                .where(GuestSeenEntry.id.in_([row.id for row in rows]))
                .order_by(GuestSeenEntry.id)
                .with_for_update()
            )
        )
        for row in locked_rows:
            await db.delete(row)
        await db.flush()


async def _lock_affected_groups(db: AsyncSession, user_id: int, movie_id: int) -> list[UUID]:
    rows = await db.scalars(
        select(Group.id)
        .join(GroupMembership, GroupMembership.group_id == Group.id)
        .join(GroupMovie, GroupMovie.group_id == Group.id)
        .join(User, User.id == GroupMembership.user_id)
        .where(
            GroupMembership.user_id == user_id,
            GroupMovie.movie_id == movie_id,
            User.is_active.is_(True),
        )
    )
    return await lock_groups(db, list(rows))


async def _recompute_groups(db: AsyncSession, group_ids: list[UUID]) -> None:
    await recompute_locked_groups(db, group_ids)
    await db.flush()


async def _save_locked_entry(
    db: AsyncSession,
    user_id: int,
    movie_id: int,
    status: PersonalStatus,
    score: Decimal | None,
) -> PersonalEntryRecord:
    group_ids = await _lock_affected_groups(db, user_id, movie_id)
    entry = await _write_entry(db, user_id, movie_id, status, score)
    await _recompute_groups(db, group_ids)
    return entry


async def list_personal_entries(db: AsyncSession, user: User) -> PersonalEntryList:
    rows = await db.execute(
        select(PersonalEntryRecord, Movie)
        .join(Movie, Movie.id == PersonalEntryRecord.movie_id)
        .where(PersonalEntryRecord.user_id == user.id)
        .order_by(PersonalEntryRecord.updated_at.desc(), PersonalEntryRecord.id.desc())
    )
    return PersonalEntryList(entries=[_entry_schema(entry, movie) for entry, movie in rows])


async def set_personal_entry(
    db: AsyncSession,
    user: User,
    movie_id: int,
    status: str,
    score: float | None,
) -> PersonalEntry:
    normalized_status, score_value = normalize_entry_state(status, score)
    await locks.lock_user(db, user.id)
    movie = await locks.lock_movie(db, movie_id)
    if movie is None:
        raise AppError("Movie not found.", code="not_found", status_code=404)
    entry = await _save_locked_entry(db, user.id, movie.id, normalized_status, score_value)
    return _entry_schema(entry, movie)


async def set_personal_entry_by_tmdb(
    db: AsyncSession,
    user: User,
    media_type: str,
    tmdb_id: int,
    status: str,
    score: float | None,
    client: AsyncMovieClient,
) -> PersonalEntry:
    normalized_status, score_value = normalize_entry_state(status, score)
    if media_type not in MEDIA_TYPES:
        raise AppError("Unsupported media type.", code="invalid_request", status_code=422)
    existing = await find_movie_by_tmdb(db, tmdb_id, media_type)
    details = None if existing is not None else await fetch_movie_details(client, tmdb_id, media_type)
    await locks.lock_user(db, user.id)
    movie = existing
    if movie is None:
        assert details is not None
        movie = await get_or_create_movie_from_details(db, tmdb_id, media_type, details)
    locked_movie = await locks.lock_movie(db, movie.id)
    if locked_movie is None:
        raise AppError("Movie not found.", code="not_found", status_code=404)
    movie = locked_movie
    entry = await _save_locked_entry(db, user.id, movie.id, normalized_status, score_value)
    return _entry_schema(entry, movie)


async def delete_personal_entry(db: AsyncSession, user: User, movie_id: int) -> None:
    await locks.lock_user(db, user.id)
    movie = await locks.lock_movie(db, movie_id)
    if movie is None:
        return
    group_ids = await _lock_affected_groups(db, user.id, movie.id)
    entry = await _find_entry(db, user.id, movie.id, lock=True)
    if entry is None:
        return
    await db.delete(entry)
    await db.flush()
    await _recompute_groups(db, group_ids)


async def ensure_want_to_watch_locked(db: AsyncSession, user: User, movie_id: int) -> PersonalEntryRecord:
    entry = await _find_entry(db, user.id, movie_id, lock=True)
    if entry is not None:
        return entry
    now = datetime.now(UTC)
    return await _insert_entry(db, user.id, movie_id, PERSONAL_WANT_TO_WATCH, None, now)


async def upsert_watched_score(
    db: AsyncSession,
    user: User,
    movie_id: int,
    score: float,
) -> PersonalEntryRecord:
    normalized_status, score_value = normalize_entry_state(PERSONAL_WATCHED, score)
    await locks.lock_user(db, user.id)
    await locks.lock_movie(db, movie_id)
    return await _save_locked_entry(db, user.id, movie_id, normalized_status, score_value)
