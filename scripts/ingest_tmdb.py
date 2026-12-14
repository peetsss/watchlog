import argparse
import csv
import logging
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.models.movie import Movie  # noqa: E402
from app.services.catalog import should_import  # noqa: E402
from app.services.movies import create_movie_from_details  # noqa: E402

logger = logging.getLogger(__name__)


def _to_int_or_none(value: str | None) -> int | None:
    text = (value or "").strip()
    if text in ("", "0"):
        return None
    return int(text)


def _to_float_or_none(value: str | None) -> float | None:
    text = (value or "").strip()
    if not text:
        return None
    return float(text)


def _parse_date(value: str | None) -> date | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def _split_names(value: str | None) -> list[str]:
    return [part.strip() for part in (value or "").split(",") if part.strip()]


@dataclass
class MovieRow:
    tmdb_id: int
    title: str
    vote_average: float | None
    vote_count: int
    status: str
    release_date: date | None
    revenue: int | None
    runtime: int | None
    adult: bool
    backdrop_path: str | None
    budget: int | None
    imdb_id: str | None
    original_title: str | None
    overview: str
    popularity: float | None
    poster_path: str | None
    tagline: str | None
    homepage: str | None
    original_language: str | None
    genres: list[str]
    production_companies: list[str]
    production_countries: list[str]
    spoken_languages: list[str]
    keywords: list[str]

    @classmethod
    def from_row(cls, row: dict[str, str], min_votes: int = 0) -> MovieRow | None:
        overview = (row.get("overview") or "").strip()
        policy = {
            "status": (row.get("status") or "").strip(),
            "overview": overview,
            "adult": (row.get("adult") or "").strip() == "True",
        }
        if not should_import(policy, "movie"):
            return None
        vote_count = int(row.get("vote_count") or 0)
        if vote_count < min_votes:
            return None
        title = (row.get("title") or "").strip()
        if not title:
            raise ValueError("missing title")
        imdb_id = (row.get("imdb_id") or "").strip() or None
        if imdb_id == "0":
            imdb_id = None
        return cls(
            tmdb_id=int(row["id"]),
            title=title,
            vote_average=_to_float_or_none(row.get("vote_average")),
            vote_count=vote_count,
            status="Released",
            release_date=_parse_date(row.get("release_date")),
            revenue=_to_int_or_none(row.get("revenue")),
            runtime=_to_int_or_none(row.get("runtime")),
            adult=(row.get("adult") or "").strip() == "True",
            backdrop_path=(row.get("backdrop_path") or "").strip() or None,
            budget=_to_int_or_none(row.get("budget")),
            imdb_id=imdb_id,
            original_title=(row.get("original_title") or "").strip() or None,
            overview=overview,
            popularity=_to_float_or_none(row.get("popularity")),
            poster_path=(row.get("poster_path") or "").strip() or None,
            tagline=(row.get("tagline") or "").strip() or None,
            homepage=(row.get("homepage") or "").strip() or None,
            original_language=(row.get("original_language") or "").strip() or None,
            genres=_split_names(row.get("genres")),
            production_companies=_split_names(row.get("production_companies")),
            production_countries=_split_names(row.get("production_countries")),
            spoken_languages=_split_names(row.get("spoken_languages")),
            keywords=_split_names(row.get("keywords")),
        )

    def to_details(self) -> dict[str, object]:
        return {
            "id": self.tmdb_id,
            "title": self.title,
            "original_title": self.original_title,
            "overview": self.overview,
            "tagline": self.tagline,
            "status": self.status,
            "runtime": self.runtime,
            "release_date": self.release_date.isoformat() if self.release_date else None,
            "adult": self.adult,
            "genres": [{"name": name} for name in self.genres],
            "keywords": {"keywords": [{"name": name} for name in self.keywords]},
            "external_ids": {"imdb_id": self.imdb_id},
            "production_countries": [{"name": name} for name in self.production_countries],
            "original_language": self.original_language,
            "spoken_languages": [{"name": name} for name in self.spoken_languages],
            "production_companies": [{"name": name} for name in self.production_companies],
            "poster_path": self.poster_path,
            "backdrop_path": self.backdrop_path,
            "vote_average": self.vote_average,
            "vote_count": self.vote_count,
            "popularity": self.popularity,
            "revenue": self.revenue,
            "budget": self.budget,
            "homepage": self.homepage,
        }

    def to_model(self) -> Movie:
        return create_movie_from_details(self.to_details(), "movie")


def _commit_batch(session: Session, batch: list[Movie], dry_run: bool) -> bool:
    if dry_run:
        return True
    try:
        session.add_all(batch)
        session.commit()
    except Exception:
        session.rollback()
        logger.exception("ingest batch failed", extra={"batch_movies": len(batch)})
        return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Bulk ingest movies from the TMDB CSV dataset.")
    parser.add_argument(
        "--csv-path",
        default=str(Path(__file__).resolve().parent.parent / "TMDB_movie_dataset_v11.csv"),
    )
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--min-votes", type=int, default=10)
    parser.add_argument("--batch-size", type=int, default=1000)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--fail-fast", action="store_true", help="stop after the first failed batch")
    args = parser.parse_args()

    csv_path = Path(args.csv_path)
    if not csv_path.is_file():
        raise SystemExit(f"CSV file not found: {csv_path}")

    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    started = time.monotonic()
    logger.info(
        "tmdb ingest started",
        extra={"csv_path": str(csv_path), "min_votes": args.min_votes, "dry_run": args.dry_run},
    )
    engine = create_engine(settings.sqlalchemy_url, pool_pre_ping=True)
    existing: set[int] = set()
    if not args.dry_run:
        with Session(engine) as session:
            existing = {
                int(value)
                for value in session.scalars(select(Movie.tmdb_id).where(Movie.media_type == "movie")).all()
                if value is not None
            }

    processed = submitted = skipped_filtered = skipped_malformed = skipped_existing = 0
    failed_batches = 0
    failed_movies = 0
    batch: list[Movie] = []

    with Session(engine) as session, open(csv_path, newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            if args.limit is not None and processed >= args.limit:
                break
            processed += 1
            try:
                parsed = MovieRow.from_row(row, min_votes=args.min_votes)
            except KeyError, TypeError, ValueError:
                skipped_malformed += 1
                continue
            if parsed is None:
                skipped_filtered += 1
                continue
            if parsed.tmdb_id in existing:
                skipped_existing += 1
                continue
            existing.add(parsed.tmdb_id)
            batch.append(parsed.to_model())
            if len(batch) >= args.batch_size:
                if _commit_batch(session, batch, args.dry_run):
                    submitted += len(batch)
                    logger.info(
                        "ingest batch committed",
                        extra={"batch_movies": len(batch), "submitted": submitted, "processed": processed},
                    )
                else:
                    failed_batches += 1
                    failed_movies += len(batch)
                batch.clear()
                if args.fail_fast and failed_batches:
                    break
            if processed % 100000 == 0:
                logger.info("ingest progress", extra={"processed": processed, "submitted": submitted})

        if batch:
            if _commit_batch(session, batch, args.dry_run):
                submitted += len(batch)
            else:
                failed_batches += 1
                failed_movies += len(batch)
            batch.clear()

    logger.info(
        "tmdb ingest finished: processed=%s submitted=%s filtered=%s malformed=%s existing=%s failed_batches=%s",
        processed,
        submitted,
        skipped_filtered,
        skipped_malformed,
        skipped_existing,
        failed_batches,
        extra={
            "processed": processed,
            "submitted": submitted,
            "filtered": skipped_filtered,
            "malformed": skipped_malformed,
            "existing": skipped_existing,
            "failed_batches": failed_batches,
            "failed_movies": failed_movies,
            "dry_run": args.dry_run,
            "duration_seconds": time.monotonic() - started,
        },
    )
    return 1 if skipped_malformed or failed_batches else 0


if __name__ == "__main__":
    raise SystemExit(main())
