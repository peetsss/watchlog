import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.models.search_event import SearchEvent

logger = logging.getLogger(__name__)


async def _commit_event(db: AsyncSession, event: SearchEvent) -> None:
    try:
        db.add(event)
        await db.commit()
    except SQLAlchemyError:
        await db.rollback()
        logger.exception("Failed to record a search event")


async def record_search(
    db: AsyncSession,
    *,
    viewer_key: str,
    query: str,
    media_type: str,
    year: int | None,
    strategy: str,
    result_movie_ids: list[int],
    result_count: int,
    used_tmdb_fallback: bool,
    latency_ms: int,
) -> None:
    await _commit_event(
        db,
        SearchEvent(
            viewer_key=viewer_key,
            event_type="search",
            query=query,
            media_type=media_type,
            year=year,
            strategy=strategy,
            result_movie_ids=result_movie_ids,
            result_count=result_count,
            used_tmdb_fallback=used_tmdb_fallback,
            latency_ms=latency_ms,
        ),
    )


async def record_interaction(
    db: AsyncSession,
    *,
    viewer_key: str,
    event_type: str,
    query: str | None,
    movie_id: int | None,
    tmdb_id: int | None,
    media_type: str | None,
    position: int | None,
) -> None:
    await _commit_event(
        db,
        SearchEvent(
            viewer_key=viewer_key,
            event_type=event_type,
            query=query,
            movie_id=movie_id,
            tmdb_id=tmdb_id,
            media_type=media_type,
            position=position,
        ),
    )


def cleanup_search_events(session: Session, *, retention_days: int) -> int:
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    result = session.execute(delete(SearchEvent).where(SearchEvent.created_at < cutoff))
    session.commit()
    return int(result.rowcount or 0)
