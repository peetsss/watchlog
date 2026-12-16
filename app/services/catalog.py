import logging
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from itertools import batched
from typing import Final, Literal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.clients.tmdb import CatalogueClient
from app.clients.tmdb_exports import STREAM_ERRORS, DailyExportStream, DailyPopularitySource, PopularityRow
from app.clients.tmdb_payload import as_float, as_int, as_list, as_str
from app.models.movie import Movie
from app.services.batch import BatchWriter
from app.services.embedding_jobs import enqueue_movie_embedding
from app.services.movies import create_movie_from_details, stamp_movie_signals

logger = logging.getLogger(__name__)

MediaType = Literal["movie", "series"]

DEFAULT_MAX_DISCOVER_PAGES: Final[int] = 500
INSERT_BATCH_SIZE: Final[int] = 100
POPULARITY_BATCH_SIZE: Final[int] = 500
PROMOTION_MIN_VOTE_COUNT: Final[int] = 500
MOVIE_GENRE_IDS: Final[tuple[int, ...]] = (
    28,
    12,
    16,
    35,
    80,
    99,
    18,
    10751,
    14,
    36,
    27,
    10402,
    9648,
    10749,
    878,
    10770,
    53,
    10752,
    37,
)
SKIP_SERIES_STATUSES: Final[frozenset[str]] = frozenset({"Canceled", "Pilot"})


@dataclass(frozen=True)
class DiscoverWindowResult:
    results: list[dict[str, object]]
    complete: bool


@dataclass(frozen=True)
class CatalogueImportStats:
    discovered: int = 0
    inserted: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0

    def __add__(self, other: CatalogueImportStats) -> CatalogueImportStats:
        return CatalogueImportStats(
            discovered=self.discovered + other.discovered,
            inserted=self.inserted + other.inserted,
            updated=self.updated + other.updated,
            skipped=self.skipped + other.skipped,
            failed=self.failed + other.failed,
        )

    def to_dict(self) -> dict[str, int]:
        return {
            "discovered": self.discovered,
            "inserted": self.inserted,
            "updated": self.updated,
            "skipped": self.skipped,
            "failed": self.failed,
        }


@dataclass(frozen=True)
class PopularityRefreshStats:
    scanned: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0
    failed: int = 0

    def __add__(self, other: PopularityRefreshStats) -> PopularityRefreshStats:
        return PopularityRefreshStats(
            scanned=self.scanned + other.scanned,
            updated=self.updated + other.updated,
            unchanged=self.unchanged + other.unchanged,
            skipped=self.skipped + other.skipped,
            failed=self.failed + other.failed,
        )

    def to_dict(self) -> dict[str, int]:
        return {
            "scanned": self.scanned,
            "updated": self.updated,
            "unchanged": self.unchanged,
            "skipped": self.skipped,
            "failed": self.failed,
        }


@dataclass(frozen=True)
class PromotionStats:
    discovered: int = 0
    inserted: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0
    incomplete_slices: int = 0
    budget_stopped: int = 0

    def __add__(self, other: PromotionStats) -> PromotionStats:
        return PromotionStats(
            discovered=self.discovered + other.discovered,
            inserted=self.inserted + other.inserted,
            updated=self.updated + other.updated,
            skipped=self.skipped + other.skipped,
            failed=self.failed + other.failed,
            incomplete_slices=self.incomplete_slices + other.incomplete_slices,
            budget_stopped=self.budget_stopped + other.budget_stopped,
        )

    def to_dict(self) -> dict[str, int]:
        return {
            "discovered": self.discovered,
            "inserted": self.inserted,
            "updated": self.updated,
            "skipped": self.skipped,
            "failed": self.failed,
            "incomplete_slices": self.incomplete_slices,
            "budget_stopped": self.budget_stopped,
        }

    @classmethod
    def from_import_stats(cls, stats: CatalogueImportStats) -> PromotionStats:
        return cls(
            discovered=stats.discovered,
            inserted=stats.inserted,
            updated=stats.updated,
            skipped=stats.skipped,
            failed=stats.failed,
        )


class BudgetExhaustedError(Exception):
    pass


class _PromotionBudgetStop(Exception):
    def __init__(self, stats: PromotionStats) -> None:
        super().__init__("promotion request budget exhausted")
        self.stats = stats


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


@dataclass(frozen=True)
class SyncConfig:
    max_pages: int = DEFAULT_MAX_DISCOVER_PAGES
    refresh_existing: bool = True
    min_votes: int = 0
    enqueue_embeddings: bool = True


def should_import(details: dict[str, object], media_type: MediaType) -> bool:
    if details.get("adult") is True:
        return False
    if not as_str(details.get("overview")):
        return False
    status = as_str(details.get("status"))
    if media_type == "movie":
        return status == "Released"
    return status not in SKIP_SERIES_STATUSES


def refresh_movie_from_discover(movie: Movie, item: dict[str, object], refreshed_at: datetime) -> bool:
    changed = False
    score = as_float(item.get("vote_average"))
    if score is not None and score != movie.tmdb_score:
        movie.tmdb_score = score
        changed = True
    votes = as_int(item.get("vote_count"))
    if votes is not None and votes != movie.vote_count:
        movie.vote_count = votes
        changed = True
    popularity = as_float(item.get("popularity"))
    if popularity is not None and popularity != movie.popularity:
        movie.popularity = popularity
        changed = True
    if changed:
        stamp_movie_signals(movie, refreshed_at)
    return changed


def discover_window(
    client: CatalogueClient,
    media_type: MediaType,
    start: date,
    end: date,
    max_pages: int = DEFAULT_MAX_DISCOVER_PAGES,
    min_votes: int = 0,
) -> DiscoverWindowResult | None:
    first = client.discover(media_type, start, end, page=1, min_votes=min_votes)
    if first is None:
        return None
    total_pages = as_int(first.get("total_pages")) or 0
    results: list[dict[str, object]] = []
    seen: set[int] = set()
    fetched_pages = 0
    for page in range(1, min(total_pages, max_pages) + 1):
        payload = first if page == 1 else client.discover(media_type, start, end, page=page, min_votes=min_votes)
        if payload is None:
            break
        fetched_pages += 1
        for item in as_list(payload.get("results")):
            if not isinstance(item, dict):
                continue
            tmdb_id = as_int(item.get("id"))
            if tmdb_id is None or tmdb_id in seen:
                continue
            seen.add(tmdb_id)
            results.append(item)
    return DiscoverWindowResult(results=results, complete=fetched_pages == total_pages)


def existing_movies_by_tmdb_id(session: Session, media_type: MediaType, tmdb_ids: list[int]) -> dict[int, Movie]:
    if not tmdb_ids:
        return {}
    rows = session.scalars(select(Movie).where(Movie.media_type == media_type, Movie.tmdb_id.in_(tmdb_ids)))
    return {int(row.tmdb_id): row for row in rows if row.tmdb_id is not None}


def import_catalogue_items(
    session: Session,
    client: CatalogueClient,
    media_type: MediaType,
    items: list[dict[str, object]],
    refresh_existing: bool,
    refreshed_at: datetime | None = None,
    enqueue_embeddings: bool = True,
) -> CatalogueImportStats:
    inserted = 0
    updated = 0
    skipped = 0
    failed = 0
    tmdb_ids = [tmdb_id for item in items if (tmdb_id := as_int(item.get("id"))) is not None]
    discovered = len(tmdb_ids)
    known = existing_movies_by_tmdb_id(session, media_type, tmdb_ids)
    pending_enqueue: list[int] = []

    def flush_enqueue() -> None:
        for pending_id in pending_enqueue:
            enqueue_movie_embedding(pending_id)
        pending_enqueue.clear()

    writer = BatchWriter(session, commit_every=INSERT_BATCH_SIZE, on_commit=flush_enqueue)
    stamp = refreshed_at if refreshed_at is not None else datetime.now(UTC)
    for item in items:
        tmdb_id = as_int(item.get("id"))
        if tmdb_id is None:
            continue
        movie = known.get(tmdb_id)
        if movie is not None:
            if refresh_existing and refresh_movie_from_discover(movie, item, stamp):
                updated += 1
            continue
        details = client.get_details(tmdb_id, media_type)
        if details is None:
            failed += 1
            continue
        if not should_import(details, media_type):
            skipped += 1
            continue
        movie = create_movie_from_details(details, media_type, stamp)
        try:
            with session.begin_nested():
                session.add(movie)
                session.flush()
        except IntegrityError:
            skipped += 1
        else:
            inserted += 1
            if enqueue_embeddings:
                pending_enqueue.append(movie.id)
            writer.advance()
    writer.finish()
    return CatalogueImportStats(
        discovered=discovered,
        inserted=inserted,
        updated=updated,
        skipped=skipped,
        failed=failed,
    )


def split_window(start: date, end: date) -> tuple[tuple[date, date], tuple[date, date]]:
    days = (end - start).days
    if days < 1:
        raise ValueError(f"Window must span at least two days to split, got {start}..{end}")
    middle = start + timedelta(days=days // 2)
    return (start, middle), (middle + timedelta(days=1), end)


class CatalogSync:
    def __init__(self, client: CatalogueClient, config: SyncConfig | None = None) -> None:
        self._client = client
        self._config = config or SyncConfig()

    def discover(self, media_type: MediaType, start: date, end: date) -> DiscoverWindowResult | None:
        return discover_window(
            self._client,
            media_type,
            start,
            end,
            self._config.max_pages,
            self._config.min_votes,
        )

    def run(self, session: Session, media_type: MediaType, start: date, end: date) -> CatalogueImportStats:
        if start > end:
            raise ValueError(f"Start date {start} must not be after end date {end}")
        window = self.discover(media_type, start, end)
        if window is None:
            logger.warning(
                "TMDB discover unavailable for window %s..%s (%s); counting the window as failed",
                start,
                end,
                media_type,
            )
            return CatalogueImportStats(failed=1)
        if not window.complete and start != end:
            left, right = split_window(start, end)
            left_stats = self.run(session, media_type, *left)
            right_stats = self.run(session, media_type, *right)
            return left_stats + right_stats
        if not window.complete:
            logger.warning(
                "TMDB discover window %s..%s for %s exceeds %s pages; importing the partial result",
                start,
                end,
                media_type,
                self._config.max_pages,
            )
        return import_catalogue_items(
            session,
            self._client,
            media_type,
            window.results,
            self._config.refresh_existing,
            enqueue_embeddings=self._config.enqueue_embeddings,
        )


def _month_end(month_start: date) -> date:
    return (month_start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def iter_month_windows(start: date, end: date) -> Iterator[tuple[date, date]]:
    if start > end:
        raise ValueError(f"Start date {start} must not be after end date {end}")
    current = start
    while current <= end:
        window_end = min(end, _month_end(current.replace(day=1)))
        yield current, window_end
        if window_end == end:
            return
        current = window_end + timedelta(days=1)


def latest_catalogue_date(session: Session, media_type: MediaType) -> date | None:
    return session.scalar(
        select(func.max(Movie.release_date)).where(Movie.media_type == media_type, Movie.release_date.is_not(None))
    )


def open_daily_popularity(
    source: DailyPopularitySource, day: date, *, fallback_days: int
) -> tuple[date, DailyExportStream] | None:
    for offset in range(fallback_days + 1):
        candidate = day - timedelta(days=offset)
        stream = source.open(candidate)
        if stream is not None:
            if offset > 0:
                logger.warning(
                    "TMDB daily export for %s unavailable; using %s instead",
                    day.isoformat(),
                    candidate.isoformat(),
                    extra={"export_date": candidate.isoformat(), "requested_date": day.isoformat()},
                )
            return candidate, stream
    logger.warning(
        "TMDB daily export unavailable for %s and %s fallback day(s)",
        day.isoformat(),
        fallback_days,
        extra={"requested_date": day.isoformat(), "fallback_days": fallback_days},
    )
    return None


def refresh_popularity_from_rows(
    session: Session,
    rows: Iterable[PopularityRow],
    *,
    min_votes: int,
    refreshed_at: datetime,
) -> PopularityRefreshStats:
    stats = PopularityRefreshStats()
    try:
        for chunk in batched(rows, POPULARITY_BATCH_SIZE, strict=False):
            chunk_rows = list(chunk)
            chunk_stats = PopularityRefreshStats(scanned=len(chunk_rows))
            tmdb_ids = [row.tmdb_id for row in chunk_rows if not row.adult]
            known = existing_movies_by_tmdb_id(session, "movie", tmdb_ids)
            for row in chunk_rows:
                if row.adult:
                    chunk_stats += PopularityRefreshStats(skipped=1)
                    continue
                movie = known.get(row.tmdb_id)
                if movie is None or (movie.vote_count or 0) < min_votes:
                    chunk_stats += PopularityRefreshStats(skipped=1)
                    continue
                if row.popularity == movie.popularity:
                    chunk_stats += PopularityRefreshStats(unchanged=1)
                    continue
                movie.popularity = row.popularity
                stamp_movie_signals(movie, refreshed_at)
                chunk_stats += PopularityRefreshStats(updated=1)
            session.commit()
            stats += chunk_stats
    except STREAM_ERRORS:
        session.rollback()
        logger.exception(
            "TMDB daily popularity stream failed; committed batches stand, the rest is skipped",
            extra={"scanned": stats.scanned, "updated": stats.updated},
        )
        return stats + PopularityRefreshStats(failed=1)
    return stats


def refresh_daily_popularity(
    session: Session,
    source: DailyPopularitySource,
    day: date,
    *,
    fallback_days: int,
    min_votes: int,
    refreshed_at: datetime,
) -> tuple[PopularityRefreshStats, date | None]:
    opened = open_daily_popularity(source, day, fallback_days=fallback_days)
    if opened is None:
        return PopularityRefreshStats(failed=1), None
    export_day, stream = opened
    with stream as rows:
        stats = refresh_popularity_from_rows(session, rows, min_votes=min_votes, refreshed_at=refreshed_at)
    return stats, export_day


def _run_promotion_slice(
    session: Session,
    client: CatalogueClient,
    *,
    min_votes: int,
    max_pages: int,
    genre_id: int | None,
    refreshed_at: datetime,
    enqueue_embeddings: bool,
    first_page: dict[str, object] | None = None,
) -> PromotionStats:
    stats = PromotionStats()
    try:
        payload = first_page
        if payload is None:
            payload = client.discover_by_votes(page=1, min_votes=min_votes, genre_id=genre_id)
        if payload is None:
            logger.warning(
                "TMDB promotion discover unavailable (genre=%s, min_votes=%s); counting the slice as failed",
                genre_id,
                min_votes,
                extra={"genre_id": genre_id, "min_votes": min_votes},
            )
            return PromotionStats(failed=1)
        total_pages = as_int(payload.get("total_pages")) or 0
        if total_pages > max_pages:
            stats += PromotionStats(incomplete_slices=1)
            logger.warning(
                "TMDB promotion slice exceeds %s pages (genre=%s, total_pages=%s); importing the partial slice",
                max_pages,
                genre_id,
                total_pages,
                extra={"genre_id": genre_id, "total_pages": total_pages, "max_pages": max_pages},
            )
        for page in range(1, min(total_pages, max_pages) + 1):
            if page > 1:
                payload = client.discover_by_votes(page=page, min_votes=min_votes, genre_id=genre_id)
                if payload is None:
                    logger.warning(
                        "TMDB promotion page unavailable (genre=%s, page=%s); stopping the slice",
                        genre_id,
                        page,
                        extra={"genre_id": genre_id, "page": page},
                    )
                    return stats + PromotionStats(failed=1)
            items = [item for item in as_list(payload.get("results")) if isinstance(item, dict)]
            page_stats = import_catalogue_items(
                session,
                client,
                "movie",
                items,
                refresh_existing=True,
                refreshed_at=refreshed_at,
                enqueue_embeddings=enqueue_embeddings,
            )
            stats += PromotionStats.from_import_stats(page_stats)
    except BudgetExhaustedError as exc:
        raise _PromotionBudgetStop(stats) from exc
    return stats


def promote_catalogue(
    session: Session,
    client: CatalogueClient,
    *,
    min_votes: int = PROMOTION_MIN_VOTE_COUNT,
    max_pages: int = DEFAULT_MAX_DISCOVER_PAGES,
    genre_ids: tuple[int, ...] = MOVIE_GENRE_IDS,
    refreshed_at: datetime | None = None,
    enqueue_embeddings: bool = True,
) -> PromotionStats:
    stamp = refreshed_at if refreshed_at is not None else datetime.now(UTC)
    try:
        first_page = client.discover_by_votes(page=1, min_votes=min_votes)
    except BudgetExhaustedError:
        return _budget_stopped(session, PromotionStats())
    if first_page is None:
        logger.warning(
            "TMDB promotion discover unavailable (min_votes=%s); counting the pass as failed",
            min_votes,
            extra={"min_votes": min_votes},
        )
        return PromotionStats(failed=1)
    total_pages = as_int(first_page.get("total_pages")) or 0
    stats = PromotionStats()
    try:
        if total_pages <= max_pages:
            return _run_promotion_slice(
                session,
                client,
                min_votes=min_votes,
                max_pages=max_pages,
                genre_id=None,
                refreshed_at=stamp,
                enqueue_embeddings=enqueue_embeddings,
                first_page=first_page,
            )
        logger.warning(
            "TMDB promotion pass exceeds %s pages unsliced (total_pages=%s); slicing by genre",
            max_pages,
            total_pages,
            extra={"total_pages": total_pages, "max_pages": max_pages, "min_votes": min_votes},
        )
        for genre_id in genre_ids:
            stats += _run_promotion_slice(
                session,
                client,
                min_votes=min_votes,
                max_pages=max_pages,
                genre_id=genre_id,
                refreshed_at=stamp,
                enqueue_embeddings=enqueue_embeddings,
            )
        return stats
    except _PromotionBudgetStop as stop:
        return _budget_stopped(session, stats + stop.stats)


def _budget_stopped(session: Session, stats: PromotionStats) -> PromotionStats:
    session.rollback()
    stopped = stats + PromotionStats(budget_stopped=1)
    logger.warning(
        "TMDB promotion request budget exhausted; committed work stands, run again to continue",
        extra={**stopped.to_dict(), "budget_exhausted": True},
    )
    return stopped
