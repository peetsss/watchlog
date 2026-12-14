from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import Settings  # noqa: E402
from app.core.logging import configure_logging, run_logging  # noqa: E402
from app.services.retrieval.backfill import (  # noqa: E402
    DEFAULT_BATCH_SIZE,
    RetrievalBackfillError,
    backfill_retrieval_fields,
)

logger = logging.getLogger(__name__)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Backfill movie retrieval fields in batches.")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--no-vacuum", action="store_true")
    parser.add_argument("--fail-fast", action="store_true", help="abort on the first failed batch")
    return parser.parse_args()


def vacuum_movies(engine: Engine) -> None:
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.execute(text("VACUUM (ANALYZE) movies"))


def main() -> int:
    args = parse_args()
    if args.batch_size <= 0:
        raise SystemExit("--batch-size must be positive")
    if args.limit is not None and args.limit < 0:
        raise SystemExit("--limit must not be negative")
    settings = Settings()
    configure_logging(settings.log_level, settings.log_format)
    engine = create_engine(settings.sqlalchemy_url, pool_pre_ping=True)
    started = time.monotonic()
    failed = False
    with run_logging(
        logger,
        "retrieval backfill",
        warn_when_failed=True,
        batch_size=args.batch_size,
        limit=args.limit,
    ) as counters:
        try:
            with Session(engine) as session:
                counters["updated"] = backfill_retrieval_fields(
                    session,
                    batch_size=args.batch_size,
                    limit=args.limit,
                    fail_fast=args.fail_fast,
                    progress=lambda count: logger.info(
                        "retrieval backfill progress",
                        extra={"backfilled": count, "elapsed_seconds": time.monotonic() - started},
                    ),
                )
        except RetrievalBackfillError as exc:
            failed = True
            counters["updated"] = exc.processed
            counters["failed"] = exc.failed_batches
            counters["failed_batches"] = exc.failed_batches
            logger.exception("retrieval backfill finished with failures")
        if not args.no_vacuum:
            vacuum_movies(engine)
    engine.dispose()
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
