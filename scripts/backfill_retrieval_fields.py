from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import Settings  # noqa: E402
from app.services.retrieval.backfill import DEFAULT_BATCH_SIZE, backfill_retrieval_fields  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Backfill movie retrieval fields in batches.")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--no-vacuum", action="store_true")
    return parser.parse_args()


def vacuum_movies(engine: Engine) -> None:
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.execute(text("VACUUM (ANALYZE) movies"))


def main() -> None:
    args = parse_args()
    if args.batch_size <= 0:
        raise SystemExit("--batch-size must be positive")
    if args.limit is not None and args.limit < 0:
        raise SystemExit("--limit must not be negative")
    settings = Settings()
    engine = create_engine(settings.sqlalchemy_url, pool_pre_ping=True)
    started = time.monotonic()
    with Session(engine) as session:
        updated = backfill_retrieval_fields(
            session,
            batch_size=args.batch_size,
            limit=args.limit,
            progress=lambda count: print(
                f"backfilled {count} movies in {time.monotonic() - started:.0f}s",
                flush=True,
            ),
        )
    if not args.no_vacuum:
        vacuum_movies(engine)
    engine.dispose()
    print(f"done: {updated} movies backfilled in {time.monotonic() - started:.0f}s")


if __name__ == "__main__":
    main()
