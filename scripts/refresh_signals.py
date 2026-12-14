import argparse
import logging
import sys
from datetime import UTC, date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.clients.tmdb import sync_tmdb_client  # noqa: E402
from app.clients.tmdb_exports import tmdb_daily_export_client  # noqa: E402
from app.core.config import Settings, get_settings  # noqa: E402
from app.core.logging import configure_logging, run_logging  # noqa: E402
from app.services.catalog import (  # noqa: E402
    DEFAULT_MAX_DISCOVER_PAGES,
    PROMOTION_MIN_VOTE_COUNT,
    PopularityRefreshStats,
    open_daily_popularity,
    promote_catalogue,
    refresh_popularity_from_rows,
)
from scripts.sync_catalog import BudgetClient, BudgetExhaustedError  # noqa: E402

logger = logging.getLogger(__name__)

DAILY_POPULARITY_MIN_VOTES = 100
EXPORT_FALLBACK_DAYS = 2
DEFAULT_MAX_REQUESTS = 10_000


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Refresh catalogue ranking signals from TMDB.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    daily = subparsers.add_parser("daily", help="refresh popularity from the TMDB daily ID export")
    daily.add_argument("--date", type=date.fromisoformat, default=None)
    daily.add_argument("--min-votes", type=int, default=DAILY_POPULARITY_MIN_VOTES)
    daily.add_argument("--fallback-days", type=int, default=EXPORT_FALLBACK_DAYS)

    promote = subparsers.add_parser("promote", help="run the weekly high-vote promotion pass")
    promote.add_argument("--min-votes", type=int, default=PROMOTION_MIN_VOTE_COUNT)
    promote.add_argument("--max-pages", type=int, default=DEFAULT_MAX_DISCOVER_PAGES)
    promote.add_argument(
        "--max-requests",
        type=int,
        default=DEFAULT_MAX_REQUESTS,
        help="stop after this many API requests; run again to continue",
    )
    return parser


def _run_daily(args: argparse.Namespace, engine: Engine) -> int:
    requested = args.date or datetime.now(UTC).date()
    with (
        run_logging(
            logger,
            "popularity refresh",
            warn_when_failed=True,
            requested_date=requested.isoformat(),
            min_votes=args.min_votes,
        ) as counters,
        tmdb_daily_export_client() as source,
        Session(engine) as session,
    ):
        opened = open_daily_popularity(source, requested, fallback_days=args.fallback_days)
        if opened is None:
            stats = PopularityRefreshStats(failed=1)
        else:
            export_day, stream = opened
            counters["export_date"] = export_day.isoformat()
            with stream as rows:
                stats = refresh_popularity_from_rows(
                    session, rows, min_votes=args.min_votes, refreshed_at=datetime.now(UTC)
                )
        counters.update(stats.to_dict())
        return 1 if stats.failed else 0


def _run_promote(args: argparse.Namespace, engine: Engine, settings: Settings) -> int:
    with (
        run_logging(
            logger,
            "catalogue promotion",
            warn_when_failed=True,
            min_votes=args.min_votes,
        ) as counters,
        sync_tmdb_client(settings) as client,
    ):
        budgeted = BudgetClient(client, args.max_requests)
        with Session(engine) as session:
            try:
                stats = promote_catalogue(
                    session,
                    budgeted,
                    min_votes=args.min_votes,
                    max_pages=args.max_pages,
                )
            except BudgetExhaustedError:
                session.rollback()
                counters["budget_exhausted"] = True
                counters["requests_used"] = budgeted.used
                counters["requests_budget"] = args.max_requests
                logger.warning(
                    "requests budget exhausted; run again to continue",
                    extra={
                        "requests_used": budgeted.used,
                        "requests_budget": args.max_requests,
                        "budget_exhausted": True,
                    },
                )
                return 0
        counters.update(stats.to_dict())
        counters["requests_used"] = budgeted.used
        counters["budget_exhausted"] = budgeted.exhausted
        return 1 if stats.failed else 0


def main() -> int:
    args = build_parser().parse_args()
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    engine = create_engine(settings.sqlalchemy_url, pool_pre_ping=True)
    try:
        if args.command == "daily":
            return _run_daily(args, engine)
        return _run_promote(args, engine, settings)
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
