from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.movie import Movie
from app.models.watch import MovieWatchRegion
from app.services.watch_providers import (
    build_availability,
    get_watch_availability,
    is_fresh,
    parse_watch_providers,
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
    assert row.last_error == "TMDB unavailable"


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

    assert availability is not None
    assert availability.stale is True
    assert tmdb.calls == 0
