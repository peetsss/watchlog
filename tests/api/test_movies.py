from collections.abc import Callable
from datetime import date

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from app.api.deps import get_query_embedding, get_tmdb_client
from app.models.search_event import SearchEvent
from app.schemas.movies import MovieSearchResult
from tests.api.helpers import csrf_headers, current_csrf, register_member


class FakeTMDB:
    def __init__(
        self,
        results: list[MovieSearchResult] | None,
        watch_payload: dict[str, object] | None = None,
    ) -> None:
        self.results = results
        self.watch_payload = watch_payload

    async def search(self, query: str) -> list[MovieSearchResult] | None:
        return self.results

    async def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object] | None:
        return None

    async def get_watch_providers(self, tmdb_id: int, media_type: str) -> dict[str, object] | None:
        return self.watch_payload


class FakeEmbeddings:
    def __init__(self, vector: list[float] | None = None) -> None:
        self.vector = vector

    async def get(self, query: str) -> list[float] | None:
        return self.vector


@pytest.fixture(autouse=True)
def _search_dependencies(app: FastAPI) -> None:
    app.dependency_overrides[get_query_embedding] = lambda: FakeEmbeddings()
    app.dependency_overrides[get_tmdb_client] = lambda: FakeTMDB([])


WATCH_PAYLOAD = {
    "results": {
        "PL": {
            "link": "https://www.themoviedb.org/movie/438631/watch?locale=PL",
            "flatrate": [
                {
                    "provider_id": 8,
                    "provider_name": "Netflix",
                    "logo_path": "/netflix.jpg",
                    "display_priority": 1,
                }
            ],
            "rent": [
                {
                    "provider_id": 2,
                    "provider_name": "Apple TV",
                    "logo_path": "/apple.jpg",
                    "display_priority": 1,
                }
            ],
        }
    }
}

SEARCH_RESULTS = [
    MovieSearchResult(
        tmdb_id=438631,
        title="Dune",
        year="2021",
        poster_url="https://image.tmdb.org/t/p/w500/dune.jpg",
        media_type="movie",
    ),
    MovieSearchResult(
        tmdb_id=999,
        title="Another Movie",
        year="2020",
        poster_url=None,
        media_type="movie",
    ),
]


async def test_search_requires_authentication(client: AsyncClient) -> None:
    response = await client.get("/api/movies/search", params={"q": "Dune"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


async def test_search_returns_local_results(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_id = movie_factory(
        tmdb_id=438631,
        title="Dune",
        description="A noble family at war.",
        release_date=date(2021, 10, 22),
    )

    response = await client.get("/api/movies/search", params={"q": "Dune"})

    assert response.status_code == 200
    movies = response.json()["movies"]
    assert len(movies) == 1
    assert movies[0]["tmdb_id"] == 438631
    assert movies[0]["movie_id"] == movie_id
    assert movies[0]["year"] == "2021"
    assert movies[0]["source"] == "local"


async def test_search_falls_back_to_tmdb_when_local_is_weak(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_factory(tmdb_id=438631, title="Dune", description="A noble family at war.")
    app.dependency_overrides[get_tmdb_client] = lambda: FakeTMDB(SEARCH_RESULTS)

    response = await client.get("/api/movies/search", params={"q": "Dune"})

    assert response.status_code == 200
    movies = response.json()["movies"]
    assert [movie["tmdb_id"] for movie in movies] == [438631, 999]
    assert movies[0]["source"] == "local"
    assert movies[1]["source"] == "tmdb"


async def test_search_filters_media_type_and_year(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_factory(tmdb_id=111, title="Dune", release_date=date(2021, 10, 22))
    movie_factory(tmdb_id=222, title="Dune Series", media_type="series", release_date=date(2024, 1, 1))

    series = await client.get(
        "/api/movies/search",
        params={"q": "Dune", "media_type": "series", "year": 2024},
    )
    movie = await client.get(
        "/api/movies/search",
        params={"q": "Dune", "media_type": "movie", "year": 2021},
    )
    missing = await client.get(
        "/api/movies/search",
        params={"q": "Dune", "year": 1999},
    )

    assert [item["tmdb_id"] for item in series.json()["movies"]] == [222]
    assert [item["tmdb_id"] for item in movie.json()["movies"]] == [111]
    assert missing.json()["movies"] == []


async def test_search_paginates_local_results(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    for index in range(3):
        movie_factory(
            tmdb_id=100 + index,
            title=f"Dune {index}",
            release_date=date(2021, 1, 1),
            vote_count=100 - index,
        )

    first = await client.get("/api/movies/search", params={"q": "Dune", "limit": 2})
    second = await client.get("/api/movies/search", params={"q": "Dune", "limit": 2, "offset": 2})

    assert len(first.json()["movies"]) == 2
    assert len(second.json()["movies"]) == 1


async def test_search_records_an_event(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_id = movie_factory(tmdb_id=438631, title="Dune", release_date=date(2021, 10, 22))

    await client.get("/api/movies/search", params={"q": "Dune"})

    async with app.state.sessionmaker() as session:
        event = await session.scalar(select(SearchEvent).order_by(SearchEvent.id.desc()))
    assert event is not None
    assert event.event_type == "search"
    assert event.query == "Dune"
    assert event.strategy == "lexical"
    assert event.result_count == 1
    assert event.result_movie_ids == [movie_id]
    assert event.used_tmdb_fallback is False
    assert event.latency_ms is not None


async def test_search_records_click_and_add_events(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_id = movie_factory(tmdb_id=111, title="Dune")
    headers = csrf_headers(current_csrf(client))

    for event_type in ("click", "add"):
        response = await client.post(
            "/api/movies/search/events",
            json={
                "event_type": event_type,
                "query": "Dune",
                "movie_id": movie_id,
                "tmdb_id": 111,
                "media_type": "movie",
                "position": 0,
            },
            headers=headers,
        )
        assert response.status_code == 204

    async with app.state.sessionmaker() as session:
        events = list(
            await session.scalars(
                select(SearchEvent).where(SearchEvent.event_type.in_(["click", "add"])).order_by(SearchEvent.id)
            )
        )
    assert [event.event_type for event in events] == ["click", "add"]
    assert all(event.movie_id == movie_id for event in events)


async def test_search_returns_empty_when_tmdb_fails(client: AsyncClient, app: FastAPI) -> None:
    await register_member(client)
    app.dependency_overrides[get_tmdb_client] = lambda: FakeTMDB(None)

    response = await client.get("/api/movies/search", params={"q": "Dune"})

    assert response.status_code == 200
    assert response.json()["movies"] == []


async def test_search_validates_the_query(client: AsyncClient) -> None:
    await register_member(client)

    response = await client.get("/api/movies/search", params={"q": ""})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


async def test_movie_detail(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_id = movie_factory(
        tmdb_id=438631,
        title="Dune",
        description="A noble family at war.",
        release_date=date(2021, 10, 22),
        runtime=155,
        genres="Science Fiction",
    )
    app.dependency_overrides[get_tmdb_client] = lambda: FakeTMDB([], None)

    response = await client.get(f"/api/movies/{movie_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == movie_id
    assert body["title"] == "Dune"
    assert body["release_date"] == "2021-10-22"
    assert body["runtime"] == 155
    assert body["watch"] is None
    assert "embeddings" not in body


async def test_movie_detail_loads_and_caches_watch_availability(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_id = movie_factory(tmdb_id=438631, title="Dune")
    app.dependency_overrides[get_tmdb_client] = lambda: FakeTMDB([], WATCH_PAYLOAD)

    response = await client.get(f"/api/movies/{movie_id}")

    assert response.status_code == 200
    watch = response.json()["watch"]
    assert watch["region"] == "PL"
    assert watch["link"] == "https://www.themoviedb.org/movie/438631/watch?locale=PL"
    assert watch["stale"] is False
    assert [provider["name"] for provider in watch["offers"]["flatrate"]] == ["Netflix"]
    assert watch["offers"]["flatrate"][0]["logo_url"] == "https://image.tmdb.org/t/p/w92/netflix.jpg"
    assert [provider["name"] for provider in watch["offers"]["rent"]] == ["Apple TV"]


async def test_movie_detail_requires_authentication(client: AsyncClient, movie_factory: Callable[..., int]) -> None:
    movie_id = movie_factory(tmdb_id=1, title="Dune")

    response = await client.get(f"/api/movies/{movie_id}")

    assert response.status_code == 401


async def test_movie_detail_returns_404(client: AsyncClient) -> None:
    await register_member(client)

    response = await client.get("/api/movies/999999")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
