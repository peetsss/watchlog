from datetime import UTC, datetime, timedelta

from app.models.watch import MovieWatchRegion
from app.services.watch_policy import (
    WATCH_FAILURE_BACKOFF_SECONDS,
    RefreshOutcome,
    refresh_decision,
)

NOW = datetime(2026, 1, 1, 12, tzinfo=UTC)
TTL = 24 * 60 * 60


def _row(
    *,
    fetched_at: datetime | None = None,
    last_attempt_at: datetime | None = None,
    last_error: str | None = None,
) -> MovieWatchRegion:
    return MovieWatchRegion(
        movie_id=1,
        region="PL",
        fetched_at=fetched_at,
        last_attempt_at=last_attempt_at,
        last_error=last_error,
    )


def test_missing_tmdb_id_short_circuits() -> None:
    assert refresh_decision(None, tmdb_id=None, ttl_seconds=TTL, force=False, now=NOW) is RefreshOutcome.NO_TMDB_ID


def test_missing_region_row_fetches() -> None:
    assert refresh_decision(None, tmdb_id=1, ttl_seconds=TTL, force=False, now=NOW) is None


def test_fresh_snapshot_skips_the_fetch() -> None:
    row = _row(fetched_at=NOW - timedelta(hours=1))

    assert refresh_decision(row, tmdb_id=1, ttl_seconds=TTL, force=False, now=NOW) is RefreshOutcome.FRESH


def test_recent_failure_backs_off() -> None:
    row = _row(
        last_attempt_at=NOW - timedelta(seconds=WATCH_FAILURE_BACKOFF_SECONDS - 1),
        last_error="TMDB unavailable",
    )

    assert refresh_decision(row, tmdb_id=1, ttl_seconds=TTL, force=False, now=NOW) is RefreshOutcome.BACKOFF


def test_stale_snapshot_fetches() -> None:
    row = _row(fetched_at=NOW - timedelta(days=2))

    assert refresh_decision(row, tmdb_id=1, ttl_seconds=TTL, force=False, now=NOW) is None


def test_force_ignores_freshness_and_backoff() -> None:
    row = _row(
        fetched_at=NOW - timedelta(minutes=1),
        last_attempt_at=NOW - timedelta(minutes=1),
        last_error="TMDB unavailable",
    )

    assert refresh_decision(row, tmdb_id=1, ttl_seconds=TTL, force=True, now=NOW) is None
