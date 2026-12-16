import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging, run_logging  # noqa: E402
from app.services.embeddings import prune_out_of_tier_embeddings  # noqa: E402

logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Delete movie embeddings outside the embedded tier.")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--reindex", action="store_true", help="rebuild the HNSW index even when nothing is pruned")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    engine = create_engine(settings.sqlalchemy_url, pool_pre_ping=True)
    try:
        with (
            run_logging(logger, "embedding prune", dry_run=args.dry_run, reindex=args.reindex) as counters,
            Session(engine) as session,
        ):
            stats = prune_out_of_tier_embeddings(session, dry_run=args.dry_run, reindex=args.reindex)
            counters.update(stats)
            return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
