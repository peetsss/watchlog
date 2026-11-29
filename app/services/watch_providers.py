from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.clients.tmdb import AsyncMovieClient
from app.clients.tmdb_payload import as_int, as_list, as_str
from app.models.movie import Movie
from app.models.watch import MovieWatchProvider, MovieWatchRegion
from app.schemas.watch import WatchAvailability, WatchOffers, WatchProviderRef

OFFER_TYPES: Final[tuple[str, ...]] = ("flatrate", "free", "ads", "rent", "buy")
WATCH_LOGO_BASE_URL: Final[str] = "https://image.tmdb.org/t/p/w92"
TMDB_UNAVAILABLE: Final[str] = "TMDB unavailable"
WATCH_FAILURE_BACKOFF_SECONDS: Final[int] = 15 * 60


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


def is_fresh(fetched_at: datetime | None, ttl_seconds: int) -> bool:
    if fetched_at is None:
        return False
    return fetched_at >= datetime.now(UTC) - timedelta(seconds=ttl_seconds)


def failure_backoff_active(row: MovieWatchRegion, now: datetime | None = None) -> bool:
    if row.last_error is None or row.last_attempt_at is None:
        return False
    moment = now or datetime.now(UTC)
    return row.last_attempt_at > moment - timedelta(seconds=WATCH_FAILURE_BACKOFF_SECONDS)


def mark_region_failed(row: MovieWatchRegion, now: datetime | None = None) -> None:
    row.last_attempt_at = now or datetime.now(UTC)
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
) -> WatchAvailability:
    now = datetime.now(UTC)
    row = await _lock_region_async(db, movie_id, region)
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


async def get_watch_availability(
    db: AsyncSession,
    movie: Movie,
    region: str,
    settings_ttl_seconds: int,
    tmdb: AsyncMovieClient,
    *,
    refresh: bool = True,
) -> WatchAvailability | None:
    cached = await load_cached_availability(db, {movie.id}, region, settings_ttl_seconds)
    existing = cached.get(movie.id)
    if existing is not None and not existing.stale:
        return existing
    if not refresh or movie.tmdb_id is None:
        return existing

    row = await db.get(MovieWatchRegion, (movie.id, region))
    if row is not None and failure_backoff_active(row):
        return existing

    attempt_started_at = datetime.now(UTC)
    payload = await tmdb.get_watch_providers(movie.tmdb_id, movie.media_type)
    parsed = parse_watch_providers(payload, region) if payload is not None else None
    if parsed is None:
        row = await _lock_region_async(db, movie.id, region)
        if row.fetched_at is None or row.fetched_at < attempt_started_at:
            mark_region_failed(row)
        await db.commit()
        return existing
    availability = await _upsert_async(db, movie.id, region, parsed)
    await db.commit()
    return availability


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
    attempt_started_at: datetime | None = None,
) -> None:
    row = _lock_region_sync(session, movie_id, region)
    if attempt_started_at is not None and row.fetched_at is not None and row.fetched_at >= attempt_started_at:
        return
    mark_region_failed(row)


def upsert_watch_region_sync(
    session: Session,
    movie_id: int,
    region: str,
    parsed: ParsedWatchRegion,
) -> None:
    now = datetime.now(UTC)
    row = _lock_region_sync(session, movie_id, region)
    _apply_snapshot(row, parsed, now)
    session.flush()
    session.execute(
        delete(MovieWatchProvider).where(
            MovieWatchProvider.movie_id == movie_id,
            MovieWatchProvider.region == region,
        )
    )
    session.add_all(list(_provider_rows(movie_id, region, parsed)))
