import logging
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Final

from sqlalchemy import and_, delete, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.clients.tmdb import AsyncMovieClient, SyncTMDBWatchProviderClient
from app.clients.tmdb_payload import as_int, as_list, as_str
from app.models.group import GroupMovie
from app.models.movie import Movie
from app.models.watch import MovieWatchProvider, MovieWatchRegion
from app.schemas.watch import WatchAvailability, WatchOffers, WatchProviderRef

OFFER_TYPES: Final[tuple[str, ...]] = ("flatrate", "free", "ads", "rent", "buy")
WATCH_LOGO_BASE_URL: Final[str] = "https://image.tmdb.org/t/p/w92"
TMDB_UNAVAILABLE: Final[str] = "TMDB unavailable"
WATCH_FAILURE_BACKOFF_SECONDS: Final[int] = 15 * 60

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProviderOffer:
    provider_id: int
    provider_name: str
    logo_path: str | None
    display_priority: int


@dataclass(frozen=True)
class ParsedWatchRegion:
    link: str | None
    offers: dict[str, tuple[ProviderOffer, ...]]


def parse_watch_providers(payload: Mapping[str, object], region: str) -> ParsedWatchRegion | None:
    results = payload.get("results")
    if not isinstance(results, dict):
        return None
    region_payload = results.get(region)
    if not isinstance(region_payload, dict):
        return ParsedWatchRegion(link=None, offers={})

    offers: dict[str, tuple[ProviderOffer, ...]] = {}
    for offer_type in OFFER_TYPES:
        by_id: dict[int, ProviderOffer] = {}
        for item in as_list(region_payload.get(offer_type)):
            if not isinstance(item, dict):
                continue
            provider_id = as_int(item.get("provider_id"))
            provider_name = as_str(item.get("provider_name"))
            if provider_id is None or provider_name is None:
                continue
            by_id[provider_id] = ProviderOffer(
                provider_id=provider_id,
                provider_name=provider_name,
                logo_path=as_str(item.get("logo_path")),
                display_priority=as_int(item.get("display_priority")) or 1000,
            )
        offers[offer_type] = tuple(
            sorted(by_id.values(), key=lambda offer: (offer.display_priority, offer.provider_name.casefold()))
        )
    return ParsedWatchRegion(link=as_str(region_payload.get("link")), offers=offers)


def _provider_ref(provider: ProviderOffer | MovieWatchProvider) -> WatchProviderRef:
    logo_path = provider.logo_path
    return WatchProviderRef(
        provider_id=provider.provider_id,
        name=provider.provider_name,
        logo_url=f"{WATCH_LOGO_BASE_URL}{logo_path}" if logo_path else None,
        priority=provider.display_priority,
    )


def build_availability(
    *,
    region: str,
    link: str | None,
    fetched_at: datetime | None,
    offers: Mapping[str, tuple[ProviderOffer, ...]],
    stale: bool,
) -> WatchAvailability:
    grouped: dict[str, list[WatchProviderRef]] = {offer_type: [] for offer_type in OFFER_TYPES}
    for offer_type, entries in offers.items():
        if offer_type in grouped:
            grouped[offer_type] = [_provider_ref(entry) for entry in entries]
    return WatchAvailability(
        region=region,
        link=link,
        fetched_at=fetched_at,
        stale=stale,
        offers=WatchOffers(**grouped),
    )


def is_fresh(fetched_at: datetime | None, ttl_seconds: int, now: datetime | None = None) -> bool:
    if fetched_at is None:
        return False
    moment = now or datetime.now(UTC)
    return fetched_at >= moment - timedelta(seconds=ttl_seconds)


class RefreshOutcome(Enum):
    UPDATED = "updated"
    FRESH = "fresh"
    BACKOFF = "backoff"
    FAILED = "failed"
    NO_TMDB_ID = "no_tmdb_id"


@dataclass(frozen=True)
class RefreshResult:
    availability: WatchAvailability | None
    outcome: RefreshOutcome


def failure_backoff_active(row: MovieWatchRegion, now: datetime | None = None) -> bool:
    if row.last_error is None or row.last_attempt_at is None:
        return False
    moment = now or datetime.now(UTC)
    return row.last_attempt_at > moment - timedelta(seconds=WATCH_FAILURE_BACKOFF_SECONDS)


def mark_region_failed(row: MovieWatchRegion, now: datetime | None = None) -> None:
    moment = now or datetime.now(UTC)
    if row.last_attempt_at is not None and row.last_attempt_at > moment:
        return
    row.last_attempt_at = moment
    row.last_error = TMDB_UNAVAILABLE


def _apply_snapshot(row: MovieWatchRegion, parsed: ParsedWatchRegion, now: datetime) -> None:
    row.tmdb_link = parsed.link
    row.fetched_at = now
    row.last_attempt_at = now
    row.last_error = None
    row.offer_count = sum(len(entries) for entries in parsed.offers.values())


def _provider_rows(movie_id: int, region: str, parsed: ParsedWatchRegion) -> Iterator[MovieWatchProvider]:
    for offer_type, entries in parsed.offers.items():
        for offer in entries:
            yield MovieWatchProvider(
                movie_id=movie_id,
                region=region,
                offer_type=offer_type,
                provider_id=offer.provider_id,
                provider_name=offer.provider_name,
                logo_path=offer.logo_path,
                display_priority=offer.display_priority,
            )


async def load_cached_availability(
    db: AsyncSession,
    movie_ids: set[int],
    region: str,
    ttl_seconds: int,
) -> dict[int, WatchAvailability]:
    if not movie_ids:
        return {}
    regions = list(
        await db.scalars(
            select(MovieWatchRegion).where(
                MovieWatchRegion.movie_id.in_(movie_ids),
                MovieWatchRegion.region == region,
            )
        )
    )
    providers = list(
        await db.scalars(
            select(MovieWatchProvider).where(
                MovieWatchProvider.movie_id.in_(movie_ids),
                MovieWatchProvider.region == region,
            )
        )
    )
    offers_by_movie: dict[int, dict[str, list[ProviderOffer]]] = {}
    for provider in providers:
        entry = ProviderOffer(
            provider_id=provider.provider_id,
            provider_name=provider.provider_name,
            logo_path=provider.logo_path,
            display_priority=provider.display_priority,
        )
        offers_by_movie.setdefault(provider.movie_id, {}).setdefault(provider.offer_type, []).append(entry)

    result: dict[int, WatchAvailability] = {}
    for row in regions:
        if row.fetched_at is None and row.last_error is not None:
            continue
        raw_offers = offers_by_movie.get(row.movie_id, {})
        grouped = {
            offer_type: tuple(
                sorted(entries, key=lambda entry: (entry.display_priority, entry.provider_name.casefold()))
            )
            for offer_type, entries in raw_offers.items()
        }
        result[row.movie_id] = build_availability(
            region=region,
            link=row.tmdb_link,
            fetched_at=row.fetched_at,
            offers=grouped,
            stale=not is_fresh(row.fetched_at, ttl_seconds),
        )
    return result


async def _lock_region_async(db: AsyncSession, movie_id: int, region: str) -> MovieWatchRegion:
    # A caller may already have a pending region row; flush it so the insert
    # below conflicts with that row instead of creating a duplicate.
    await db.flush()
    await db.execute(
        pg_insert(MovieWatchRegion)
        .values(movie_id=movie_id, region=region)
        .on_conflict_do_nothing(index_elements=["movie_id", "region"])
    )
    row = await db.scalar(
        select(MovieWatchRegion)
        .where(MovieWatchRegion.movie_id == movie_id, MovieWatchRegion.region == region)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise RuntimeError(f"Could not lock watch region for movie {movie_id} and region {region}")
    return row


async def _upsert_async(
    db: AsyncSession,
    movie_id: int,
    region: str,
    parsed: ParsedWatchRegion,
    attempt_started_at: datetime,
) -> WatchAvailability | None:
    row = await _lock_region_async(db, movie_id, region)
    if row.fetched_at is not None and row.fetched_at >= attempt_started_at:
        return None
    now = datetime.now(UTC)
    _apply_snapshot(row, parsed, now)
    await db.flush()
    await db.execute(
        delete(MovieWatchProvider).where(
            MovieWatchProvider.movie_id == movie_id,
            MovieWatchProvider.region == region,
        )
    )
    for provider in _provider_rows(movie_id, region, parsed):
        db.add(provider)
    return build_availability(
        region=region,
        link=parsed.link,
        fetched_at=now,
        offers=parsed.offers,
        stale=False,
    )


async def refresh_watch_availability(
    db: AsyncSession,
    movie: Movie,
    region: str,
    tmdb: AsyncMovieClient,
    *,
    ttl_seconds: int,
    force: bool = False,
    commit: bool = True,
    now: datetime | None = None,
) -> RefreshResult:
    moment = now or datetime.now(UTC)
    movie_id = movie.id
    tmdb_id = movie.tmdb_id
    media_type = movie.media_type
    existing = (await load_cached_availability(db, {movie_id}, region, ttl_seconds)).get(movie_id)
    if tmdb_id is None:
        return RefreshResult(existing, RefreshOutcome.NO_TMDB_ID)

    row = await db.get(MovieWatchRegion, (movie_id, region))
    if not force and row is not None:
        if failure_backoff_active(row, moment):
            return RefreshResult(existing, RefreshOutcome.BACKOFF)
        if is_fresh(row.fetched_at, ttl_seconds, moment):
            return RefreshResult(existing, RefreshOutcome.FRESH)

    if commit:
        await db.commit()
    try:
        payload = await tmdb.get_watch_providers(tmdb_id, media_type)
        parsed = parse_watch_providers(payload, region) if payload is not None else None
    except Exception:
        logger.warning("TMDB watch-provider fetch failed for movie %s in %s", movie_id, region, exc_info=True)
        parsed = None
    if parsed is None:
        row = await _lock_region_async(db, movie_id, region)
        newer = row.fetched_at is not None and row.fetched_at >= moment
        if not newer:
            mark_region_failed(row, moment)
        if commit:
            await db.commit()
        availability = existing
        if newer:
            availability = (await load_cached_availability(db, {movie_id}, region, ttl_seconds)).get(movie_id)
        return RefreshResult(availability, RefreshOutcome.FAILED)

    availability = await _upsert_async(db, movie_id, region, parsed, moment)
    if commit:
        await db.commit()
    if availability is None:
        availability = (await load_cached_availability(db, {movie_id}, region, ttl_seconds)).get(movie_id)
        return RefreshResult(availability, RefreshOutcome.FRESH)
    return RefreshResult(availability, RefreshOutcome.UPDATED)


async def get_watch_availability(
    db: AsyncSession,
    movie: Movie,
    region: str,
    settings_ttl_seconds: int,
    tmdb: AsyncMovieClient,
    *,
    refresh: bool = True,
) -> WatchAvailability | None:
    if not refresh:
        cached = await load_cached_availability(db, {movie.id}, region, settings_ttl_seconds)
        return cached.get(movie.id)
    result = await refresh_watch_availability(
        db,
        movie,
        region,
        tmdb,
        ttl_seconds=settings_ttl_seconds,
    )
    return result.availability


def _lock_region_sync(session: Session, movie_id: int, region: str) -> MovieWatchRegion:
    session.flush()
    session.execute(
        pg_insert(MovieWatchRegion)
        .values(movie_id=movie_id, region=region)
        .on_conflict_do_nothing(index_elements=["movie_id", "region"])
    )
    row = session.scalar(
        select(MovieWatchRegion)
        .where(MovieWatchRegion.movie_id == movie_id, MovieWatchRegion.region == region)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise RuntimeError(f"Could not lock watch region for movie {movie_id} and region {region}")
    return row


def mark_watch_region_failed_sync(
    session: Session,
    movie_id: int,
    region: str,
    *,
    attempt_started_at: datetime,
) -> None:
    row = _lock_region_sync(session, movie_id, region)
    if row.fetched_at is not None and row.fetched_at >= attempt_started_at:
        return
    mark_region_failed(row, attempt_started_at)


def upsert_watch_region_sync(
    session: Session,
    movie_id: int,
    region: str,
    parsed: ParsedWatchRegion,
    attempt_started_at: datetime,
) -> bool:
    row = _lock_region_sync(session, movie_id, region)
    if row.fetched_at is not None and row.fetched_at >= attempt_started_at:
        return False
    now = datetime.now(UTC)
    _apply_snapshot(row, parsed, now)
    session.flush()
    session.execute(
        delete(MovieWatchProvider).where(
            MovieWatchProvider.movie_id == movie_id,
            MovieWatchProvider.region == region,
        )
    )
    session.add_all(list(_provider_rows(movie_id, region, parsed)))
    return True


def refresh_watch_availability_sync(
    session: Session,
    movie: Movie,
    region: str,
    client: SyncTMDBWatchProviderClient,
    *,
    ttl_seconds: int,
    force: bool = False,
    commit: bool = True,
    now: datetime | None = None,
) -> RefreshOutcome:
    movie_id = movie.id
    tmdb_id = movie.tmdb_id
    media_type = movie.media_type
    if tmdb_id is None:
        return RefreshOutcome.NO_TMDB_ID
    moment = now or datetime.now(UTC)
    row = session.get(MovieWatchRegion, (movie_id, region))
    if not force and row is not None:
        if failure_backoff_active(row, moment):
            return RefreshOutcome.BACKOFF
        if is_fresh(row.fetched_at, ttl_seconds, moment):
            return RefreshOutcome.FRESH

    if commit:
        session.commit()
    try:
        payload = client.get_watch_providers(tmdb_id, media_type)
        parsed = parse_watch_providers(payload, region) if payload is not None else None
    except Exception:
        logger.warning("TMDB watch-provider fetch failed for movie %s in %s", movie_id, region, exc_info=True)
        parsed = None
    if parsed is None:
        mark_watch_region_failed_sync(session, movie_id, region, attempt_started_at=moment)
        return RefreshOutcome.FAILED
    if not upsert_watch_region_sync(session, movie_id, region, parsed, moment):
        return RefreshOutcome.FRESH
    return RefreshOutcome.UPDATED


def stale_watch_movie_ids(
    session: Session,
    *,
    region: str,
    ttl_seconds: int,
    limit: int,
    now: datetime | None = None,
) -> list[int]:
    moment = now or datetime.now(UTC)
    stale_before = moment - timedelta(seconds=ttl_seconds)
    backoff_before = moment - timedelta(seconds=WATCH_FAILURE_BACKOFF_SECONDS)
    return list(
        session.scalars(
            select(GroupMovie.movie_id)
            .join(Movie, Movie.id == GroupMovie.movie_id)
            .outerjoin(
                MovieWatchRegion,
                and_(
                    MovieWatchRegion.movie_id == GroupMovie.movie_id,
                    MovieWatchRegion.region == region,
                ),
            )
            .where(
                Movie.tmdb_id.is_not(None),
                or_(
                    MovieWatchRegion.fetched_at.is_(None),
                    MovieWatchRegion.fetched_at < stale_before,
                ),
                or_(
                    MovieWatchRegion.last_error.is_(None),
                    MovieWatchRegion.last_attempt_at.is_(None),
                    MovieWatchRegion.last_attempt_at < backoff_before,
                ),
            )
            .distinct()
            .order_by(GroupMovie.movie_id)
            .limit(limit)
        )
    )
