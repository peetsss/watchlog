import argparse
import logging
import sys
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.clients.tmdb import CatalogueClient, sync_tmdb_client  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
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


class BudgetClient:
    def __init__(self, client: CatalogueClient, budget: int) -> None:
        self._client = client
        self._budget = budget
        self.used = 0
        self.exhausted = False

    def discover(
        self,
        media_type: str,
        start: date,
        end: date,
        page: int = 1,
        min_votes: int = 0,
    ) -> dict[str, object] | None:
        if self.exhausted:
            return None
        self.used += 1
        self.exhausted = self.used >= self._budget
        return self._client.discover(media_type, start, end, page, min_votes)

    def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object] | None:
        if self.exhausted:
            return None
        self.used += 1
        self.exhausted = self.used >= self._budget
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
    started = time.monotonic()
    engine = create_engine(settings.sqlalchemy_url, pool_pre_ping=True)
    config = SyncConfig(max_pages=args.max_pages, refresh_existing=False, min_votes=args.min_votes)
    totals = CatalogueImportStats()
    with sync_tmdb_client(settings) as client:
        budgeted = BudgetClient(client, args.max_requests)
        syncer = CatalogSync(budgeted, config)

        with Session(engine) as session:
            window = _resolve_window(session, args.media_type, args)
            if window is None:
                logger.info(
                    "catalogue sync finished: nothing to backfill",
                    extra={"media_type": args.media_type, "duration_seconds": time.monotonic() - started},
                )
                return 0
            since, until = window
            logger.info(
                "catalogue sync started",
                extra={
                    "media_type": args.media_type,
                    "window_start": since.isoformat(),
                    "window_end": until.isoformat(),
                    "dry_run": args.dry_run,
                },
            )
            if args.dry_run:
                for start, end in iter_month_windows(since, until):
                    if budgeted.exhausted:
                        break
                    discovered = syncer.discover(args.media_type, start, end)
                    if discovered is None:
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
                if budgeted.exhausted:
                    logger.warning(
                        "requests budget exhausted; run again to continue",
                        extra={"requests_used": budgeted.used, "requests_budget": args.max_requests},
                    )
                logger.info(
                    "catalogue sync finished: dry run",
                    extra={"requests_used": budgeted.used, "duration_seconds": time.monotonic() - started},
                )
                return 0

            for start, end in iter_month_windows(since, until):
                if budgeted.exhausted:
                    break
                stats = syncer.run(session, args.media_type, start, end)
                totals += stats
                _log_month_stats(start, end, stats)
                if budgeted.exhausted:
                    logger.warning(
                        "requests budget exhausted; run again to continue",
                        extra={"requests_used": budgeted.used, "requests_budget": args.max_requests},
                    )
                    break

    logger.info(
        "catalogue sync finished: discovered=%s inserted=%s updated=%s skipped=%s failed=%s",
        totals.discovered,
        totals.inserted,
        totals.updated,
        totals.skipped,
        totals.failed,
        extra={
            "media_type": args.media_type,
            "discovered": totals.discovered,
            "inserted": totals.inserted,
            "updated": totals.updated,
            "skipped": totals.skipped,
            "failed": totals.failed,
            "requests_used": budgeted.used,
            "budget_exhausted": budgeted.exhausted,
            "duration_seconds": time.monotonic() - started,
        },
    )
    return 1 if totals.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
