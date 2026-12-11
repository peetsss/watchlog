from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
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


def test_search_event_columns_exclude_pii() -> None:
    fields = set(SearchEvent.__table__.columns.keys())

    assert fields == {
        "id",
        "viewer_key",
        "event_type",
        "query",
        "media_type",
        "year",
        "strategy",
        "result_movie_ids",
        "result_count",
        "used_tmdb_fallback",
        "movie_id",
        "tmdb_id",
        "position",
        "latency_ms",
        "created_at",
        "updated_at",
    }


def test_cleanup_search_events_uses_the_configured_retention(sync_session: Session) -> None:
    now = datetime.now(UTC)
    sync_session.add(
        SearchEvent(
            viewer_key="member:1",
            event_type="search",
            query="old",
            created_at=now - timedelta(days=100),
        )
    )
    sync_session.commit()

    assert cleanup_search_events(sync_session, retention_days=365) == 0
    assert sync_session.scalar(select(func.count()).select_from(SearchEvent)) == 1


async def test_record_search_survives_a_commit_failure(db_session: AsyncSession, monkeypatch) -> None:
    async def fail_commit() -> None:
        raise SQLAlchemyError("database down")

    rolled_back = False

    async def rollback() -> None:
        nonlocal rolled_back
        rolled_back = True

    monkeypatch.setattr(db_session, "commit", fail_commit)
    monkeypatch.setattr(db_session, "rollback", rollback)

    await record_search(
        db_session,
        viewer_key="member:1",
        query="Dune",
        media_type="all",
        year=None,
        strategy="lexical",
        result_movie_ids=[],
        result_count=0,
        used_tmdb_fallback=False,
        latency_ms=1,
    )

    assert rolled_back is True
