from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session, sessionmaker

from app.models.movie import Movie
from app.models.watch import MovieWatchProvider, MovieWatchRegion
from app.services.watch_providers import (
    RefreshOutcome,
    build_availability,
    failure_backoff_active,
    get_watch_availability,
    is_fresh,
    mark_region_failed,
    mark_watch_region_failed_unless_newer_sync,
    parse_watch_providers,
    refresh_watch_availability,
    refresh_watch_availability_sync,
    upsert_watch_region_sync,
)

PAYLOAD = {
    "results": {
        "PL": {
            "link": "https://www.themoviedb.org/movie/1/watch?locale=PL",
            "flatrate": [
                {
                    "provider_id": 8,
                    "provider_name": "Netflix",
                    "logo_path": "/netflix.jpg",
                    "display_priority": 2,
                },
                {
                    "provider_id": 2,
                    "provider_name": "Apple TV",
                    "logo_path": "/apple.jpg",
                    "display_priority": 1,
                },
                {
                    "provider_id": 8,
                    "provider_name": "Netflix",
                    "logo_path": "/netflix.jpg",
                    "display_priority": 2,
                },
            ],
        }
    }
}


def test_parse_watch_providers_groups_and_sorts_offers() -> None:
    parsed = parse_watch_providers(PAYLOAD, "PL")

    assert parsed is not None
    assert parsed.link == "https://www.themoviedb.org/movie/1/watch?locale=PL"
    assert [offer.provider_name for offer in parsed.offers["flatrate"]] == ["Apple TV", "Netflix"]
    assert parsed.offers["rent"] == ()


def test_parse_watch_providers_marks_a_region_without_offers() -> None:
    parsed = parse_watch_providers({"results": {"PL": {"link": None}}}, "PL")

    assert parsed is not None
    assert parsed.link is None
    assert all(not offers for offers in parsed.offers.values())


def test_parse_watch_providers_rejects_an_invalid_payload() -> None:
    assert parse_watch_providers({"results": []}, "PL") is None


def test_build_availability_builds_logo_urls() -> None:
    parsed = parse_watch_providers(PAYLOAD, "PL")
    assert parsed is not None

    availability = build_availability(
        region="PL",
        link=parsed.link,
        fetched_at=datetime.now(UTC),
        offers=parsed.offers,
        stale=False,
    )

    assert availability.offers.flatrate[0].logo_url == "https://image.tmdb.org/t/p/w92/apple.jpg"
    assert availability.offers.rent == []


def test_is_fresh_uses_the_ttl() -> None:
    now = datetime.now(UTC)

    assert is_fresh(now - timedelta(minutes=1), 3600) is True
    assert is_fresh(now - timedelta(hours=2), 3600) is False
    assert is_fresh(None, 3600) is False


class FakeTMDB:
    def __init__(self) -> None:
        self.calls = 0

    async def get_watch_providers(self, tmdb_id: int, media_type: str) -> dict[str, object]:
        self.calls += 1
        return PAYLOAD


async def test_get_watch_availability_refreshes_and_caches(db_session: AsyncSession) -> None:
    movie = Movie(tmdb_id=1, title="Dune", media_type="movie")
    db_session.add(movie)
    await db_session.commit()
    await db_session.refresh(movie)
    tmdb = FakeTMDB()

    availability = await get_watch_availability(db_session, movie, "PL", 24 * 60 * 60, tmdb)
    again = await get_watch_availability(db_session, movie, "PL", 24 * 60 * 60, tmdb)

    assert availability is not None
    assert availability.stale is False
    assert availability.offers.flatrate[0].name == "Apple TV"
    assert again is not None
    assert again.offers.flatrate[0].name == "Apple TV"
    assert tmdb.calls == 1


class UnavailableTMDB:
    async def get_watch_providers(self, tmdb_id: int, media_type: str) -> None:
        return None


async def test_first_watch_failure_records_the_region_error(db_session: AsyncSession) -> None:
    movie = Movie(tmdb_id=77, title="Dune", media_type="movie")
    db_session.add(movie)
    await db_session.commit()
    await db_session.refresh(movie)

    availability = await get_watch_availability(db_session, movie, "PL", 24 * 60 * 60, UnavailableTMDB())

    assert availability is None
    row = await db_session.get(MovieWatchRegion, (movie.id, "PL"))
    assert row is not None
    await db_session.refresh(row)
    assert row.last_error == "TMDB unavailable"
    assert row.last_attempt_at is not None


async def test_recent_failure_backoff_does_not_call_tmdb(db_session: AsyncSession) -> None:
    movie = Movie(tmdb_id=78, title="Dune", media_type="movie")
    db_session.add(movie)
    await db_session.flush()
    db_session.add(
        MovieWatchRegion(
            movie_id=movie.id,
            region="PL",
            last_error="TMDB unavailable",
            last_attempt_at=datetime.now(UTC),
        )
    )
    await db_session.commit()
    await db_session.refresh(movie)
    tmdb = FakeTMDB()

    availability = await get_watch_availability(db_session, movie, "PL", 24 * 60 * 60, tmdb)

    assert availability is None
    assert tmdb.calls == 0


async def test_get_watch_availability_replaces_an_existing_snapshot(db_session: AsyncSession) -> None:
    movie = Movie(tmdb_id=79, title="Dune", media_type="movie")
    db_session.add(movie)
    await db_session.flush()
    db_session.add(
        MovieWatchRegion(
            movie_id=movie.id,
            region="PL",
            tmdb_link="https://old.example",
            fetched_at=datetime.now(UTC) - timedelta(days=2),
            offer_count=1,
        )
    )
    await db_session.flush()
    db_session.add(
        MovieWatchProvider(
            movie_id=movie.id,
            region="PL",
            offer_type="flatrate",
            provider_id=99,
            provider_name="Old Provider",
        )
    )
    await db_session.commit()
    await db_session.refresh(movie)
    tmdb = FakeTMDB()

    availability = await get_watch_availability(db_session, movie, "PL", 24 * 60 * 60, tmdb)

    assert availability is not None
    assert availability.stale is False
    assert {offer.name for offer in availability.offers.flatrate} == {"Apple TV", "Netflix"}
    row = await db_session.get(MovieWatchRegion, (movie.id, "PL"))
    assert row is not None
    await db_session.refresh(row)
    assert row.tmdb_link == "https://www.themoviedb.org/movie/1/watch?locale=PL"
    providers = list(
        await db_session.scalars(select(MovieWatchProvider).where(MovieWatchProvider.movie_id == movie.id))
    )
    assert {provider.provider_name for provider in providers} == {"Apple TV", "Netflix"}


async def test_failed_refresh_of_an_existing_snapshot_keeps_cached_data(db_session: AsyncSession) -> None:
    movie = Movie(tmdb_id=80, title="Dune", media_type="movie")
    db_session.add(movie)
    await db_session.flush()
    db_session.add(
        MovieWatchRegion(
            movie_id=movie.id,
            region="PL",
            tmdb_link="https://old.example",
            fetched_at=datetime.now(UTC) - timedelta(days=2),
            offer_count=1,
        )
    )
    await db_session.flush()
    db_session.add(
        MovieWatchProvider(
            movie_id=movie.id,
            region="PL",
            offer_type="flatrate",
            provider_id=99,
            provider_name="Old Provider",
        )
    )
    await db_session.commit()
    await db_session.refresh(movie)

    availability = await get_watch_availability(db_session, movie, "PL", 24 * 60 * 60, UnavailableTMDB())

    assert availability is not None
    assert availability.stale is True
    assert availability.link == "https://old.example"
    assert [offer.name for offer in availability.offers.flatrate] == ["Old Provider"]
    row = await db_session.get(MovieWatchRegion, (movie.id, "PL"))
    assert row is not None
    await db_session.refresh(row)
    assert row.last_error == "TMDB unavailable"


async def test_failed_refresh_does_not_overwrite_a_newer_snapshot(db_session: AsyncSession) -> None:
    movie = Movie(tmdb_id=82, title="Dune", media_type="movie")
    db_session.add(movie)
    await db_session.flush()
    db_session.add(
        MovieWatchRegion(
            movie_id=movie.id,
            region="PL",
            tmdb_link="https://old.example",
            fetched_at=datetime.now(UTC) - timedelta(days=2),
            offer_count=1,
        )
    )
    await db_session.commit()
    await db_session.refresh(movie)
    newer = datetime.now(UTC) + timedelta(minutes=5)
    sessionmaker = async_sessionmaker(db_session.bind, expire_on_commit=False)

    class RacingTMDB:
        calls = 0

        async def get_watch_providers(self, tmdb_id: int, media_type: str) -> None:
            self.calls += 1
            async with sessionmaker() as other:
                row = await other.get(MovieWatchRegion, (movie.id, "PL"))
                assert row is not None
                row.fetched_at = newer
                await other.commit()
            return None

    tmdb = RacingTMDB()
    result = await refresh_watch_availability(
        db_session,
        movie,
        "PL",
        tmdb,  # type: ignore[arg-type]
        ttl_seconds=24 * 60 * 60,
    )
    availability = result.availability

    assert result.outcome is RefreshOutcome.FRESH
    assert tmdb.calls == 1
    assert availability is not None
    assert availability.stale is False
    assert availability.fetched_at == newer
    row = await db_session.get(MovieWatchRegion, (movie.id, "PL"))
    assert row is not None
    await db_session.refresh(row)
    assert row.last_error is None
    assert row.last_attempt_at is None
    assert row.fetched_at == newer


class TransactionCheckingTMDB:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.in_transaction: bool | None = None

    async def get_watch_providers(self, tmdb_id: int, media_type: str) -> dict[str, object]:
        self.in_transaction = self.session.in_transaction()
        return PAYLOAD


async def test_get_watch_availability_releases_the_transaction_before_tmdb(
    db_session: AsyncSession,
) -> None:
    movie = Movie(tmdb_id=84, title="Dune", media_type="movie")
    db_session.add(movie)
    await db_session.commit()
    await db_session.refresh(movie)

    tmdb = TransactionCheckingTMDB(db_session)
    availability = await get_watch_availability(db_session, movie, "PL", 24 * 60 * 60, tmdb)  # type: ignore[arg-type]

    assert availability is not None
    assert tmdb.in_transaction is False


async def test_async_success_does_not_overwrite_a_newer_snapshot(db_session: AsyncSession) -> None:
    movie = Movie(tmdb_id=88, title="Dune", media_type="movie")
    db_session.add(movie)
    await db_session.flush()
    db_session.add(
        MovieWatchRegion(
            movie_id=movie.id,
            region="PL",
            tmdb_link="https://old.example",
            fetched_at=datetime.now(UTC) - timedelta(days=2),
        )
    )
    await db_session.commit()
    await db_session.refresh(movie)
    newer = datetime.now(UTC) + timedelta(minutes=5)
    sessionmaker = async_sessionmaker(db_session.bind, expire_on_commit=False)

    class RacingTMDB:
        calls = 0

        async def get_watch_providers(self, tmdb_id: int, media_type: str) -> dict[str, object]:
            self.calls += 1
            async with sessionmaker() as other:
                row = await other.get(MovieWatchRegion, (movie.id, "PL"))
                assert row is not None
                row.fetched_at = newer
                row.tmdb_link = "https://newer.example"
                await other.commit()
            return PAYLOAD

    tmdb = RacingTMDB()
    result = await refresh_watch_availability(
        db_session,
        movie,
        "PL",
        tmdb,  # type: ignore[arg-type]
        ttl_seconds=24 * 60 * 60,
        force=True,
    )

    assert tmdb.calls == 1
    assert result.outcome is RefreshOutcome.FRESH
    assert result.availability is not None
    assert result.availability.link == "https://newer.example"
    assert result.availability.fetched_at == newer


class SyncTransactionCheckingClient:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.in_transaction: bool | None = None

    def get_watch_providers(self, tmdb_id: int, media_type: str) -> dict[str, object]:
        self.in_transaction = self.session.in_transaction()
        return PAYLOAD


def test_sync_refresh_releases_the_transaction_before_tmdb(sync_session: Session) -> None:
    movie = Movie(tmdb_id=89, title="Dune", media_type="movie")
    sync_session.add(movie)
    sync_session.commit()
    sync_session.refresh(movie)
    client = SyncTransactionCheckingClient(sync_session)

    outcome = refresh_watch_availability_sync(
        sync_session,
        movie,
        "PL",
        client,  # type: ignore[arg-type]
        ttl_seconds=24 * 60 * 60,
    )

    assert outcome is RefreshOutcome.UPDATED
    assert client.in_transaction is False


def test_mark_region_failed_keeps_a_newer_attempt() -> None:
    newer = datetime.now(UTC)
    row = MovieWatchRegion(
        movie_id=1,
        region="PL",
        last_attempt_at=newer,
        last_error="newer error",
    )

    mark_region_failed(row, newer - timedelta(minutes=1))

    assert row.last_attempt_at == newer
    assert row.last_error == "newer error"


class MalformedTMDB:
    async def get_watch_providers(self, tmdb_id: int, media_type: str) -> dict[str, object]:
        raise ValueError("invalid payload")


async def test_malformed_async_payload_records_a_failure(db_session: AsyncSession) -> None:
    movie = Movie(tmdb_id=85, title="Dune", media_type="movie")
    db_session.add(movie)
    await db_session.commit()
    await db_session.refresh(movie)

    availability = await get_watch_availability(db_session, movie, "PL", 24 * 60 * 60, MalformedTMDB())

    assert availability is None
    row = await db_session.get(MovieWatchRegion, (movie.id, "PL"))
    assert row is not None
    await db_session.refresh(row)
    assert row.last_error == "TMDB unavailable"


class MalformedSyncTMDB:
    def get_watch_providers(self, tmdb_id: int, media_type: str) -> dict[str, object]:
        raise ValueError("invalid payload")


def test_malformed_sync_payload_records_a_failure(sync_session: Session) -> None:
    movie = Movie(tmdb_id=86, title="Dune", media_type="movie")
    sync_session.add(movie)
    sync_session.commit()
    sync_session.refresh(movie)
    attempt_started_at = datetime.now(UTC)

    outcome = refresh_watch_availability_sync(
        sync_session,
        movie,
        "PL",
        MalformedSyncTMDB(),  # type: ignore[arg-type]
        ttl_seconds=24 * 60 * 60,
        now=attempt_started_at,
    )

    assert outcome is RefreshOutcome.FAILED
    sync_session.commit()
    row = sync_session.get(MovieWatchRegion, (movie.id, "PL"))
    assert row is not None
    assert row.last_error == "TMDB unavailable"
    assert row.last_attempt_at == attempt_started_at


class SyncSuccessTMDB:
    def get_watch_providers(self, tmdb_id: int, media_type: str) -> dict[str, object]:
        return PAYLOAD


def test_sync_success_does_not_overwrite_a_newer_snapshot(sync_session: Session) -> None:
    movie = Movie(tmdb_id=87, title="Dune", media_type="movie")
    sync_session.add(movie)
    sync_session.commit()
    sync_session.refresh(movie)
    newer = datetime.now(UTC) + timedelta(minutes=5)
    sync_session.add(
        MovieWatchRegion(
            movie_id=movie.id,
            region="PL",
            tmdb_link="https://newer.example",
            fetched_at=newer,
            offer_count=1,
        )
    )
    sync_session.flush()
    sync_session.add(
        MovieWatchProvider(
            movie_id=movie.id,
            region="PL",
            offer_type="flatrate",
            provider_id=99,
            provider_name="Old Provider",
        )
    )
    sync_session.commit()

    outcome = refresh_watch_availability_sync(
        sync_session,
        movie,
        "PL",
        SyncSuccessTMDB(),  # type: ignore[arg-type]
        ttl_seconds=24 * 60 * 60,
        force=True,
        now=datetime.now(UTC) - timedelta(minutes=10),
    )

    assert outcome is RefreshOutcome.FRESH
    sync_session.expire_all()
    row = sync_session.get(MovieWatchRegion, (movie.id, "PL"))
    assert row is not None
    assert row.tmdb_link == "https://newer.example"
    providers = list(sync_session.scalars(select(MovieWatchProvider).where(MovieWatchProvider.movie_id == movie.id)))
    assert {provider.provider_name for provider in providers} == {"Old Provider"}


def test_sync_failure_does_not_overwrite_a_newer_snapshot(sync_session: Session) -> None:
    movie = Movie(tmdb_id=83, title="Dune", media_type="movie")
    sync_session.add(movie)
    sync_session.commit()
    sync_session.refresh(movie)
    newer = datetime.now(UTC) + timedelta(minutes=5)
    sync_session.add(
        MovieWatchRegion(
            movie_id=movie.id,
            region="PL",
            tmdb_link="https://newer.example",
            fetched_at=newer,
            offer_count=1,
        )
    )
    sync_session.commit()

    newer_found = mark_watch_region_failed_unless_newer_sync(
        sync_session,
        movie.id,
        "PL",
        attempt_started_at=datetime.now(UTC),
    )

    assert newer_found is True
    sync_session.expire_all()
    row = sync_session.get(MovieWatchRegion, (movie.id, "PL"))
    assert row is not None
    assert row.last_error is None
    assert row.last_attempt_at is None
    assert row.fetched_at == newer


async def test_pending_region_row_is_flushed_before_the_lock(db_session: AsyncSession) -> None:
    movie = Movie(tmdb_id=84, title="Dune", media_type="movie")
    db_session.add(movie)
    await db_session.flush()
    db_session.add(
        MovieWatchRegion(
            movie_id=movie.id,
            region="PL",
            fetched_at=datetime.now(UTC) - timedelta(days=2),
        )
    )

    await get_watch_availability(db_session, movie, "PL", 24 * 60 * 60, UnavailableTMDB())

    rows = list(await db_session.scalars(select(MovieWatchRegion).where(MovieWatchRegion.movie_id == movie.id)))
    assert len(rows) == 1
    assert rows[0].last_error == "TMDB unavailable"


class LockTimeoutTMDB:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_watch_providers(self, tmdb_id: int, media_type: str) -> dict[str, object]:
        await self.session.execute(text("SET LOCAL lock_timeout = '100ms'"))
        return PAYLOAD


async def test_upsert_waits_for_an_existing_region_lock(db_session: AsyncSession) -> None:
    movie = Movie(tmdb_id=81, title="Dune", media_type="movie")
    db_session.add(movie)
    await db_session.flush()
    db_session.add(
        MovieWatchRegion(
            movie_id=movie.id,
            region="PL",
            fetched_at=datetime.now(UTC) - timedelta(days=2),
        )
    )
    await db_session.commit()
    await db_session.refresh(movie)
    sessionmaker = async_sessionmaker(db_session.bind, expire_on_commit=False)

    async with sessionmaker() as other:
        await other.execute(
            select(MovieWatchRegion)
            .where(MovieWatchRegion.movie_id == movie.id, MovieWatchRegion.region == "PL")
            .with_for_update()
        )
        with pytest.raises(OperationalError):
            await get_watch_availability(
                db_session,
                movie,
                "PL",
                24 * 60 * 60,
                LockTimeoutTMDB(db_session),  # type: ignore[arg-type]
            )
        await other.rollback()


class SyncUnavailableClient:
    def __init__(self) -> None:
        self.calls = 0

    def get_watch_providers(self, tmdb_id: int, media_type: str) -> None:
        self.calls += 1
        return None


def test_sync_refresh_records_failure_and_then_backs_off(sync_session: Session) -> None:
    movie = Movie(tmdb_id=801, title="Dune", media_type="movie")
    sync_session.add(movie)
    sync_session.commit()
    client = SyncUnavailableClient()

    failed = refresh_watch_availability_sync(
        sync_session,
        movie,
        "PL",
        client,
        ttl_seconds=3600,
    )
    sync_session.commit()
    backed_off = refresh_watch_availability_sync(
        sync_session,
        movie,
        "PL",
        client,
        ttl_seconds=3600,
    )

    row = sync_session.get(MovieWatchRegion, (movie.id, "PL"))
    assert failed is RefreshOutcome.FAILED
    assert backed_off is RefreshOutcome.BACKOFF
    assert client.calls == 1
    assert row is not None
    assert row.last_error == "TMDB unavailable"


def test_sync_refresh_skips_a_fresh_snapshot(sync_session: Session) -> None:
    movie = Movie(tmdb_id=802, title="Dune", media_type="movie")
    sync_session.add(movie)
    sync_session.flush()
    sync_session.add(MovieWatchRegion(movie_id=movie.id, region="PL", fetched_at=datetime.now(UTC)))
    sync_session.commit()
    client = SyncUnavailableClient()

    outcome = refresh_watch_availability_sync(
        sync_session,
        movie,
        "PL",
        client,
        ttl_seconds=3600,
    )

    assert outcome is RefreshOutcome.FRESH
    assert client.calls == 0


def test_failure_backoff_uses_a_fifteen_minute_window() -> None:
    now = datetime.now(UTC)
    row = MovieWatchRegion(movie_id=1, region="PL", last_error="TMDB unavailable")

    row.last_attempt_at = now - timedelta(minutes=14, seconds=59)
    assert failure_backoff_active(row, now) is True
    row.last_attempt_at = now - timedelta(minutes=15, seconds=1)
    assert failure_backoff_active(row, now) is False
    row.last_error = None
    assert failure_backoff_active(row, now) is False
    row.last_error = "TMDB unavailable"
    row.last_attempt_at = None
    assert failure_backoff_active(row, now) is False


def test_sync_failure_over_a_newer_snapshot_reports_fresh(sync_session: Session) -> None:
    movie = Movie(tmdb_id=803, title="Dune", media_type="movie")
    sync_session.add(movie)
    sync_session.commit()
    sync_session.refresh(movie)
    newer = datetime.now(UTC) + timedelta(minutes=5)
    maker = sessionmaker(bind=sync_session.bind, expire_on_commit=False)

    class RacingClient:
        def get_watch_providers(self, tmdb_id: int, media_type: str) -> None:
            with maker() as other:
                other.add(
                    MovieWatchRegion(
                        movie_id=movie.id,
                        region="PL",
                        fetched_at=newer,
                        offer_count=1,
                    )
                )
                other.commit()
            return None

    outcome = refresh_watch_availability_sync(
        sync_session,
        movie,
        "PL",
        RacingClient(),
        ttl_seconds=3600,
    )

    assert outcome is RefreshOutcome.FRESH


def test_mark_failure_returns_false_when_it_records_the_failure(sync_session: Session) -> None:
    movie = Movie(tmdb_id=804, title="Dune", media_type="movie")
    sync_session.add(movie)
    sync_session.commit()

    newer_found = mark_watch_region_failed_unless_newer_sync(
        sync_session,
        movie.id,
        "PL",
        attempt_started_at=datetime.now(UTC),
    )
    sync_session.commit()

    assert newer_found is False
    row = sync_session.get(MovieWatchRegion, (movie.id, "PL"))
    assert row is not None
    assert row.last_error == "TMDB unavailable"


def test_upsert_returns_the_applied_timestamp(sync_session: Session) -> None:
    movie = Movie(tmdb_id=805, title="Dune", media_type="movie")
    sync_session.add(movie)
    sync_session.commit()
    parsed = parse_watch_providers(PAYLOAD, "PL")
    assert parsed is not None

    applied_at = upsert_watch_region_sync(
        sync_session,
        movie.id,
        "PL",
        parsed,
        datetime.now(UTC),
    )
    sync_session.commit()

    assert applied_at is not None
    row = sync_session.get(MovieWatchRegion, (movie.id, "PL"))
    assert row is not None
    assert row.fetched_at == applied_at
