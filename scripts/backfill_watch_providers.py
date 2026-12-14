import argparse
import logging
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.clients.tmdb import sync_watch_provider_client  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.models.group import GroupMovie  # noqa: E402
from app.models.movie import Movie  # noqa: E402
from app.services.watch_providers import (  # noqa: E402
    RefreshOutcome,
    mark_watch_region_failed_unless_newer_sync,
    refresh_watch_availability_sync,
)

logger = logging.getLogger(__name__)


def _movies(session: Session, scope: str, limit: int) -> list[Movie]:
    statement = select(Movie).where(Movie.tmdb_id.is_not(None), Movie.adult.is_(False))
    if scope == "watchlists":
        statement = statement.join(GroupMovie, GroupMovie.movie_id == Movie.id).distinct()
    elif scope == "popular":
        statement = statement.order_by(Movie.popularity.desc().nullslast(), Movie.id)
    elif scope == "all":
        statement = statement.order_by(Movie.id)
    else:
        raise SystemExit(f"Unknown scope: {scope}")
    return list(session.scalars(statement.limit(limit)))


def main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    parser = argparse.ArgumentParser(description="Backfill TMDB/JustWatch availability into Postgres.")
    parser.add_argument("--region", choices=settings.supported_regions, default=settings.default_region)
    parser.add_argument("--scope", choices=("watchlists", "popular", "all"), default="watchlists")
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    region = args.region
    api_key = settings.tmdb_api_key.get_secret_value()
    access_token = settings.tmdb_access_token.get_secret_value()

    engine = create_engine(settings.sqlalchemy_url, pool_pre_ping=True)
    started = time.monotonic()
    logger.info(
        "watch provider backfill started",
        extra={"scope": args.scope, "limit": args.limit, "region": region, "dry_run": args.dry_run},
    )
    with Session(engine) as session:
        movies = _movies(session, args.scope, args.limit)
        if args.dry_run:
            print(f"dry run: {len(movies)} movies in scope={args.scope} region={region}")
            for movie in movies[:10]:
                print(f"  {movie.tmdb_id} {movie.title}")
            return 0

        if not api_key and not access_token:
            raise SystemExit("TMDB_ACCESS_TOKEN or TMDB_API_KEY is required")

        updated = skipped = failed = 0
        with sync_watch_provider_client(settings) as client:
            for index, movie in enumerate(movies, start=1):
                if movie.tmdb_id is None:
                    continue
                movie_id = movie.id
                attempt_started_at = datetime.now(UTC)
                try:
                    outcome = refresh_watch_availability_sync(
                        session,
                        movie,
                        region,
                        client,
                        ttl_seconds=settings.watch_provider_ttl_seconds,
                        force=args.force,
                        now=attempt_started_at,
                    )
                except Exception:
                    session.rollback()
                    failed += 1
                    logger.exception(
                        "watch provider refresh failed",
                        extra={"tmdb_id": movie.tmdb_id, "region": region},
                    )
                    try:
                        mark_watch_region_failed_unless_newer_sync(
                            session,
                            movie_id,
                            region,
                            attempt_started_at=attempt_started_at,
                        )
                        session.commit()
                    except Exception:
                        session.rollback()
                        logger.exception(
                            "watch provider failure marking failed",
                            extra={"tmdb_id": movie.tmdb_id, "region": region},
                        )
                    continue
                if outcome is RefreshOutcome.UPDATED:
                    session.commit()
                    updated += 1
                elif outcome is RefreshOutcome.FAILED:
                    session.commit()
                    failed += 1
                    logger.warning(
                        "watch provider refresh failed",
                        extra={"tmdb_id": movie.tmdb_id, "region": region},
                    )
                else:
                    skipped += 1
                if index % 50 == 0:
                    logger.info(
                        "watch provider backfill progress",
                        extra={
                            "processed": index,
                            "total": len(movies),
                            "updated": updated,
                            "skipped": skipped,
                            "failed": failed,
                        },
                    )

    logger.info(
        "watch provider backfill finished: updated=%s skipped=%s failed=%s",
        updated,
        skipped,
        failed,
        extra={
            "updated": updated,
            "skipped": skipped,
            "failed": failed,
            "region": region,
            "duration_seconds": time.monotonic() - started,
        },
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
