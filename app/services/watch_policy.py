from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Final

from app.models.watch import MovieWatchRegion

WATCH_FAILURE_BACKOFF_SECONDS: Final[int] = 15 * 60
TMDB_UNAVAILABLE: Final[str] = "TMDB unavailable"


class RefreshOutcome(Enum):
    UPDATED = "updated"
    FRESH = "fresh"
    BACKOFF = "backoff"
    FAILED = "failed"
    NO_TMDB_ID = "no_tmdb_id"


def is_fresh(fetched_at: datetime | None, ttl_seconds: int, now: datetime | None = None) -> bool:
    if fetched_at is None:
        return False
    moment = now or datetime.now(UTC)
    return fetched_at >= moment - timedelta(seconds=ttl_seconds)


def failure_backoff_active(row: MovieWatchRegion, now: datetime | None = None) -> bool:
    if row.last_error is None or row.last_attempt_at is None:
        return False
    moment = now or datetime.now(UTC)
    return row.last_attempt_at > moment - timedelta(seconds=WATCH_FAILURE_BACKOFF_SECONDS)


def mark_region_failed(row: MovieWatchRegion, now: datetime | None = None) -> None:
    moment = now or datetime.now(UTC)
    if row.last_attempt_at is not None and row.last_attempt_at > moment:
        return
    row.last_attempt_at = moment
    row.last_error = TMDB_UNAVAILABLE


def refresh_decision(
    row: MovieWatchRegion | None,
    *,
    tmdb_id: int | None,
    ttl_seconds: int,
    force: bool,
    now: datetime,
) -> RefreshOutcome | None:
    if tmdb_id is None:
        return RefreshOutcome.NO_TMDB_ID
    if force or row is None:
        return None
    if failure_backoff_active(row, now):
        return RefreshOutcome.BACKOFF
    if is_fresh(row.fetched_at, ttl_seconds, now):
        return RefreshOutcome.FRESH
    return None


@dataclass(frozen=True)
class WatchRefreshPolicy:
    tmdb_id: int | None
    ttl_seconds: int
    force: bool
    now: datetime

    def decision(self, row: MovieWatchRegion | None) -> RefreshOutcome | None:
        return refresh_decision(
            row,
            tmdb_id=self.tmdb_id,
            ttl_seconds=self.ttl_seconds,
            force=self.force,
            now=self.now,
        )

    def failure_outcome(self, *, newer: bool) -> RefreshOutcome:
        return RefreshOutcome.FRESH if newer else RefreshOutcome.FAILED

    def success_outcome(self, *, updated: bool) -> RefreshOutcome:
        return RefreshOutcome.UPDATED if updated else RefreshOutcome.FRESH
