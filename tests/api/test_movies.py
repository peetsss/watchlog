from collections.abc import Callable
from datetime import date

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select

from app.api.deps import get_query_embedding, get_tmdb_client
from app.models.embedding import MovieEmbedding
from app.models.movie import Movie
from app.models.search_event import SearchEvent
from app.schemas.movies import MovieSearchResult
from tests.api.helpers import csrf_headers, csrf_token, current_csrf, register_member


class FakeTMDB:
    def __init__(
        self,
        results: list[MovieSearchResult] | None,
        watch_payload: dict[str, object] | None = None,
        details_payload: dict[str, object] | None = None,
    ) -> None:
        self.results = results
        self.watch_payload = watch_payload
        self.details_payload = details_payload
        self.search_calls = 0
        self.detail_calls = 0

    async def search(self, query: str) -> list[MovieSearchResult] | None:
        self.search_calls += 1
        return self.results

    async def get_details(self, tmdb_id: int, media_type: str) -> dict[str, object] | None:
        self.detail_calls += 1
        return self.details_payload

    async def get_watch_providers(self, tmdb_id: int, media_type: str) -> dict[str, object] | None:
        return self.watch_payload


class FakeEmbeddings:
    def __init__(self, vector: list[float] | None = None) -> None:
        self.vector = vector
        self.calls: list[str] = []

    async def get(self, query: str) -> list[float] | None:
        self.calls.append(query)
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

CREDITS_PAYLOAD = {
    "id": 438631,
    "credits": {
        "crew": [
            {"name": "Denis Villeneuve", "job": "Director"},
            {"name": "Jon Spaihts", "job": "Screenplay"},
            {"name": "Eric Roth", "job": "Writer"},
        ],
        "cast": [
            {"name": "Timothée Chalamet"},
            {"name": "Rebecca Ferguson"},
            {"name": "Oscar Isaac"},
        ],
    },
}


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


async def test_search_skips_tmdb_with_enough_local_results(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    ids = [
        movie_factory(
            tmdb_id=100 + index,
            title=f"Dune {index}",
            release_date=date(2021, 1, 1),
            vote_count=100 - index,
        )
        for index in range(3)
    ]
    fake = FakeTMDB(SEARCH_RESULTS)
    app.dependency_overrides[get_tmdb_client] = lambda: fake

    response = await client.get("/api/movies/search", params={"q": "Dune", "limit": 2})

    movies = response.json()["movies"]
    assert [movie["movie_id"] for movie in movies] == ids[:2]
    assert fake.search_calls == 0


async def test_search_skips_tmdb_after_the_first_page(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    ids = [
        movie_factory(
            tmdb_id=200 + index,
            title=f"Dune {index}",
            release_date=date(2021, 1, 1),
            vote_count=100 - index,
        )
        for index in range(2)
    ]
    fake = FakeTMDB(SEARCH_RESULTS)
    app.dependency_overrides[get_tmdb_client] = lambda: fake

    response = await client.get("/api/movies/search", params={"q": "Dune", "limit": 1, "offset": 1})

    movies = response.json()["movies"]
    assert [movie["movie_id"] for movie in movies] == [ids[1]]
    assert fake.search_calls == 0


async def test_search_falls_back_with_exactly_two_local_hits(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    for index in range(2):
        movie_factory(
            tmdb_id=300 + index,
            title=f"Dune {index}",
            release_date=date(2021, 1, 1),
            vote_count=100 - index,
        )
    fake = FakeTMDB(SEARCH_RESULTS)
    app.dependency_overrides[get_tmdb_client] = lambda: fake

    response = await client.get("/api/movies/search", params={"q": "Dune"})

    assert fake.search_calls == 1
    assert [movie["source"] for movie in response.json()["movies"][:2]] == ["local", "local"]


async def test_search_falls_back_to_tmdb_when_local_is_weak(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    local_id = movie_factory(tmdb_id=438631, title="Dune", description="A noble family at war.")
    app.dependency_overrides[get_tmdb_client] = lambda: FakeTMDB(SEARCH_RESULTS)

    response = await client.get("/api/movies/search", params={"q": "Dune"})

    assert response.status_code == 200
    movies = response.json()["movies"]
    assert [movie["tmdb_id"] for movie in movies] == [438631, 999]
    assert movies[0]["source"] == "local"
    assert movies[1]["source"] == "tmdb"
    assert movies[1]["movie_id"] is None
    async with app.state.sessionmaker() as session:
        event = await session.scalar(select(SearchEvent).order_by(SearchEvent.id.desc()))
    assert event is not None
    assert event.used_tmdb_fallback is True
    assert event.result_count == 2
    assert event.result_movie_ids == [local_id]


async def test_search_records_hybrid_when_embeddings_exist(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await register_member(client)
    movie_id = movie_factory(tmdb_id=111, title="Dune", release_date=date(2021, 10, 22))
    vector = [1.0] + [0.0] * 1023
    app.dependency_overrides[get_query_embedding] = lambda: FakeEmbeddings(vector)
    monkeypatch.setattr(app.state.settings, "embedding_query_enabled", True)
    async with app.state.sessionmaker() as session:
        session.add(
            MovieEmbedding(
                movie_id=movie_id,
                model=app.state.settings.embedding_model,
                model_digest=app.state.settings.embedding_model_digest,
                dimensions=1024,
                source_digest="test",
                embedding=vector,
            )
        )
        await session.commit()

    response = await client.get("/api/movies/search", params={"q": "Dune"})

    assert response.status_code == 200
    async with app.state.sessionmaker() as session:
        event = await session.scalar(select(SearchEvent).order_by(SearchEvent.id.desc()))
    assert event is not None
    assert event.strategy == "hybrid"


async def test_search_records_lexical_when_vector_candidates_are_filtered(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await register_member(client)
    movie_factory(tmdb_id=111, title="Dune", release_date=date(2021, 10, 22))
    adult = movie_factory(tmdb_id=222, title="Dune Adult", adult=True, release_date=date(2021, 10, 22))
    vector = [1.0] + [0.0] * 1023
    app.dependency_overrides[get_query_embedding] = lambda: FakeEmbeddings(vector)
    monkeypatch.setattr(app.state.settings, "embedding_query_enabled", True)
    async with app.state.sessionmaker() as session:
        session.add(
            MovieEmbedding(
                movie_id=adult,
                model=app.state.settings.embedding_model,
                model_digest=app.state.settings.embedding_model_digest,
                dimensions=1024,
                source_digest="test",
                embedding=vector,
            )
        )
        await session.commit()

    response = await client.get("/api/movies/search", params={"q": "Dune"})

    assert response.status_code == 200
    assert [movie["tmdb_id"] for movie in response.json()["movies"]] == [111]
    async with app.state.sessionmaker() as session:
        event = await session.scalar(select(SearchEvent).order_by(SearchEvent.id.desc()))
    assert event is not None
    assert event.strategy == "lexical"


async def test_search_records_no_fallback_when_tmdb_only_duplicates(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_factory(tmdb_id=438631, title="Dune", release_date=date(2021, 10, 22))
    duplicate = [
        MovieSearchResult(
            tmdb_id=438631,
            title="Dune",
            year="2021",
            poster_url=None,
            media_type="movie",
        )
    ]
    app.dependency_overrides[get_tmdb_client] = lambda: FakeTMDB(duplicate)

    response = await client.get("/api/movies/search", params={"q": "Dune"})

    assert response.status_code == 200
    assert [movie["tmdb_id"] for movie in response.json()["movies"]] == [438631]
    async with app.state.sessionmaker() as session:
        event = await session.scalar(select(SearchEvent).order_by(SearchEvent.id.desc()))
    assert event is not None
    assert event.used_tmdb_fallback is False


async def test_search_fallback_filters_media_type_and_year(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_factory(tmdb_id=900, title="Dune", media_type="movie", release_date=date(2021, 10, 22))
    fallback = [
        MovieSearchResult(
            tmdb_id=777,
            title="Dune Movie",
            year="2021",
            poster_url=None,
            media_type="movie",
        ),
        MovieSearchResult(
            tmdb_id=777,
            title="Dune Series",
            year="2021",
            poster_url=None,
            media_type="series",
        ),
        MovieSearchResult(
            tmdb_id=888,
            title="Dune Old",
            year="1999",
            poster_url=None,
            media_type="series",
        ),
    ]
    app.dependency_overrides[get_tmdb_client] = lambda: FakeTMDB(fallback)

    filtered = await client.get(
        "/api/movies/search",
        params={"q": "Dune", "media_type": "series", "year": 2021},
    )
    unfiltered = await client.get("/api/movies/search", params={"q": "Dune"})

    assert [movie["tmdb_id"] for movie in filtered.json()["movies"]] == [777]
    assert filtered.json()["movies"][0]["media_type"] == "series"
    assert [movie["tmdb_id"] for movie in unfiltered.json()["movies"]] == [900, 777, 777, 888]


async def test_search_filters_media_type_and_year(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_factory(tmdb_id=111, title="Dune", release_date=date(2021, 10, 22))
    movie_factory(tmdb_id=222, title="Dune Series", media_type="series", release_date=date(2024, 1, 1))
    movie_factory(tmdb_id=444, title="Dune Returns", release_date=date(2024, 6, 1))

    series = await client.get(
        "/api/movies/search",
        params={"q": "Dune", "media_type": "series", "year": 2024},
    )
    async with app.state.sessionmaker() as session:
        event = await session.scalar(select(SearchEvent).order_by(SearchEvent.id.desc()))
    assert event is not None
    assert event.media_type == "series"
    assert event.year == 2024
    series_only = await client.get(
        "/api/movies/search",
        params={"q": "Dune", "media_type": "series"},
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
    assert [item["tmdb_id"] for item in series_only.json()["movies"]] == [222]
    assert [item["tmdb_id"] for item in movie.json()["movies"]] == [111]
    assert missing.json()["movies"] == []


async def test_search_paginates_local_results(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    ids = [
        movie_factory(
            tmdb_id=100 + index,
            title=f"Dune {index}",
            release_date=date(2021, 1, 1),
            vote_count=100 - index,
        )
        for index in range(3)
    ]

    first = await client.get("/api/movies/search", params={"q": "Dune", "limit": 2})
    second = await client.get("/api/movies/search", params={"q": "Dune", "limit": 2, "offset": 2})

    assert [movie["movie_id"] for movie in first.json()["movies"]] == ids[:2]
    assert [movie["movie_id"] for movie in second.json()["movies"]] == ids[2:]


async def test_search_paginates_past_the_candidate_cap(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    ids = [
        movie_factory(
            tmdb_id=1000 + index,
            title=f"Dune {index:03d}",
            release_date=date(2021, 1, 1),
            vote_count=1000 - index,
        )
        for index in range(110)
    ]

    response = await client.get("/api/movies/search", params={"q": "Dune", "offset": 100, "limit": 20})

    assert [movie["movie_id"] for movie in response.json()["movies"]] == ids[100:]


async def test_search_records_an_event(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    viewer = await register_member(client)
    movie_id = movie_factory(tmdb_id=438631, title="Dune", release_date=date(2021, 10, 22))

    await client.get("/api/movies/search", params={"q": "Dune"})

    async with app.state.sessionmaker() as session:
        event = await session.scalar(select(SearchEvent).order_by(SearchEvent.id.desc()))
    assert event is not None
    assert event.event_type == "search"
    assert event.viewer_key == f"member:{viewer['id']}"
    assert event.query == "Dune"
    assert event.media_type == "all"
    assert event.year is None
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
    viewer = await register_member(client)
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
    assert all(event.viewer_key == f"member:{viewer['id']}" for event in events)
    assert all(event.movie_id == movie_id for event in events)
    assert all(event.tmdb_id == 111 for event in events)
    assert all(event.media_type == "movie" for event in events)
    assert all(event.position == 0 for event in events)
    assert all(event.query == "Dune" for event in events)


async def test_search_returns_local_page_when_tmdb_fails(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_id = movie_factory(tmdb_id=111, title="Dune", release_date=date(2021, 10, 22))
    app.dependency_overrides[get_tmdb_client] = lambda: FakeTMDB(None)

    response = await client.get("/api/movies/search", params={"q": "Dune"})

    assert response.status_code == 200
    movies = response.json()["movies"]
    assert [movie["tmdb_id"] for movie in movies] == [111]
    assert movies[0]["movie_id"] == movie_id


async def test_search_returns_empty_when_tmdb_fails_with_no_local_hits(client: AsyncClient, app: FastAPI) -> None:
    await register_member(client)
    app.dependency_overrides[get_tmdb_client] = lambda: FakeTMDB(None)

    response = await client.get("/api/movies/search", params={"q": "Dune"})

    assert response.status_code == 200
    assert response.json()["movies"] == []


async def test_search_rejects_a_whitespace_query(client: AsyncClient) -> None:
    await register_member(client)

    response = await client.get("/api/movies/search", params={"q": "   "})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


async def test_search_event_requires_authentication(client: AsyncClient) -> None:
    token = await csrf_token(client)

    response = await client.post(
        "/api/movies/search/events",
        json={"event_type": "click"},
        headers=csrf_headers(token),
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


async def test_search_falls_back_to_lexical_when_embeddings_are_missing(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await register_member(client)
    movie_factory(tmdb_id=111, title="Dune", release_date=date(2021, 10, 22))
    fake = FakeEmbeddings([1.0] + [0.0] * 1023)
    app.dependency_overrides[get_query_embedding] = lambda: fake
    monkeypatch.setattr(app.state.settings, "embedding_query_enabled", True)

    response = await client.get("/api/movies/search", params={"q": "Dune"})

    assert response.status_code == 200
    assert [movie["tmdb_id"] for movie in response.json()["movies"]] == [111]
    assert fake.calls == ["Dune"]
    async with app.state.sessionmaker() as session:
        event = await session.scalar(select(SearchEvent).order_by(SearchEvent.id.desc()))
    assert event is not None
    assert event.strategy == "lexical"


async def test_search_skips_query_embeddings_by_default(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_factory(tmdb_id=111, title="Dune", release_date=date(2021, 10, 22))
    fake = FakeEmbeddings([1.0] + [0.0] * 1023)
    app.dependency_overrides[get_query_embedding] = lambda: fake

    response = await client.get("/api/movies/search", params={"q": "Dune"})

    assert response.status_code == 200
    assert fake.calls == []


async def test_search_validates_the_query(client: AsyncClient) -> None:
    await register_member(client)

    response = await client.get("/api/movies/search", params={"q": ""})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


@pytest.mark.parametrize(
    "params",
    [
        {"q": "Dune", "limit": 0},
        {"q": "Dune", "limit": 51},
        {"q": "Dune", "offset": 101},
        {"q": "Dune", "year": 1800},
        {"q": "Dune", "year": 2101},
        {"q": "Dune", "media_type": "book"},
    ],
)
async def test_search_rejects_invalid_parameters(client: AsyncClient, params: dict[str, object]) -> None:
    await register_member(client)

    response = await client.get("/api/movies/search", params=params)

    assert response.status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"event_type": "search"},
        {"event_type": "click", "position": -1},
    ],
)
async def test_search_event_rejects_invalid_payloads(client: AsyncClient, body: dict[str, object]) -> None:
    await register_member(client)
    headers = csrf_headers(current_csrf(client))

    response = await client.post("/api/movies/search/events", json=body, headers=headers)

    assert response.status_code == 422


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


async def test_movie_detail_backfills_missing_credits(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_id = movie_factory(tmdb_id=438631, title="Dune")
    fake = FakeTMDB([], details_payload=CREDITS_PAYLOAD)
    app.dependency_overrides[get_tmdb_client] = lambda: fake

    response = await client.get(f"/api/movies/{movie_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["director"] == "Denis Villeneuve"
    assert body["writers"] == "Jon Spaihts, Eric Roth"
    assert body["actors"] == "Timothée Chalamet, Rebecca Ferguson, Oscar Isaac"
    assert fake.detail_calls == 1
    async with app.state.sessionmaker() as session:
        movie = await session.get(Movie, movie_id)
    assert movie is not None
    assert movie.director == "Denis Villeneuve"
    assert movie.actors == "Timothée Chalamet, Rebecca Ferguson, Oscar Isaac"

    await client.get(f"/api/movies/{movie_id}")

    assert fake.detail_calls == 1


async def test_movie_detail_fills_partial_credits(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_id = movie_factory(tmdb_id=438631, title="Dune", director="Existing Director")
    fake = FakeTMDB([], details_payload=CREDITS_PAYLOAD)
    app.dependency_overrides[get_tmdb_client] = lambda: fake

    response = await client.get(f"/api/movies/{movie_id}")

    assert response.status_code == 200
    body = response.json()
    assert body["director"] == "Existing Director"
    assert body["writers"] == "Jon Spaihts, Eric Roth"
    assert body["actors"] == "Timothée Chalamet, Rebecca Ferguson, Oscar Isaac"
    assert fake.detail_calls == 1


async def test_movie_detail_retries_credits_when_tmdb_has_none(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_id = movie_factory(tmdb_id=438631, title="Dune")
    fake = FakeTMDB([], details_payload={"id": 438631, "credits": {}})
    app.dependency_overrides[get_tmdb_client] = lambda: fake

    await client.get(f"/api/movies/{movie_id}")
    await client.get(f"/api/movies/{movie_id}")

    assert fake.detail_calls == 2


async def test_movie_detail_keeps_existing_credits(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    movie_id = movie_factory(
        tmdb_id=438631,
        title="Dune",
        director="Denis Villeneuve",
        writers="Jon Spaihts",
        actors="Timothée Chalamet",
    )
    fake = FakeTMDB([], details_payload=CREDITS_PAYLOAD)
    app.dependency_overrides[get_tmdb_client] = lambda: fake

    response = await client.get(f"/api/movies/{movie_id}")

    assert response.status_code == 200
    assert response.json()["actors"] == "Timothée Chalamet"
    assert fake.detail_calls == 0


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
