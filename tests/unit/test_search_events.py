from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.models.search_event import SearchEvent
from app.services.search_events import cleanup_search_events, record_interaction, record_search


async def test_record_search_event(db_session: AsyncSession) -> None:
    await record_search(
        db_session,
        viewer_key="member:1",
        query="Dune",
        media_type="all",
        year=2021,
        strategy="lexical",
        result_movie_ids=[1, 2],
        result_count=2,
        used_tmdb_fallback=True,
        latency_ms=12,
    )

    event = await db_session.scalar(select(SearchEvent).order_by(SearchEvent.id.desc()))
    assert event is not None
    assert event.event_type == "search"
    assert event.query == "Dune"
    assert event.media_type == "all"
    assert event.year == 2021
    assert event.strategy == "lexical"
    assert event.result_movie_ids == [1, 2]
    assert event.result_count == 2
    assert event.used_tmdb_fallback is True
    assert event.latency_ms == 12


async def test_record_interaction_event(db_session: AsyncSession) -> None:
    await record_interaction(
        db_session,
        viewer_key="member:1",
        event_type="click",
        query="Dune",
        movie_id=None,
        tmdb_id=438631,
        media_type="movie",
        position=0,
    )

    event = await db_session.scalar(select(SearchEvent).order_by(SearchEvent.id.desc()))
    assert event is not None
    assert event.event_type == "click"
    assert event.tmdb_id == 438631
    assert event.position == 0


def test_cleanup_search_events_keeps_recent_rows(sync_session: Session) -> None:
    now = datetime.now(UTC)
    sync_session.add_all(
        [
            SearchEvent(
                viewer_key="member:1",
                event_type="search",
                query="old",
                created_at=now - timedelta(days=100),
            ),
            SearchEvent(
                viewer_key="member:1",
                event_type="search",
                query="new",
                created_at=now - timedelta(days=1),
            ),
        ]
    )
    sync_session.commit()

    removed = cleanup_search_events(sync_session, retention_days=90)

    assert removed == 1
    assert sync_session.scalar(select(func.count()).select_from(SearchEvent)) == 1
    assert sync_session.scalar(select(SearchEvent.query)) == "new"
