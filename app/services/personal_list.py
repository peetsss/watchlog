from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.tmdb import AsyncMovieClient
from app.core.errors import AppError
from app.models.movie import Movie
from app.models.personal import PersonalEntry as PersonalEntryRecord
from app.models.user import User
from app.schemas.movies import MovieSummary
from app.schemas.personal_list import PersonalEntry, PersonalEntryList, PersonalStatus
from app.services.movies import get_or_create_movie
from app.services.scores import round_score, score_decimal

PERSONAL_STATUSES: frozenset[str] = frozenset({"want_to_watch", "seen", "watched"})
MEDIA_TYPES: frozenset[str] = frozenset({"movie", "series"})


def normalize_entry_state(status: str, score: float | None) -> tuple[PersonalStatus, Decimal | None]:
    if status not in PERSONAL_STATUSES:
        raise AppError("Invalid personal list status.", code="invalid_request", status_code=422)
    if status != "watched":
        if score is not None:
            raise AppError(
                "Only watched entries can have a score.",
                code="invalid_request",
                status_code=422,
            )
        return status, None
    if score is None:
        raise AppError(
            "Watched entries require a score between 1 and 10.",
            code="invalid_request",
            status_code=422,
        )
    if not 1 <= score <= 10:
        raise AppError(
            "Scores must be between 1 and 10.",
            code="invalid_request",
            status_code=422,
        )
    return "watched", score_decimal(score)


def _entry_schema(entry: PersonalEntryRecord, movie: Movie) -> PersonalEntry:
    return PersonalEntry(
        id=entry.id,
        movie=MovieSummary.model_validate(movie),
        status=entry.status,
        score=round_score(entry.score),
        created_at=entry.created_at,
        updated_at=entry.updated_at,
    )


async def _write_entry(
    db: AsyncSession,
    user_id: int,
    movie_id: int,
    status: str,
    score: float | None,
) -> PersonalEntryRecord:
    normalized_status, score_value = normalize_entry_state(status, score)
    now = datetime.now(UTC)
    entry = await db.scalar(
        select(PersonalEntryRecord)
        .where(PersonalEntryRecord.user_id == user_id, PersonalEntryRecord.movie_id == movie_id)
        .with_for_update()
    )
    if entry is not None:
        entry.status = normalized_status
        entry.score = score_value
        entry.updated_at = now
        await db.flush()
        return entry
    entry = PersonalEntryRecord(
        user_id=user_id,
        movie_id=movie_id,
        status=normalized_status,
        score=score_value,
        created_at=now,
        updated_at=now,
    )
    try:
        async with db.begin_nested():
            db.add(entry)
            await db.flush()
    except IntegrityError:
        existing = await db.scalar(
            select(PersonalEntryRecord)
            .where(PersonalEntryRecord.user_id == user_id, PersonalEntryRecord.movie_id == movie_id)
            .with_for_update()
        )
        if existing is None:
            raise
        existing.status = normalized_status
        existing.score = score_value
        existing.updated_at = now
        await db.flush()
        return existing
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
    normalize_entry_state(status, score)
    movie = await db.get(Movie, movie_id)
    if movie is None:
        raise AppError("Movie not found.", code="not_found", status_code=404)
    entry = await _write_entry(db, user.id, movie.id, status, score)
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
    normalize_entry_state(status, score)
    if media_type not in MEDIA_TYPES:
        raise AppError("Unsupported media type.", code="invalid_request", status_code=422)
    movie = await get_or_create_movie(db, tmdb_id, media_type, client)
    entry = await _write_entry(db, user.id, movie.id, status, score)
    return _entry_schema(entry, movie)


async def delete_personal_entry(db: AsyncSession, user: User, movie_id: int) -> None:
    entry = await db.scalar(
        select(PersonalEntryRecord)
        .where(PersonalEntryRecord.user_id == user.id, PersonalEntryRecord.movie_id == movie_id)
        .with_for_update()
    )
    if entry is None:
        return
    await db.delete(entry)
    await db.flush()
