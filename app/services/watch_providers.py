import logging
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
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
from app.services.watch_policy import (
    WATCH_FAILURE_BACKOFF_SECONDS,
    RefreshOutcome,
    WatchRefreshPolicy,
    is_fresh,
    mark_region_failed,
)
from app.services.watch_policy import (
    failure_backoff_active as failure_backoff_active,
)

OFFER_TYPES: Final[tuple[str, ...]] = ("flatrate", "free", "ads", "rent", "buy")
WATCH_LOGO_BASE_URL: Final[str] = "https://image.tmdb.org/t/p/w92"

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


@dataclass(frozen=True)
class RefreshResult:
    availability: WatchAvailability | None
    outcome: RefreshOutcome

    @classmethod
    def for_outcome(
        cls,
        availability: WatchAvailability | None,
        outcome: RefreshOutcome,
    ) -> RefreshResult:
        return cls(availability=availability, outcome=outcome)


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


def _region_insert(movie_id: int, region: str):
    return (
        pg_insert(MovieWatchRegion)
        .values(movie_id=movie_id, region=region)
        .on_conflict_do_nothing(index_elements=["movie_id", "region"])
    )


def _region_select(movie_id: int, region: str):
    return (
        select(MovieWatchRegion)
        .where(MovieWatchRegion.movie_id == movie_id, MovieWatchRegion.region == region)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _provider_delete(movie_id: int, region: str):
    return delete(MovieWatchProvider).where(
        MovieWatchProvider.movie_id == movie_id,
        MovieWatchProvider.region == region,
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


@dataclass(frozen=True)
class FinishResult:
    outcome: RefreshOutcome
    applied_at: datetime | None
    newer: bool


def begin_refresh(
    row: MovieWatchRegion | None,
    *,
    tmdb_id: int | None,
    ttl_seconds: int,
    force: bool,
    now: datetime,
) -> tuple[WatchRefreshPolicy, RefreshOutcome | None]:
    policy = WatchRefreshPolicy(tmdb_id, ttl_seconds, force, now)
    return policy, policy.decision(row)


def finish_refresh(
    session: Session,
    *,
    movie_id: int,
    region: str,
    policy: WatchRefreshPolicy,
    parsed: ParsedWatchRegion | None,
    attempt_started_at: datetime,
) -> FinishResult:
    if parsed is None:
        newer = mark_watch_region_failed_unless_newer_sync(
            session,
            movie_id,
            region,
            attempt_started_at=attempt_started_at,
        )
        return FinishResult(
            outcome=policy.failure_outcome(newer=newer),
            applied_at=None,
            newer=newer,
        )
    applied_at = upsert_watch_region_sync(session, movie_id, region, parsed, attempt_started_at)
    return FinishResult(
        outcome=policy.success_outcome(updated=applied_at is not None),
        applied_at=applied_at,
        newer=False,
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
    row = await db.get(MovieWatchRegion, (movie_id, region))
    policy, decision = begin_refresh(
        row,
        tmdb_id=tmdb_id,
        ttl_seconds=ttl_seconds,
        force=force,
        now=moment,
    )
    if decision is not None:
        return RefreshResult.for_outcome(existing, decision)

    if commit:
        await db.commit()
    try:
        payload = await tmdb.get_watch_providers(tmdb_id, media_type)
        parsed = parse_watch_providers(payload, region) if payload is not None else None
    except Exception:
        logger.warning("TMDB watch-provider fetch failed for movie %s in %s", movie_id, region, exc_info=True)
        parsed = None

    finished = await db.run_sync(
        lambda session: finish_refresh(
            session,
            movie_id=movie_id,
            region=region,
            policy=policy,
            parsed=parsed,
            attempt_started_at=moment,
        )
    )
    if commit:
        await db.commit()
    if finished.applied_at is not None:
        availability = build_availability(
            region=region,
            link=parsed.link if parsed is not None else None,
            fetched_at=finished.applied_at,
            offers=parsed.offers if parsed is not None else {},
            stale=False,
        )
        return RefreshResult.for_outcome(availability, finished.outcome)
    availability = existing
    if parsed is None:
        if finished.newer:
            availability = (await load_cached_availability(db, {movie_id}, region, ttl_seconds)).get(movie_id)
    else:
        availability = (await load_cached_availability(db, {movie_id}, region, ttl_seconds)).get(movie_id)
    return RefreshResult.for_outcome(availability, finished.outcome)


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
    session.execute(_region_insert(movie_id, region))
    row = session.scalar(_region_select(movie_id, region))
    if row is None:
        raise RuntimeError(f"Could not lock watch region for movie {movie_id} and region {region}")
    return row


def mark_watch_region_failed_unless_newer_sync(
    session: Session,
    movie_id: int,
    region: str,
    *,
    attempt_started_at: datetime,
) -> bool:
    row = _lock_region_sync(session, movie_id, region)
    if row.fetched_at is not None and row.fetched_at >= attempt_started_at:
        return True
    mark_region_failed(row, attempt_started_at)
    return False


def upsert_watch_region_sync(
    session: Session,
    movie_id: int,
    region: str,
    parsed: ParsedWatchRegion,
    attempt_started_at: datetime,
) -> datetime | None:
    row = _lock_region_sync(session, movie_id, region)
    if row.fetched_at is not None and row.fetched_at >= attempt_started_at:
        return None
    now = datetime.now(UTC)
    _apply_snapshot(row, parsed, now)
    session.flush()
    session.execute(_provider_delete(movie_id, region))
    session.add_all(list(_provider_rows(movie_id, region, parsed)))
    return now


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
    moment = now or datetime.now(UTC)
    row = session.get(MovieWatchRegion, (movie_id, region))
    policy, decision = begin_refresh(
        row,
        tmdb_id=tmdb_id,
        ttl_seconds=ttl_seconds,
        force=force,
        now=moment,
    )
    if decision is not None:
        return decision

    if commit:
        session.commit()
    try:
        payload = client.get_watch_providers(tmdb_id, media_type)
        parsed = parse_watch_providers(payload, region) if payload is not None else None
    except Exception:
        logger.warning("TMDB watch-provider fetch failed for movie %s in %s", movie_id, region, exc_info=True)
        parsed = None
    return finish_refresh(
        session,
        movie_id=movie_id,
        region=region,
        policy=policy,
        parsed=parsed,
        attempt_started_at=moment,
    ).outcome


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
