import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.clients.mdblist import MAX_BATCH_IDS, mdblist_client  # noqa: E402
from app.core.config import Settings, get_settings  # noqa: E402
from app.core.logging import configure_logging, run_logging  # noqa: E402
from app.services.mdblist import fill_external_scores  # noqa: E402

logger = logging.getLogger(__name__)


def build_parser(settings: Settings | None = None) -> argparse.ArgumentParser:
    resolved = settings or Settings()
    parser = argparse.ArgumentParser(description="Fill internal multi-source ratings from MDBList.")
    parser.add_argument("--batch-size", type=int, default=MAX_BATCH_IDS)
    parser.add_argument("--max-batches", type=int, default=resolved.mdblist_max_batches_per_run)
    return parser


def main() -> int:
    settings = get_settings()
    args = build_parser(settings).parse_args()
    configure_logging(settings.log_level, settings.log_format)
    engine = create_engine(settings.sqlalchemy_url, pool_pre_ping=True)
    try:
        with (
            run_logging(
                logger,
                "external score fill",
                warn_when_failed=True,
                max_batches=args.max_batches,
                batch_size=args.batch_size,
            ) as counters,
            mdblist_client(settings) as client,
            Session(engine) as session,
        ):
            stats = fill_external_scores(
                session,
                client,
                batch_size=args.batch_size,
                max_batches=args.max_batches,
            )
            counters.update(stats.to_dict())
            counters["failed"] = stats.failed_batches
            return 1 if stats.failed_batches else 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
