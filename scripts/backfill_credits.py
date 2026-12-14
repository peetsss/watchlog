import argparse
import logging
import sys
import time
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, or_, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.clients.tmdb import CatalogueClient, sync_tmdb_client  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.models.movie import Movie  # noqa: E402
from app.services.movies import apply_credits_from_details  # noqa: E402

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CreditBackfillStats:
    updated: int = 0
    skipped: int = 0
    failed: int = 0

    def to_dict(self) -> dict[str, int]:
        return {"updated": self.updated, "skipped": self.skipped, "failed": self.failed}


def _movies(session: Session, scope: str, limit: int) -> list[Movie]:
    statement = select(Movie).where(Movie.tmdb_id.is_not(None), Movie.adult.is_(False))
    if scope == "missing":
        statement = statement.where(
            or_(
                Movie.director.is_(None),
                Movie.writers.is_(None),
                Movie.actors.is_(None),
            )
        )
    elif scope != "all":
        raise SystemExit(f"Unknown scope: {scope}")
    return list(session.scalars(statement.order_by(Movie.id).limit(limit)))


def backfill_credits(
    session: Session,
    client: CatalogueClient,
    movies: list[Movie],
) -> CreditBackfillStats:
    updated = skipped = failed = 0
    for movie in movies:
        if movie.tmdb_id is None:
            continue
        try:
            details = client.get_details(movie.tmdb_id, movie.media_type)
            if details is None:
                failed += 1
            elif apply_credits_from_details(movie, details):
                session.commit()
                updated += 1
            else:
                skipped += 1
        except Exception:
            session.rollback()
            failed += 1
            logger.exception(
                "credit backfill failed for movie",
                extra={"tmdb_id": movie.tmdb_id, "media_type": movie.media_type},
            )
    return CreditBackfillStats(updated=updated, skipped=skipped, failed=failed)


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    parser = argparse.ArgumentParser(description="Backfill missing TMDB credits into Postgres.")
    parser.add_argument("--scope", choices=("missing", "all"), default="missing")
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    api_key = settings.tmdb_api_key.get_secret_value()
    access_token = settings.tmdb_access_token.get_secret_value()

    engine = create_engine(settings.sqlalchemy_url, pool_pre_ping=True)
    started = time.monotonic()
    logger.info(
        "credit backfill started",
        extra={"scope": args.scope, "limit": args.limit, "dry_run": args.dry_run},
    )
    with Session(engine) as session:
        movies = _movies(session, args.scope, args.limit)
        if args.dry_run:
            print(f"dry run: {len(movies)} movies in scope={args.scope}")
            for movie in movies[:10]:
                print(f"  {movie.tmdb_id} {movie.title}")
            return 0

        if not api_key and not access_token:
            raise SystemExit("TMDB_ACCESS_TOKEN or TMDB_API_KEY is required")

        with sync_tmdb_client(settings) as client:
            stats = backfill_credits(session, client, movies)

    logger.info(
        "credit backfill finished: updated=%s skipped=%s failed=%s",
        stats.updated,
        stats.skipped,
        stats.failed,
        extra={
            "updated": stats.updated,
            "skipped": stats.skipped,
            "failed": stats.failed,
            "duration_seconds": time.monotonic() - started,
        },
    )
    return 1 if stats.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
