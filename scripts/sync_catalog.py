import argparse
import logging
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.clients.tmdb import CatalogueClient, sync_tmdb_client  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging, run_logging  # noqa: E402
from app.services.catalog import (  # noqa: E402
    CatalogSync,
    CatalogueImportStats,
    SyncConfig,
    iter_month_windows,
    latest_catalogue_date,
)

logger = logging.getLogger(__name__)

DEFAULT_MAX_PAGES = 500
DEFAULT_MAX_REQUESTS = 10_000


class BudgetExhaustedError(Exception):
    pass


class BudgetClient:
    def __init__(self, client: CatalogueClient, budget: int) -> None:
        self._client = client
        self._budget = budget
        self.used = 0
        self.exhausted = False

    def _spend(self) -> None:
        if self.exhausted:
            raise BudgetExhaustedError
        self.used += 1
        self.exhausted = self.used >= self._budget

    def discover(
        self,
        media_type: str,
        start: date,
        end: date,
        page: int = 1,
        min_votes: int = 0,
    ) -> dict[str, object] | None:
        self._spend()
        return self._client.discover(media_type, start, end, page, min_votes)

    def discover_by_votes(
        self,
        page: int = 1,
        min_votes: int = 500,
        genre_id: int | None = None,
    ) -> dict[str, object] | None:
        self._spend()
        return self._client.discover_by_votes(page, min_votes, genre_id)

    def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object] | None:
        self._spend()
        return self._client.get_details(tmdb_id, media_type)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Backfill the movie catalogue from TMDB.")
    parser.add_argument("--media-type", choices=("movie", "series"), default="movie")
    parser.add_argument("--since", type=date.fromisoformat, default=None)
    parser.add_argument("--until", type=date.fromisoformat, default=None)
    parser.add_argument("--max-pages", type=int, default=DEFAULT_MAX_PAGES)
    parser.add_argument(
        "--min-votes",
        type=int,
        default=0,
        help="only import titles with at least this many TMDB votes (0 imports everything)",
    )
    parser.add_argument(
        "--max-requests",
        type=int,
        default=DEFAULT_MAX_REQUESTS,
        help="stop after this many API requests; run again to continue",
    )
    parser.add_argument("--dry-run", action="store_true")
    return parser


def _resolve_window(session: Session, media_type: str, args: argparse.Namespace) -> tuple[date, date] | None:
    until = args.until or datetime.now(UTC).date()
    since = args.since
    if since is None:
        newest = latest_catalogue_date(session, media_type)
        if newest is None:
            raise SystemExit(f"no {media_type} catalogue rows found; pass --since or import the CSV dataset first")
        since = newest + timedelta(days=1)
    if since > until:
        return None
    return since, until


def _warn_budget_exhausted(budgeted: BudgetClient, max_requests: int, resume_from: date) -> None:
    logger.warning(
        "requests budget exhausted; run again to continue",
        extra={
            "requests_used": budgeted.used,
            "requests_budget": max_requests,
            "resume_from": resume_from.isoformat(),
        },
    )


def _log_month_stats(start: date, end: date, stats: CatalogueImportStats) -> None:
    logger.info(
        "catalogue month window finished: %s..%s discovered=%s inserted=%s updated=%s skipped=%s failed=%s",
        start,
        end,
        stats.discovered,
        stats.inserted,
        stats.updated,
        stats.skipped,
        stats.failed,
        extra={
            "window_start": start.isoformat(),
            "window_end": end.isoformat(),
            "discovered": stats.discovered,
            "inserted": stats.inserted,
            "updated": stats.updated,
            "skipped": stats.skipped,
            "failed": stats.failed,
        },
    )


def main() -> int:
    args = build_parser().parse_args()

    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    engine = create_engine(settings.sqlalchemy_url, pool_pre_ping=True)
    config = SyncConfig(max_pages=args.max_pages, refresh_existing=False, min_votes=args.min_votes)
    totals = CatalogueImportStats()
    with (
        run_logging(
            logger, "catalogue sync", warn_when_failed=True, media_type=args.media_type, dry_run=args.dry_run
        ) as counters,
        sync_tmdb_client(settings) as client,
    ):
        budgeted = BudgetClient(client, args.max_requests)
        syncer = CatalogSync(budgeted, config)

        with Session(engine) as session:
            window = _resolve_window(session, args.media_type, args)
            if window is None:
                counters["nothing_to_backfill"] = True
                return 0
            since, until = window
            counters["window_start"] = since.isoformat()
            counters["window_end"] = until.isoformat()
            if args.dry_run:
                discovery_failures = 0
                for start, end in iter_month_windows(since, until):
                    try:
                        discovered = syncer.discover(args.media_type, start, end)
                    except BudgetExhaustedError:
                        counters["budget_exhausted"] = True
                        _warn_budget_exhausted(budgeted, args.max_requests, start)
                        break
                    if discovered is None:
                        discovery_failures += 1
                        logger.warning(
                            "catalogue discovery unavailable",
                            extra={"window_start": start.isoformat(), "window_end": end.isoformat()},
                        )
                        continue
                    (logger.info if discovered.complete else logger.warning)(
                        "catalogue dry-run window: %s..%s results=%s complete=%s",
                        start,
                        end,
                        len(discovered.results),
                        discovered.complete,
                        extra={
                            "window_start": start.isoformat(),
                            "window_end": end.isoformat(),
                            "results": len(discovered.results),
                            "complete": discovered.complete,
                        },
                    )
                counters["requests_used"] = budgeted.used
                counters["budget_exhausted"] = budgeted.exhausted
                counters["failed"] = discovery_failures
                return 1 if discovery_failures else 0

            for start, end in iter_month_windows(since, until):
                try:
                    stats = syncer.run(session, args.media_type, start, end)
                except BudgetExhaustedError:
                    session.rollback()
                    counters["budget_exhausted"] = True
                    _warn_budget_exhausted(budgeted, args.max_requests, start)
                    break
                totals += stats
                _log_month_stats(start, end, stats)

            counters.update(totals.to_dict())
            counters["requests_used"] = budgeted.used
            counters["budget_exhausted"] = budgeted.exhausted
            return 1 if totals.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
