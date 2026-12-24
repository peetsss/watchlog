from collections.abc import Callable
from typing import Any

import psycopg
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.core.config import Settings
from app.models.embedding import MovieEmbedding
from app.realtime.events import LobbyChanged
from app.services.embeddings import EMBED_DIMENSIONS
from tests.api.helpers import (
    create_group,
    create_group_lobby,
    create_guest,
    create_lobby,
    csrf_headers,
    current_csrf,
    join_group,
    join_open_lobby,
    lobby_action,
    lobby_state,
    new_client,
    register_member,
)
from tests.conftest import _database_url


def _vector(*values: float) -> list[float]:
    vector = [0.0] * EMBED_DIMENSIONS
    for index, value in enumerate(values):
        vector[index] = value
    return vector


async def put_ideas(
    client: AsyncClient,
    lobby_id: str,
    ideas: list[dict[str, str]],
) -> Any:
    return await client.put(
        f"/api/lobby/{lobby_id}/ideas/",
        json={"ideas": ideas},
        headers=csrf_headers(current_csrf(client)),
    )


def lobby_pool(test_database: Settings, lobby_id: str) -> list[int]:
    with psycopg.connect(_database_url(test_database)) as connection:
        row = connection.execute("SELECT pool FROM lobbies WHERE id = %s", (lobby_id,)).fetchone()
    assert row is not None
    return [int(movie_id) for movie_id in row[0]]


def seed_movie(
    movie_factory: Callable[..., int],
    *,
    tmdb_id: int,
    title: str,
    year: int,
    genres: list[str],
    popularity: float = 1.0,
    adult: bool = False,
    media_type: str = "movie",
    vote_count: int = 100,
    tmdb_score: float | None = None,
    status: str | None = None,
    poster_path: str | None = None,
) -> int:
    return movie_factory(
        tmdb_id=tmdb_id,
        title=title,
        media_type=media_type,
        adult=adult,
        release_date=f"{year}-01-01",
        genres=", ".join(genres),
        genres_arr=genres,
        popularity=popularity,
        vote_count=vote_count,
        tmdb_score=tmdb_score,
        status=status,
        poster_path=poster_path,
    )


async def seed_taste_group(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
    *,
    group_name: str = "Friday Film Club",
) -> tuple[dict, int, list[int]]:
    liked = seed_movie(
        movie_factory,
        tmdb_id=9000,
        title="Liked",
        year=2000,
        genres=["Drama"],
        popularity=50,
    )
    taste = [
        seed_movie(
            movie_factory,
            tmdb_id=9001 + index,
            title=f"Taste {index}",
            year=2000 + index,
            genres=["Drama"],
            popularity=1,
        )
        for index in range(3)
    ]
    diverse = [
        seed_movie(
            movie_factory,
            tmdb_id=9010 + index,
            title=f"Diverse {index}",
            year=2000 + index,
            genres=[genre],
            popularity=100 - index * 10,
        )
        for index, genre in enumerate(["Comedy", "Horror", "Action"])
    ]
    await register_member(client)
    group = await create_group(client, group_name)
    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        connection.execute(
            "INSERT INTO group_movies (group_id, movie_id, status) VALUES (%s, %s, 'watched')",
            (group["id"], liked),
        )
        user_id = connection.execute("SELECT id FROM users WHERE username = 'alice'").fetchone()[0]
        connection.execute(
            "INSERT INTO personal_entries (user_id, movie_id, status, score) VALUES (%s, %s, 'watched', 9)",
            (user_id, liked),
        )
    async with app.state.sessionmaker() as session:
        session.add(
            MovieEmbedding(
                movie_id=liked,
                model=app.state.settings.embedding_model,
                model_digest=app.state.settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(1.0, 0.0),
            )
        )
        for index, movie_id in enumerate(taste):
            session.add(
                MovieEmbedding(
                    movie_id=movie_id,
                    model=app.state.settings.embedding_model,
                    model_digest=app.state.settings.embedding_model_digest,
                    dimensions=EMBED_DIMENSIONS,
                    source_digest="test",
                    embedding=_vector(1.0 - index * 0.01, index * 0.01),
                )
            )
        await session.commit()
    return group, liked, taste + diverse


async def test_idea_cap_and_dedupe(client: AsyncClient, movie_factory: Callable[..., int]) -> None:
    seed_movie(movie_factory, tmdb_id=1, title="Heat", year=1995, genres=["Action"])
    await register_member(client)
    lobby = await create_lobby(client)

    too_many = await put_ideas(
        client,
        lobby["uuid"],
        [
            {"kind": "genre", "value": "Comedy"},
            {"kind": "genre", "value": "Horror"},
            {"kind": "genre", "value": "Drama"},
            {"kind": "decade", "value": "1990s"},
        ],
    )
    assert too_many.status_code == 400
    assert too_many.json()["error"] == {
        "code": "invalid_choice",
        "message": "Pick at most 3 ideas.",
    }

    too_many_duplicates = await put_ideas(
        client,
        lobby["uuid"],
        [{"kind": "genre", "value": "Comedy"}] * 4,
    )
    assert too_many_duplicates.status_code == 400
    assert too_many_duplicates.json()["error"]["message"] == "Pick at most 3 ideas."

    deduped = await put_ideas(
        client,
        lobby["uuid"],
        [
            {"kind": "genre", "value": "Comedy"},
            {"kind": "genre", "value": "comedy"},
            {"kind": "title", "value": "Heat"},
        ],
    )
    assert deduped.status_code == 200
    state = deduped.json()["lobby"]
    assert [idea["value"] for idea in state["viewer_ideas"]] == ["Comedy", "Heat"]
    assert state["word_cloud"] == [
        {"kind": "genre", "label": "Comedy", "normalized": "genre:comedy", "count": 1},
        {"kind": "title", "label": "Heat", "normalized": "title:heat", "count": 1},
    ]
    assert state["idea_count"] == 2


async def test_idea_validation(client: AsyncClient, movie_factory: Callable[..., int]) -> None:
    seed_movie(movie_factory, tmdb_id=1, title="Heat", year=1995, genres=["Action"])
    await register_member(client)
    lobby = await create_lobby(client)

    cases = [
        ([{"kind": "genre", "value": "Nope"}], "That genre is not in the list."),
        ([{"kind": "decade", "value": "sometime"}], "Use a decade like 1990s or an exact year like 1999."),
        ([{"kind": "decade", "value": "1999s"}], "Use a decade like 1990s or an exact year like 1999."),
        ([{"kind": "decade", "value": "15s"}], "Use a decade like 1990s or an exact year like 1999."),
        ([{"kind": "title", "value": "shit"}], "That idea cannot be used."),
        ([{"kind": "title", "value": "x" * 81}], "An idea can be at most 80 characters."),
        ([{"kind": "title", "value": "  "}], "An idea cannot be empty."),
        ([{"kind": "garbage", "value": "Heat"}], "That idea type is not supported."),
    ]
    for payload, message in cases:
        response = await put_ideas(client, lobby["uuid"], payload)
        assert response.status_code == 400, payload
        assert response.json()["error"] == {
            "code": "invalid_choice",
            "message": f"Idea 1: {message}",
        }, payload

    accepted = await put_ideas(
        client,
        lobby["uuid"],
        [
            {"kind": "decade", "value": "90s"},
            {"kind": "decade", "value": "1999"},
        ],
    )
    assert accepted.status_code == 200
    assert [idea["value"] for idea in accepted.json()["lobby"]["viewer_ideas"]] == ["1990s", "1999"]


async def test_idea_boundaries(client: AsyncClient, movie_factory: Callable[..., int]) -> None:
    seed_movie(movie_factory, tmdb_id=1, title="Heat", year=1995, genres=["Action"])
    await register_member(client)
    lobby = await create_lobby(client)

    accepted = await put_ideas(
        client,
        lobby["uuid"],
        [
            {"kind": "decade", "value": "1880s"},
            {"kind": "decade", "value": "2090s"},
            {"kind": "decade", "value": "1888"},
        ],
    )
    assert accepted.status_code == 200
    assert [idea["value"] for idea in accepted.json()["lobby"]["viewer_ideas"]] == [
        "1880s",
        "2090s",
        "1888",
    ]

    latest = await put_ideas(
        client,
        lobby["uuid"],
        [
            {"kind": "decade", "value": "2100"},
            {"kind": "title", "value": "x" * 80},
        ],
    )
    assert latest.status_code == 200
    assert [idea["value"] for idea in latest.json()["lobby"]["viewer_ideas"]] == [
        "2100",
        "x" * 80,
    ]

    whitespace = await put_ideas(
        client,
        lobby["uuid"],
        [
            {"kind": "genre", "value": "Comedy"},
            {"kind": "genre", "value": "  comedy  "},
        ],
    )
    assert whitespace.status_code == 200
    assert [idea["value"] for idea in whitespace.json()["lobby"]["viewer_ideas"]] == ["Comedy"]

    for payload in [
        [{"kind": "decade", "value": "1870s"}],
        [{"kind": "decade", "value": "2100s"}],
        [{"kind": "decade", "value": "1887"}],
        [{"kind": "decade", "value": "2101"}],
    ]:
        response = await put_ideas(client, lobby["uuid"], payload)
        assert response.status_code == 400, payload
        assert response.json()["error"]["code"] == "invalid_choice", payload


async def test_valid_film_titles_pass_moderation(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    seed_movie(movie_factory, tmdb_id=1, title="Heat", year=1995, genres=["Action"])
    await register_member(client)
    lobby = await create_lobby(client)

    for title in ["The Help", "Dick Tracy", "Иди и смотри"]:
        response = await put_ideas(client, lobby["uuid"], [{"kind": "title", "value": title}])
        assert response.status_code == 200, title
        assert response.json()["lobby"]["viewer_ideas"][0]["value"] == title


async def test_ideas_replace_remove_and_are_idempotent(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    seed_movie(movie_factory, tmdb_id=1, title="Heat", year=1995, genres=["Action"])
    await register_member(client)
    lobby = await create_lobby(client)

    first = await put_ideas(client, lobby["uuid"], [{"kind": "title", "value": "Heat"}])
    assert first.status_code == 200
    version = first.json()["lobby"]["version"]

    again = await put_ideas(client, lobby["uuid"], [{"kind": "title", "value": "heat"}])
    assert again.status_code == 200
    assert again.json()["lobby"]["version"] == version

    replaced = await put_ideas(client, lobby["uuid"], [{"kind": "decade", "value": "1995"}])
    assert replaced.status_code == 200
    state = replaced.json()["lobby"]
    assert state["viewer_ideas"] == [{"kind": "decade", "value": "1995", "normalized": "year:1995"}]
    assert state["word_cloud"][0]["label"] == "1995"
    assert state["version"] > version

    removed = await put_ideas(client, lobby["uuid"], [])
    assert removed.status_code == 200
    assert removed.json()["lobby"]["viewer_ideas"] == []
    assert removed.json()["lobby"]["word_cloud"] == []
    assert removed.json()["lobby"]["idea_count"] == 0


async def test_ideas_are_anonymous_and_count_distinct_people(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    seed_movie(movie_factory, tmdb_id=1, title="Heat", year=1995, genres=["Action"])
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(client, lobby["uuid"], [{"kind": "genre", "value": "Comedy"}])

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_open_lobby(bob_client, lobby["uuid"])
        await put_ideas(bob_client, lobby["uuid"], [{"kind": "genre", "value": "Comedy"}])
        bob_state = await lobby_state(bob_client, lobby["uuid"])
        assert [idea["value"] for idea in bob_state["viewer_ideas"]] == ["Comedy"]

        host_state = await lobby_state(client, lobby["uuid"])
        assert host_state["viewer_ideas"] == [{"kind": "genre", "value": "Comedy", "normalized": "genre:comedy"}]
        assert host_state["word_cloud"] == [
            {"kind": "genre", "label": "Comedy", "normalized": "genre:comedy", "count": 2}
        ]
        assert host_state["idea_count"] == 1
        assert set(host_state["word_cloud"][0]) == {"kind", "label", "normalized", "count"}

        left = await bob_client.post(
            f"/api/lobby/{lobby['uuid']}/leave/",
            json={},
            headers=csrf_headers(current_csrf(bob_client)),
        )
        assert left.status_code == 204
        after_leave = await lobby_state(client, lobby["uuid"])
        assert after_leave["word_cloud"][0]["count"] == 1


async def test_ideas_require_a_ready_participant_and_csrf(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    seed_movie(movie_factory, tmdb_id=1, title="Heat", year=1995, genres=["Action"])
    await register_member(client)
    lobby = await create_lobby(client)

    missing_csrf = await client.put(
        f"/api/lobby/{lobby['uuid']}/ideas/",
        json={"ideas": [{"kind": "genre", "value": "Comedy"}]},
    )
    assert missing_csrf.status_code == 403
    assert missing_csrf.json()["error"]["code"] == "csrf_failed"

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        denied = await put_ideas(bob_client, lobby["uuid"], [{"kind": "genre", "value": "Comedy"}])
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "not_a_member"

    await put_ideas(client, lobby["uuid"], [{"kind": "genre", "value": "Comedy"}])
    await lobby_action(client, lobby["uuid"], "ready")
    await lobby_action(client, lobby["uuid"], "start")
    closed = await put_ideas(client, lobby["uuid"], [{"kind": "genre", "value": "Comedy"}])
    assert closed.status_code == 409
    assert closed.json()["error"]["code"] == "invalid_state"


async def test_idea_submission_is_rate_limited(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    seed_movie(movie_factory, tmdb_id=1, title="Heat", year=1995, genres=["Action"])
    await register_member(client)
    lobby = await create_lobby(client)

    for _ in range(30):
        response = await put_ideas(client, lobby["uuid"], [{"kind": "genre", "value": "Comedy"}])
        assert response.status_code == 200

    limited = await put_ideas(client, lobby["uuid"], [{"kind": "genre", "value": "Comedy"}])

    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "rate_limited"


async def test_ideas_broadcast_the_new_version(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_movie(movie_factory, tmdb_id=1, title="Heat", year=1995, genres=["Action"])
    await register_member(client)
    lobby = await create_lobby(client)
    published: list[object] = []

    async def fake_publish(event: object) -> None:
        published.append(event)

    monkeypatch.setattr(app.state.hub, "publish", fake_publish)
    response = await put_ideas(client, lobby["uuid"], [{"kind": "genre", "value": "Comedy"}])

    assert response.status_code == 200
    events = [event for event in published if isinstance(event, LobbyChanged)]
    assert events[-1].reason == "ideas"
    assert events[-1].version == response.json()["lobby"]["version"]


async def test_noop_ideas_put_does_not_publish(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_movie(movie_factory, tmdb_id=1, title="Heat", year=1995, genres=["Action"])
    await register_member(client)
    lobby = await create_lobby(client)
    first = await put_ideas(client, lobby["uuid"], [{"kind": "genre", "value": "Comedy"}])
    published: list[object] = []

    async def fake_publish(event: object) -> None:
        published.append(event)

    monkeypatch.setattr(app.state.hub, "publish", fake_publish)
    again = await put_ideas(client, lobby["uuid"], [{"kind": "genre", "value": "comedy"}])

    assert again.status_code == 200
    assert again.json()["lobby"]["version"] == first.json()["lobby"]["version"]
    assert [event for event in published if isinstance(event, LobbyChanged)] == []


async def test_idea_vocabulary_comes_from_genres_and_the_catalogue(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    seed_movie(movie_factory, tmdb_id=1, title="Nineties", year=1994, genres=["Drama"])
    seed_movie(movie_factory, tmdb_id=2, title="Thousands", year=2001, genres=["Comedy"])
    seed_movie(movie_factory, tmdb_id=3, title="Too far", year=2100, genres=["Drama"])
    await register_member(client)

    response = await client.get("/api/lobby/ideas/vocabulary/")

    assert response.status_code == 200
    body = response.json()
    assert "Comedy" in body["genres"]
    assert "Science Fiction" in body["genres"]
    assert body["decades"] == ["1990s", "2000s"]
    assert "2100s" not in body["decades"]


async def test_open_lobby_start_puts_ideas_first_and_tops_up(
    client: AsyncClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    comedy = seed_movie(
        movie_factory,
        tmdb_id=1,
        title="Comedy One",
        year=2001,
        genres=["Comedy"],
        popularity=10,
    )
    comedy_two = seed_movie(
        movie_factory,
        tmdb_id=2,
        title="Comedy Two",
        year=2002,
        genres=["Comedy"],
        popularity=9,
    )
    nineties = seed_movie(
        movie_factory,
        tmdb_id=3,
        title="Nineties One",
        year=1995,
        genres=["Drama"],
        popularity=8,
    )
    nineties_two = seed_movie(
        movie_factory,
        tmdb_id=4,
        title="Nineties Two",
        year=1996,
        genres=["Drama"],
        popularity=7,
    )
    heat = seed_movie(
        movie_factory,
        tmdb_id=5,
        title="Heat",
        year=1995,
        genres=["Action"],
        popularity=6,
    )
    adult = seed_movie(
        movie_factory,
        tmdb_id=6,
        title="Adult Comedy",
        year=1995,
        genres=["Comedy"],
        popularity=99,
        adult=True,
    )
    filler = seed_movie(
        movie_factory,
        tmdb_id=7,
        title="Filler",
        year=2010,
        genres=["Western"],
        popularity=1,
    )
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(
        client,
        lobby["uuid"],
        [
            {"kind": "genre", "value": "Comedy"},
            {"kind": "decade", "value": "1990s"},
            {"kind": "title", "value": "Heat"},
        ],
    )

    started = await lobby_action(client, lobby["uuid"], "start")
    pool = lobby_pool(test_database, lobby["uuid"])

    assert started["pool_strategy"] == "popular"
    assert started["pool_size"] == 6
    assert pool in (
        [heat, comedy, nineties, comedy_two, nineties_two, filler],
        [heat, nineties, comedy, nineties_two, comedy_two, filler],
    )
    assert adult not in pool


async def test_idea_matches_balance_across_equal_weight_genres(
    client: AsyncClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    actions = [
        seed_movie(
            movie_factory,
            tmdb_id=10 + index,
            title=f"Action {index}",
            year=2000 + index,
            genres=["Action"],
            popularity=800 - index * 10,
        )
        for index in range(12)
    ]
    westerns = [
        seed_movie(
            movie_factory,
            tmdb_id=100 + index,
            title=f"Western {index}",
            year=2000 + index,
            genres=["Western"],
            popularity=700 - index * 10,
        )
        for index in range(12)
    ]
    for index in range(5):
        seed_movie(
            movie_factory,
            tmdb_id=200 + index,
            title=f"Filler {index}",
            year=2010,
            genres=["Horror"],
            popularity=1000 - index,
        )
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(
        client,
        lobby["uuid"],
        [
            {"kind": "genre", "value": "Action"},
            {"kind": "genre", "value": "Western"},
        ],
    )

    await lobby_action(client, lobby["uuid"], "start")

    pool = lobby_pool(test_database, lobby["uuid"])
    actions_first = [movie for pair in zip(actions[:10], westerns[:10], strict=True) for movie in pair]
    westerns_first = [movie for pair in zip(westerns[:10], actions[:10], strict=True) for movie in pair]
    assert len(pool) == 25
    assert pool[:20] in (actions_first, westerns_first)


async def test_idea_matches_balance_by_distinct_person_weight(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    actions = [
        seed_movie(
            movie_factory,
            tmdb_id=300 + index,
            title=f"Action {index}",
            year=2000 + index,
            genres=["Action"],
            popularity=500 - index * 10,
        )
        for index in range(15)
    ]
    westerns = [
        seed_movie(
            movie_factory,
            tmdb_id=400 + index,
            title=f"Western {index}",
            year=2000 + index,
            genres=["Western"],
            popularity=600 - index * 10,
        )
        for index in range(15)
    ]
    for index in range(5):
        seed_movie(
            movie_factory,
            tmdb_id=500 + index,
            title=f"Filler {index}",
            year=2010,
            genres=["Horror"],
            popularity=1000 - index,
        )
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(
        client,
        lobby["uuid"],
        [
            {"kind": "genre", "value": "Action"},
            {"kind": "genre", "value": "Western"},
        ],
    )
    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_open_lobby(bob_client, lobby["uuid"])
        await put_ideas(bob_client, lobby["uuid"], [{"kind": "genre", "value": "Action"}])
        await lobby_action(bob_client, lobby["uuid"], "ready")
    async with new_client(app) as cara_client:
        await register_member(cara_client, "cara")
        await join_open_lobby(cara_client, lobby["uuid"])
        await put_ideas(cara_client, lobby["uuid"], [{"kind": "genre", "value": "Action"}])
        await lobby_action(cara_client, lobby["uuid"], "ready")
    await lobby_action(client, lobby["uuid"], "ready")
    await lobby_action(client, lobby["uuid"], "start")

    pool = lobby_pool(test_database, lobby["uuid"])
    expected = [movie for pair in zip(actions[:5], westerns[:5], strict=True) for movie in pair] + actions[5:15]
    assert len(pool) == 25
    assert pool[:20] == expected


async def test_cross_genre_matches_lead_and_count_toward_quotas(
    client: AsyncClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    overlaps = [
        seed_movie(
            movie_factory,
            tmdb_id=800 + index,
            title=f"Overlap {index}",
            year=2000 + index,
            genres=["Action", "Western"],
            popularity=100 - index,
        )
        for index in range(25)
    ]
    comedies = [
        seed_movie(
            movie_factory,
            tmdb_id=830 + index,
            title=f"Comedy {index}",
            year=2000 + index,
            genres=["Comedy"],
            popularity=50 - index,
        )
        for index in range(5)
    ]
    for index in range(5):
        seed_movie(
            movie_factory,
            tmdb_id=840 + index,
            title=f"Filler {index}",
            year=2010,
            genres=["Horror"],
            popularity=1000 - index,
        )
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(
        client,
        lobby["uuid"],
        [
            {"kind": "genre", "value": "Action"},
            {"kind": "genre", "value": "Western"},
            {"kind": "genre", "value": "Comedy"},
        ],
    )

    await lobby_action(client, lobby["uuid"], "start")

    pool = lobby_pool(test_database, lobby["uuid"])
    assert len(pool) == 25
    assert pool[:20] == [*overlaps[:15], *comedies]


async def test_cross_genre_matches_order_by_matched_weight_then_rank(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    low_triple = seed_movie(
        movie_factory,
        tmdb_id=900,
        title="Low Triple",
        year=2000,
        genres=["Comedy", "Western", "Horror"],
        popularity=1,
    )
    high_double_action_comedy = seed_movie(
        movie_factory,
        tmdb_id=901,
        title="Action Comedy",
        year=2000,
        genres=["Action", "Comedy"],
        popularity=20,
    )
    high_double_action_western = seed_movie(
        movie_factory,
        tmdb_id=902,
        title="Action Western",
        year=2000,
        genres=["Action", "Western"],
        popularity=10,
    )
    low_double = seed_movie(
        movie_factory,
        tmdb_id=903,
        title="Low Double",
        year=2000,
        genres=["Comedy", "Western"],
        popularity=100,
    )
    for index in range(25):
        seed_movie(
            movie_factory,
            tmdb_id=910 + index,
            title=f"Filler {index}",
            year=2010,
            genres=["Family"],
            popularity=1000 - index,
        )
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(
        client,
        lobby["uuid"],
        [
            {"kind": "genre", "value": "Action"},
            {"kind": "genre", "value": "Comedy"},
            {"kind": "genre", "value": "Western"},
        ],
    )
    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_open_lobby(bob_client, lobby["uuid"])
        await put_ideas(
            bob_client,
            lobby["uuid"],
            [
                {"kind": "genre", "value": "Action"},
                {"kind": "genre", "value": "Horror"},
            ],
        )
        await lobby_action(bob_client, lobby["uuid"], "ready")
    async with new_client(app) as cara_client:
        await register_member(cara_client, "cara")
        await join_open_lobby(cara_client, lobby["uuid"])
        await put_ideas(cara_client, lobby["uuid"], [{"kind": "genre", "value": "Action"}])
        await lobby_action(cara_client, lobby["uuid"], "ready")
    await lobby_action(client, lobby["uuid"], "ready")
    await lobby_action(client, lobby["uuid"], "start")

    pool = lobby_pool(test_database, lobby["uuid"])
    assert len(pool) == 25
    assert pool[:4] == [
        low_triple,
        high_double_action_comedy,
        high_double_action_western,
        low_double,
    ]


async def test_idea_without_matches_returns_slots_to_other_ideas(
    client: AsyncClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    comedies = [
        seed_movie(
            movie_factory,
            tmdb_id=600 + index,
            title=f"Comedy {index}",
            year=2000 + index,
            genres=["Comedy"],
            popularity=500 - index * 10,
        )
        for index in range(25)
    ]
    for index in range(5):
        seed_movie(
            movie_factory,
            tmdb_id=650 + index,
            title=f"Filler {index}",
            year=2010,
            genres=["Horror"],
            popularity=1000 - index,
        )
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(
        client,
        lobby["uuid"],
        [
            {"kind": "genre", "value": "Comedy"},
            {"kind": "genre", "value": "Western"},
        ],
    )

    await lobby_action(client, lobby["uuid"], "start")

    pool = lobby_pool(test_database, lobby["uuid"])
    assert len(pool) == 25
    assert pool[:20] == comedies[:20]


async def test_more_than_five_titles_are_all_included(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    titles = [
        seed_movie(
            movie_factory,
            tmdb_id=100 + index,
            title=f"Title {index}",
            year=2000 + index,
            genres=["Drama"],
            popularity=10 - index,
        )
        for index in range(6)
    ]
    filler = seed_movie(movie_factory, tmdb_id=200, title="Filler", year=2010, genres=["Western"])
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(client, lobby["uuid"], [{"kind": "title", "value": f"Title {i}"} for i in range(3)])

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_open_lobby(bob_client, lobby["uuid"])
        await put_ideas(
            bob_client,
            lobby["uuid"],
            [{"kind": "title", "value": f"Title {i}"} for i in range(3, 6)],
        )
        await lobby_action(bob_client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "start")

    pool = lobby_pool(test_database, lobby["uuid"])
    assert set(pool[:6]) == set(titles)
    assert filler in pool


async def test_watched_exact_title_is_skipped(
    client: AsyncClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    watched = seed_movie(
        movie_factory,
        tmdb_id=1,
        title="The Matrix",
        year=1999,
        genres=["Science Fiction"],
        popularity=1,
    )
    sequel = seed_movie(
        movie_factory,
        tmdb_id=2,
        title="The Matrix Reloaded",
        year=2003,
        genres=["Science Fiction"],
        popularity=2,
    )
    filler = seed_movie(
        movie_factory,
        tmdb_id=3,
        title="Filler",
        year=2010,
        genres=["Comedy"],
        popularity=100,
    )
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        connection.execute(
            "INSERT INTO group_movies (group_id, movie_id, status) VALUES (%s, %s, 'watched')",
            (group["id"], watched),
        )
    lobby = await create_group_lobby(client, group["id"])
    await put_ideas(client, lobby["uuid"], [{"kind": "title", "value": "The Matrix"}])
    await lobby_action(client, lobby["uuid"], "ready")

    await lobby_action(client, lobby["uuid"], "start")

    pool = lobby_pool(test_database, lobby["uuid"])
    assert watched not in pool
    assert pool[0] == filler
    assert sequel in pool


async def test_adult_exact_title_is_skipped(
    client: AsyncClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    adult = seed_movie(
        movie_factory,
        tmdb_id=1,
        title="The Matrix",
        year=1999,
        genres=["Science Fiction"],
        popularity=100,
        adult=True,
    )
    sequel = seed_movie(
        movie_factory,
        tmdb_id=2,
        title="The Matrix Reloaded",
        year=2003,
        genres=["Science Fiction"],
        popularity=2,
    )
    filler = seed_movie(
        movie_factory,
        tmdb_id=3,
        title="Filler",
        year=2010,
        genres=["Comedy"],
        popularity=50,
    )
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(client, lobby["uuid"], [{"kind": "title", "value": "The Matrix"}])

    await lobby_action(client, lobby["uuid"], "start")

    pool = lobby_pool(test_database, lobby["uuid"])
    assert adult not in pool
    assert pool[0] == filler
    assert sequel in pool


async def test_removed_player_ideas_do_not_shape_the_deck(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    heat = seed_movie(
        movie_factory,
        tmdb_id=1,
        title="Heat",
        year=1995,
        genres=["Action"],
        popularity=1,
    )
    filler = seed_movie(
        movie_factory,
        tmdb_id=2,
        title="Filler",
        year=2010,
        genres=["Comedy"],
        popularity=100,
    )
    await register_member(client)
    lobby = await create_lobby(client)

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_open_lobby(bob_client, lobby["uuid"])
        await put_ideas(bob_client, lobby["uuid"], [{"kind": "title", "value": "Heat"}])
        await lobby_action(client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "start")

    pool = lobby_pool(test_database, lobby["uuid"])
    assert pool[0] == filler
    assert heat in pool


async def test_title_matches_order_by_distinct_person_weight(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    zulu = seed_movie(movie_factory, tmdb_id=950, title="Zulu", year=2000, genres=["Drama"], popularity=1)
    alpha = seed_movie(movie_factory, tmdb_id=951, title="Alpha", year=2001, genres=["Drama"], popularity=100)
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(
        client,
        lobby["uuid"],
        [
            {"kind": "title", "value": "Alpha"},
            {"kind": "title", "value": "Zulu"},
        ],
    )
    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_open_lobby(bob_client, lobby["uuid"])
        await put_ideas(bob_client, lobby["uuid"], [{"kind": "title", "value": "Zulu"}])
        await lobby_action(bob_client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "start")

    assert lobby_pool(test_database, lobby["uuid"]) == [zulu, alpha]


async def test_title_matches_share_the_twenty_film_idea_block(
    client: AsyncClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    title = seed_movie(movie_factory, tmdb_id=1, title="Heat", year=1995, genres=["Action"])
    matches = [
        seed_movie(
            movie_factory,
            tmdb_id=700 + index,
            title=f"Nineties {index}",
            year=1995,
            genres=["Horror"],
            popularity=100 - index,
        )
        for index in range(20)
    ]
    fillers = [
        seed_movie(
            movie_factory,
            tmdb_id=750 + index,
            title=f"Filler {index}",
            year=2010,
            genres=["Horror"],
            popularity=1000 - index,
        )
        for index in range(25)
    ]
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(
        client,
        lobby["uuid"],
        [
            {"kind": "title", "value": "Heat"},
            {"kind": "decade", "value": "1990s"},
        ],
    )

    await lobby_action(client, lobby["uuid"], "start")

    pool = lobby_pool(test_database, lobby["uuid"])
    assert len(pool) == 25
    assert pool[:20] == [title, *matches[:19]]
    assert pool[20:] == fillers[:5]


async def test_filter_match_cap_is_twenty(
    client: AsyncClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    matches = [
        seed_movie(
            movie_factory,
            tmdb_id=100 + index,
            title=f"Nineties {index}",
            year=1995,
            genres=["Horror"],
            popularity=300 - index * 10,
        )
        for index in range(21)
    ]
    fillers = [
        seed_movie(
            movie_factory,
            tmdb_id=200 + index,
            title=f"Filler {index}",
            year=2010,
            genres=["Horror"],
            popularity=1000 - index,
        )
        for index in range(25)
    ]
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(client, lobby["uuid"], [{"kind": "decade", "value": "1990s"}])

    await lobby_action(client, lobby["uuid"], "start")

    pool = lobby_pool(test_database, lobby["uuid"])
    assert len(pool) == 25
    assert pool[:20] == matches[:20]
    assert pool[20:] == fillers[:5]


async def test_exact_year_filter_leads_the_deck(
    client: AsyncClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    movie = seed_movie(
        movie_factory,
        tmdb_id=1,
        title="Nineteen ninety nine",
        year=1999,
        genres=["Drama"],
        popularity=1,
    )
    popular = seed_movie(
        movie_factory,
        tmdb_id=2,
        title="Popular",
        year=2001,
        genres=["Comedy"],
        popularity=100,
    )
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(client, lobby["uuid"], [{"kind": "decade", "value": "1999"}])

    await lobby_action(client, lobby["uuid"], "start")

    assert lobby_pool(test_database, lobby["uuid"])[0] == movie
    assert popular in lobby_pool(test_database, lobby["uuid"])


async def test_title_search_falls_back_to_a_lexical_match(
    client: AsyncClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    movie = seed_movie(
        movie_factory,
        tmdb_id=1,
        title="The Matrix",
        year=1999,
        genres=["Science Fiction"],
        popularity=1,
    )
    popular = seed_movie(
        movie_factory,
        tmdb_id=2,
        title="Popular",
        year=2001,
        genres=["Comedy"],
        popularity=100,
    )
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(client, lobby["uuid"], [{"kind": "title", "value": "Matri"}])

    await lobby_action(client, lobby["uuid"], "start")

    assert lobby_pool(test_database, lobby["uuid"])[0] == movie
    assert popular in lobby_pool(test_database, lobby["uuid"])


async def test_unresolvable_title_is_skipped(
    client: AsyncClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    filler = seed_movie(movie_factory, tmdb_id=1, title="Filler", year=2001, genres=["Comedy"])
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(client, lobby["uuid"], [{"kind": "title", "value": "Zzzzzzz"}])

    started = await lobby_action(client, lobby["uuid"], "start")

    assert started["pool_size"] == 1
    assert lobby_pool(test_database, lobby["uuid"]) == [filler]


async def test_idea_weights_follow_distinct_people(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    comedy = seed_movie(
        movie_factory,
        tmdb_id=1,
        title="Comedy",
        year=2001,
        genres=["Comedy"],
        popularity=1,
    )
    nineties = seed_movie(
        movie_factory,
        tmdb_id=2,
        title="Nineties",
        year=1995,
        genres=["Drama"],
        popularity=100,
    )
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(
        client,
        lobby["uuid"],
        [
            {"kind": "genre", "value": "Comedy"},
            {"kind": "decade", "value": "1990s"},
        ],
    )

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_open_lobby(bob_client, lobby["uuid"])
        await put_ideas(bob_client, lobby["uuid"], [{"kind": "genre", "value": "Comedy"}])
        await lobby_action(bob_client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "start")

    assert lobby_pool(test_database, lobby["uuid"]) == [comedy, nineties]


async def test_group_idea_deck_excludes_watched_and_keeps_up_next(
    client: AsyncClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    up_next = seed_movie(movie_factory, tmdb_id=1, title="Up next", year=2001, genres=["Comedy"])
    watched = seed_movie(movie_factory, tmdb_id=2, title="Watched", year=2002, genres=["Comedy"])
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        connection.execute(
            "INSERT INTO group_movies (group_id, movie_id, status) VALUES (%s, %s, 'up_next')",
            (group["id"], up_next),
        )
        connection.execute(
            "INSERT INTO group_movies (group_id, movie_id, status) VALUES (%s, %s, 'watched')",
            (group["id"], watched),
        )
    lobby = await create_group_lobby(client, group["id"])
    await put_ideas(client, lobby["uuid"], [{"kind": "genre", "value": "Comedy"}])
    await lobby_action(client, lobby["uuid"], "ready")

    await lobby_action(client, lobby["uuid"], "start")

    pool = lobby_pool(test_database, lobby["uuid"])
    assert up_next in pool
    assert watched not in pool


async def test_group_idea_filter_excludes_member_scored_up_next_film(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    scored = seed_movie(movie_factory, tmdb_id=3, title="Scored", year=2003, genres=["Comedy"])
    unscored = seed_movie(movie_factory, tmdb_id=4, title="Unscored", year=2004, genres=["Comedy"])
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    async with new_client(app) as bob:
        await register_member(bob, "bob")
        await join_group(bob, group["id"])
    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        connection.execute(
            "INSERT INTO group_movies (group_id, movie_id, status) VALUES (%s, %s, 'up_next')",
            (group["id"], scored),
        )
        connection.execute(
            "INSERT INTO group_movies (group_id, movie_id, status) VALUES (%s, %s, 'up_next')",
            (group["id"], unscored),
        )
        user_id = connection.execute("SELECT id FROM users WHERE username = 'alice'").fetchone()[0]
        connection.execute(
            "INSERT INTO personal_entries (user_id, movie_id, status, score) VALUES (%s, %s, 'watched', 6)",
            (user_id, scored),
        )
    lobby = await create_group_lobby(client, group["id"])
    await put_ideas(client, lobby["uuid"], [{"kind": "genre", "value": "Comedy"}])
    await lobby_action(client, lobby["uuid"], "ready")

    await lobby_action(client, lobby["uuid"], "start")

    pool = lobby_pool(test_database, lobby["uuid"])
    assert unscored in pool
    assert scored not in pool


async def test_group_normal_deck_interleaves_taste_and_diverse(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    group, liked, movies = await seed_taste_group(client, app, test_database, movie_factory)

    lobby = await create_group_lobby(client, group["id"])

    taste = movies[0:3]
    diverse = movies[3:6]
    assert lobby["pool_strategy"] == "taste"
    assert lobby_pool(test_database, lobby["uuid"]) == [
        taste[0],
        diverse[0],
        taste[1],
        diverse[1],
        taste[2],
        diverse[2],
    ]
    assert liked not in lobby_pool(test_database, lobby["uuid"])


async def test_group_idea_deck_keeps_matches_first_then_the_mix(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    group, _, movies = await seed_taste_group(client, app, test_database, movie_factory)
    comedy = seed_movie(
        movie_factory,
        tmdb_id=9100,
        title="Comedy Match",
        year=1999,
        genres=["Comedy"],
        popularity=500,
    )
    lobby = await create_group_lobby(client, group["id"])
    await put_ideas(client, lobby["uuid"], [{"kind": "genre", "value": "Comedy"}])
    await lobby_action(client, lobby["uuid"], "ready")

    await lobby_action(client, lobby["uuid"], "start")

    taste = movies[0:3]
    diverse = movies[3:6]
    pool = lobby_pool(test_database, lobby["uuid"])
    assert pool == [comedy, diverse[0], taste[0], diverse[1], taste[1], diverse[2], taste[2]]
    state = await lobby_state(client, lobby["uuid"])
    assert state["pool_strategy"] == "taste"


async def test_start_without_ideas_keeps_the_creation_pool(
    client: AsyncClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    seed_movie(movie_factory, tmdb_id=1, title="One", year=2001, genres=["Comedy"])
    seed_movie(movie_factory, tmdb_id=2, title="Two", year=2002, genres=["Drama"])
    await register_member(client)
    lobby = await create_lobby(client)
    before = lobby_pool(test_database, lobby["uuid"])

    await lobby_action(client, lobby["uuid"], "start")

    started = await lobby_state(client, lobby["uuid"])
    assert lobby_pool(test_database, lobby["uuid"]) == before
    assert started["pool_size"] == len(before)
    assert started["pool_strategy"] == "popular"


async def test_late_join_can_shape_the_deck_and_restart_resets_ideas(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    heat = seed_movie(movie_factory, tmdb_id=1, title="Heat", year=1995, genres=["Action"])
    await register_member(client)
    lobby = await create_lobby(client)

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_open_lobby(bob_client, lobby["uuid"])
        await lobby_action(bob_client, lobby["uuid"], "ready")
        submitted = await put_ideas(bob_client, lobby["uuid"], [{"kind": "title", "value": "Heat"}])
        assert submitted.status_code == 200
        host_state = await lobby_state(client, lobby["uuid"])
        assert host_state["word_cloud"][0]["label"] == "Heat"

        await lobby_action(client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "start")
        assert lobby_pool(test_database, lobby["uuid"]) == [heat]
        await lobby_action(client, lobby["uuid"], "end")
        response = await client.post(
            f"/api/lobby/{lobby['uuid']}/restart/",
            headers=csrf_headers(current_csrf(client)),
        )

    assert response.status_code == 201
    restarted = response.json()["lobby"]
    assert restarted["viewer_ideas"] == []
    assert restarted["word_cloud"] == []
    assert restarted["idea_count"] == 0


async def test_guest_claim_keeps_the_guest_ideas(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    seed_movie(movie_factory, tmdb_id=1, title="Heat", year=1995, genres=["Action"])
    await create_guest(client, "Riley")
    lobby = await create_lobby(client)
    await put_ideas(client, lobby["uuid"], [{"kind": "title", "value": "Heat"}])

    async with new_client(app) as member_client:
        await register_member(member_client, "alice")
        await join_open_lobby(member_client, lobby["uuid"])
        await lobby_action(member_client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "start")

        login = await client.post(
            "/api/auth/login",
            json={"identifier": "alice", "password": "correct horse"},
            headers=csrf_headers(current_csrf(client)),
        )
        assert login.status_code == 200
        claimed = await lobby_state(client, lobby["uuid"])

    assert claimed["viewer_ideas"] == [{"kind": "title", "value": "Heat", "normalized": "title:heat"}]


async def test_guest_claim_dedupes_overlapping_ideas(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    seed_movie(movie_factory, tmdb_id=1, title="Heat", year=1995, genres=["Action"])
    await create_guest(client, "Riley")
    lobby = await create_lobby(client)
    await put_ideas(
        client,
        lobby["uuid"],
        [
            {"kind": "title", "value": "Alpha"},
            {"kind": "title", "value": "Beta"},
            {"kind": "title", "value": "Gamma"},
        ],
    )

    async with new_client(app) as member_client:
        await register_member(member_client, "alice")
        await join_open_lobby(member_client, lobby["uuid"])
        await put_ideas(member_client, lobby["uuid"], [{"kind": "title", "value": "Gamma"}])
        await lobby_action(member_client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "start")

        login = await client.post(
            "/api/auth/login",
            json={"identifier": "alice", "password": "correct horse"},
            headers=csrf_headers(current_csrf(client)),
        )
        assert login.status_code == 200
        claimed = await lobby_state(client, lobby["uuid"])

    assert [idea["value"] for idea in claimed["viewer_ideas"]] == ["Gamma", "Alpha", "Beta"]


async def test_guest_claim_keeps_the_target_ideas_when_full(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    seed_movie(movie_factory, tmdb_id=1, title="Heat", year=1995, genres=["Action"])
    await create_guest(client, "Riley")
    lobby = await create_lobby(client)
    await put_ideas(
        client,
        lobby["uuid"],
        [
            {"kind": "title", "value": "Alpha"},
            {"kind": "title", "value": "Beta"},
            {"kind": "title", "value": "Gamma"},
        ],
    )

    async with new_client(app) as member_client:
        await register_member(member_client, "alice")
        await join_open_lobby(member_client, lobby["uuid"])
        await put_ideas(
            member_client,
            lobby["uuid"],
            [
                {"kind": "title", "value": "Delta"},
                {"kind": "title", "value": "Epsilon"},
                {"kind": "title", "value": "Zeta"},
            ],
        )
        await lobby_action(member_client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "start")

        login = await client.post(
            "/api/auth/login",
            json={"identifier": "alice", "password": "correct horse"},
            headers=csrf_headers(current_csrf(client)),
        )
        assert login.status_code == 200
        claimed = await lobby_state(client, lobby["uuid"])

    assert [idea["value"] for idea in claimed["viewer_ideas"]] == [
        "Delta",
        "Epsilon",
        "Zeta",
    ]


async def test_group_ideas_require_group_membership(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    seed_movie(movie_factory, tmdb_id=1, title="Heat", year=1995, genres=["Action"])
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    lobby = await create_group_lobby(client, group["id"])

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        denied = await put_ideas(bob_client, lobby["uuid"], [{"kind": "genre", "value": "Comedy"}])
        assert denied.status_code == 403

        await join_group(bob_client, group["id"])
        await join_open_lobby(bob_client, lobby["uuid"])
        allowed = await put_ideas(bob_client, lobby["uuid"], [{"kind": "genre", "value": "Comedy"}])
        assert allowed.status_code == 200


async def test_tier_title_idea_bypasses_the_eligibility_gate(
    client: AsyncClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    monkeypatch.setattr(app.state.settings, "deck_tier_enabled", True)
    obscure = seed_movie(
        movie_factory,
        tmdb_id=1,
        title="Obscure Gem",
        year=1980,
        genres=["Drama"],
        popularity=0.5,
        vote_count=10,
        tmdb_score=9.5,
        status="Released",
        poster_path=None,
    )
    seed_movie(movie_factory, tmdb_id=2, title="Filler", year=2010, genres=["Western"])
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(client, lobby["uuid"], [{"kind": "title", "value": "Obscure Gem"}])

    await lobby_action(client, lobby["uuid"], "start")
    pool = lobby_pool(test_database, lobby["uuid"])

    assert pool[0] == obscure


async def test_tier_title_idea_never_resolves_to_a_series(
    client: AsyncClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    monkeypatch.setattr(app.state.settings, "deck_tier_enabled", True)
    seed_movie(
        movie_factory,
        tmdb_id=1,
        title="Obscure Series",
        year=2020,
        genres=["Drama"],
        popularity=99.0,
        media_type="series",
        vote_count=99999,
        tmdb_score=9.9,
        status="Returning Series",
        poster_path="/poster.jpg",
    )
    filler = seed_movie(
        movie_factory,
        tmdb_id=2,
        title="Filler",
        year=2010,
        genres=["Western"],
        status="Released",
        poster_path="/poster.jpg",
    )
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(client, lobby["uuid"], [{"kind": "title", "value": "Obscure Series"}])

    await lobby_action(client, lobby["uuid"], "start")
    pool = lobby_pool(test_database, lobby["uuid"])

    assert pool == [filler]


async def test_tier_genre_matches_order_by_evergreen_after_weight(
    client: AsyncClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    monkeypatch.setattr(app.state.settings, "deck_tier_enabled", True)
    proven = seed_movie(
        movie_factory,
        tmdb_id=1,
        title="Proven Drama",
        year=2000,
        genres=["Drama"],
        popularity=999.0,
        vote_count=100000,
        tmdb_score=8.0,
        status="Released",
        poster_path="/poster.jpg",
    )
    newcomer = seed_movie(
        movie_factory,
        tmdb_id=2,
        title="New Drama",
        year=2001,
        genres=["Drama"],
        popularity=1.0,
        vote_count=500,
        tmdb_score=10.0,
        status="Released",
        poster_path="/poster.jpg",
    )
    seed_movie(
        movie_factory,
        tmdb_id=3,
        title="Posterless Drama",
        year=2002,
        genres=["Drama"],
        popularity=500.0,
        vote_count=99999,
        tmdb_score=9.9,
        status="Released",
        poster_path=None,
    )
    seed_movie(movie_factory, tmdb_id=4, title="Filler", year=2010, genres=["Western"])
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(client, lobby["uuid"], [{"kind": "genre", "value": "Drama"}])

    await lobby_action(client, lobby["uuid"], "start")
    pool = lobby_pool(test_database, lobby["uuid"])

    assert pool[:2] == [newcomer, proven]


async def test_tier_title_idea_bypasses_a_low_score(
    client: AsyncClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    monkeypatch.setattr(app.state.settings, "deck_tier_enabled", True)
    low_score = seed_movie(
        movie_factory,
        tmdb_id=1,
        title="Low Score Gem",
        year=1980,
        genres=["Drama"],
        popularity=0.5,
        vote_count=99999,
        tmdb_score=5.0,
        status="Released",
        poster_path="/poster.jpg",
    )
    seed_movie(movie_factory, tmdb_id=2, title="Filler", year=2010, genres=["Western"])
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(client, lobby["uuid"], [{"kind": "title", "value": "Low Score Gem"}])

    await lobby_action(client, lobby["uuid"], "start")
    pool = lobby_pool(test_database, lobby["uuid"])

    assert pool[0] == low_score


async def test_tier_decade_matches_order_by_evergreen_after_weight(
    client: AsyncClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    monkeypatch.setattr(app.state.settings, "deck_tier_enabled", True)
    proven = seed_movie(
        movie_factory,
        tmdb_id=1,
        title="Proven Nineties",
        year=1995,
        genres=["Drama"],
        popularity=999.0,
        vote_count=100000,
        tmdb_score=8.0,
        status="Released",
        poster_path="/poster.jpg",
    )
    newcomer = seed_movie(
        movie_factory,
        tmdb_id=2,
        title="New Nineties",
        year=1996,
        genres=["Drama"],
        popularity=1.0,
        vote_count=500,
        tmdb_score=10.0,
        status="Released",
        poster_path="/poster.jpg",
    )
    seed_movie(
        movie_factory,
        tmdb_id=3,
        title="Eighties Film",
        year=1985,
        genres=["Drama"],
        popularity=500.0,
        vote_count=50000,
        tmdb_score=9.0,
        status="Released",
        poster_path="/poster.jpg",
    )
    seed_movie(movie_factory, tmdb_id=4, title="Filler", year=2010, genres=["Western"])
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(client, lobby["uuid"], [{"kind": "decade", "value": "1990s"}])

    await lobby_action(client, lobby["uuid"], "start")
    pool = lobby_pool(test_database, lobby["uuid"])

    assert pool[:2] == [newcomer, proven]


async def test_tier_genre_weight_beats_evergreen_when_more_people_ask(
    client: AsyncClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    monkeypatch.setattr(app.state.settings, "deck_tier_enabled", True)
    drama = seed_movie(
        movie_factory,
        tmdb_id=1,
        title="Proven Drama",
        year=2000,
        genres=["Drama"],
        popularity=1.0,
        vote_count=100000,
        tmdb_score=8.0,
        status="Released",
        poster_path="/poster.jpg",
    )
    comedy = seed_movie(
        movie_factory,
        tmdb_id=2,
        title="New Comedy",
        year=2001,
        genres=["Comedy"],
        popularity=999.0,
        vote_count=500,
        tmdb_score=10.0,
        status="Released",
        poster_path="/poster.jpg",
    )
    seed_movie(movie_factory, tmdb_id=3, title="Filler", year=2010, genres=["Western"])
    await register_member(client)
    lobby = await create_lobby(client)
    await put_ideas(
        client,
        lobby["uuid"],
        [
            {"kind": "genre", "value": "Drama"},
            {"kind": "genre", "value": "Comedy"},
        ],
    )

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_open_lobby(bob_client, lobby["uuid"])
        await put_ideas(bob_client, lobby["uuid"], [{"kind": "genre", "value": "Drama"}])
        await lobby_action(bob_client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "start")

    pool = lobby_pool(test_database, lobby["uuid"])

    assert pool[:2] == [drama, comedy]


async def test_tier_creation_and_restart_pools_stay_in_the_tier(
    client: AsyncClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    monkeypatch.setattr(app.state.settings, "deck_tier_enabled", True)
    eligible_one = seed_movie(
        movie_factory,
        tmdb_id=1,
        title="Eligible One",
        year=2000,
        genres=["Drama"],
        popularity=1.0,
        vote_count=5000,
        tmdb_score=8.0,
        status="Released",
        poster_path="/poster.jpg",
    )
    eligible_two = seed_movie(
        movie_factory,
        tmdb_id=2,
        title="Eligible Two",
        year=2001,
        genres=["Comedy"],
        popularity=2.0,
        vote_count=4000,
        tmdb_score=7.0,
        status="Released",
        poster_path="/poster.jpg",
    )
    seed_movie(
        movie_factory,
        tmdb_id=3,
        title="Popular Series",
        year=2020,
        genres=["Drama"],
        popularity=999.0,
        media_type="series",
        vote_count=99999,
        tmdb_score=9.9,
        status="Returning Series",
        poster_path="/poster.jpg",
    )
    seed_movie(
        movie_factory,
        tmdb_id=4,
        title="Popular Posterless",
        year=2002,
        genres=["Drama"],
        popularity=998.0,
        vote_count=99999,
        tmdb_score=9.9,
        status="Released",
        poster_path=None,
    )
    await register_member(client)
    lobby = await create_lobby(client)

    creation_pool = lobby_pool(test_database, lobby["uuid"])
    assert set(creation_pool) == {eligible_one, eligible_two}

    await lobby_action(client, lobby["uuid"], "end")
    restarted = await client.post(
        f"/api/lobby/{lobby['uuid']}/restart/",
        json={},
        headers=csrf_headers(current_csrf(client)),
    )
    assert restarted.status_code == 201
    new_uuid = restarted.json()["lobby"]["uuid"]

    restarted_pool = lobby_pool(test_database, new_uuid)
    assert set(restarted_pool) == {eligible_one, eligible_two}


async def test_tier_group_lobby_creation_and_restart_stay_in_the_tier(
    client: AsyncClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    monkeypatch.setattr(app.state.settings, "deck_tier_enabled", True)
    eligible_one = seed_movie(
        movie_factory,
        tmdb_id=1,
        title="Eligible One",
        year=2000,
        genres=["Drama"],
        popularity=1.0,
        vote_count=5000,
        tmdb_score=8.0,
        status="Released",
        poster_path="/poster.jpg",
    )
    eligible_two = seed_movie(
        movie_factory,
        tmdb_id=2,
        title="Eligible Two",
        year=2001,
        genres=["Comedy"],
        popularity=2.0,
        vote_count=4000,
        tmdb_score=7.0,
        status="Released",
        poster_path="/poster.jpg",
    )
    seed_movie(
        movie_factory,
        tmdb_id=3,
        title="Popular Series",
        year=2020,
        genres=["Drama"],
        popularity=999.0,
        media_type="series",
        vote_count=99999,
        tmdb_score=9.9,
        status="Returning Series",
        poster_path="/poster.jpg",
    )
    seed_movie(
        movie_factory,
        tmdb_id=4,
        title="Popular Posterless",
        year=2002,
        genres=["Drama"],
        popularity=998.0,
        vote_count=99999,
        tmdb_score=9.9,
        status="Released",
        poster_path=None,
    )
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    lobby = await create_group_lobby(client, group["id"])

    creation_pool = lobby_pool(test_database, lobby["uuid"])
    assert set(creation_pool) == {eligible_one, eligible_two}

    await lobby_action(client, lobby["uuid"], "end")
    restarted = await client.post(
        f"/api/lobby/{lobby['uuid']}/restart/",
        json={},
        headers=csrf_headers(current_csrf(client)),
    )
    assert restarted.status_code == 201
    new_uuid = restarted.json()["lobby"]["uuid"]

    restarted_pool = lobby_pool(test_database, new_uuid)
    assert set(restarted_pool) == {eligible_one, eligible_two}
