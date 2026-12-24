from collections.abc import Callable
from uuid import UUID

import psycopg
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.core.config import Settings
from app.models.embedding import MovieEmbedding
from app.realtime.events import LobbyChanged
from app.services.embeddings import EMBED_DIMENSIONS
from tests.api.helpers import (
    add_film,
    create_group,
    create_group_lobby,
    create_lobby,
    csrf_headers,
    current_csrf,
    join_group,
    lobby_action,
    lobby_state,
    new_client,
    register_member,
)
from tests.conftest import _database_url


def insert_movies(movie_factory: Callable[..., int], count: int) -> None:
    for index in range(count):
        movie_factory(tmdb_id=300000 + index, title=f"Movie {index}")


def _switches(lobby: dict) -> tuple[bool, bool]:
    return lobby["use_group_taste"], lobby["use_member_taste"]


def _lobby_pool(test_database: Settings, lobby_id: str) -> list[int]:
    with psycopg.connect(_database_url(test_database)) as connection:
        row = connection.execute("SELECT pool FROM lobbies WHERE id = %s", (lobby_id,)).fetchone()
    assert row is not None
    return [int(movie_id) for movie_id in row[0]]


async def _seed_embeddings(app: FastAPI, embeddings: list[tuple[int, list[float]]]) -> None:
    async with app.state.sessionmaker() as session:
        session.add_all(
            [
                MovieEmbedding(
                    movie_id=movie_id,
                    model=app.state.settings.embedding_model,
                    model_digest=app.state.settings.embedding_model_digest,
                    dimensions=EMBED_DIMENSIONS,
                    source_digest="test",
                    embedding=vector,
                )
                for movie_id, vector in embeddings
            ]
        )
        await session.commit()


def _vector(*values: float) -> list[float]:
    return [*values, *([0.0] * (EMBED_DIMENSIONS - len(values)))]


async def test_group_lobby_defaults_both_switches_on(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 2)
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    lobby = await create_group_lobby(client, group["id"])

    assert _switches(lobby) == (True, True)
    assert lobby["capabilities"]["can_change_taste"] is True


async def test_group_lobby_creation_accepts_switches_on_both_endpoints(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 2)
    await register_member(client)
    first_group = await create_group(client, "First Club")
    second_group = await create_group(client, "Second Club")

    first = await create_group_lobby(
        client,
        first_group["id"],
        {"use_group_taste": False, "use_member_taste": True},
    )
    second = await create_lobby(
        client,
        second_group["id"],
        {"use_group_taste": True, "use_member_taste": False},
    )

    assert _switches(first) == (False, True)
    assert first["pool_strategy"] == "popular"
    assert _switches(second) == (True, False)


@pytest.mark.parametrize(
    ("flags", "expected_switches", "expected_strategy"),
    [
        ({"use_group_taste": True, "use_member_taste": False}, (True, False), "taste"),
        ({"use_group_taste": False, "use_member_taste": True}, (False, True), "taste"),
        ({"use_group_taste": False, "use_member_taste": False}, (False, False), "popular"),
    ],
)
async def test_group_lobby_creation_switches_select_pool(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
    flags: dict[str, bool],
    expected_switches: tuple[bool, bool],
    expected_strategy: str,
) -> None:
    liked = movie_factory(tmdb_id=311001, title="Liked", media_type="movie", adult=False)
    candidate = movie_factory(tmdb_id=311002, title="Candidate", media_type="movie", adult=False)
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    score = await client.put(
        f"/api/me/list/{liked}",
        json={"status": "watched", "score": 8},
        headers=csrf_headers(current_csrf(client)),
    )
    assert score.status_code == 200
    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        connection.execute(
            "INSERT INTO group_movies (group_id, movie_id, status) VALUES (%s, %s, 'up_next')",
            (group["id"], liked),
        )
    await _seed_embeddings(
        app,
        [
            (liked, _vector(1.0, 0.0)),
            (candidate, _vector(0.9, 0.1)),
        ],
    )

    lobby = await create_group_lobby(client, group["id"], flags)

    assert _switches(lobby) == expected_switches
    assert lobby["pool_strategy"] == expected_strategy
    assert lobby["pool_size"] == 1


async def test_group_lobby_restart_carries_switches_into_pool_selection(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    liked = movie_factory(tmdb_id=311003, title="Liked", media_type="movie", adult=False)
    candidate = movie_factory(tmdb_id=311004, title="Candidate", media_type="movie", adult=False)
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    score = await client.put(
        f"/api/me/list/{liked}",
        json={"status": "watched", "score": 8},
        headers=csrf_headers(current_csrf(client)),
    )
    assert score.status_code == 200
    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        connection.execute(
            "INSERT INTO group_movies (group_id, movie_id, status) VALUES (%s, %s, 'up_next')",
            (group["id"], liked),
        )
    await _seed_embeddings(
        app,
        [
            (liked, _vector(1.0, 0.0)),
            (candidate, _vector(0.9, 0.1)),
        ],
    )
    lobby = await create_group_lobby(
        client,
        group["id"],
        {"use_group_taste": False, "use_member_taste": False},
    )
    assert lobby["pool_strategy"] == "popular"
    await lobby_action(client, lobby["uuid"], "end")

    response = await client.post(
        f"/api/lobby/{lobby['uuid']}/restart/",
        json={},
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 201
    restarted = response.json()["lobby"]
    assert _switches(restarted) == (False, False)
    assert restarted["pool_strategy"] == "popular"
    assert restarted["pool_size"] == 1


async def test_open_lobby_rejects_enabling_group_taste(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 1)
    await register_member(client)
    headers = csrf_headers(current_csrf(client))

    enabled = await client.post(
        "/api/lobby/",
        json={"use_group_taste": True},
        headers=headers,
    )
    non_boolean = await client.post(
        "/api/lobby/",
        json={"use_member_taste": 1},
        headers=headers,
    )

    assert enabled.status_code == 422
    assert enabled.json()["error"]["code"] == "invalid_request"
    assert non_boolean.status_code == 422
    assert non_boolean.json()["error"]["code"] == "invalid_request"


async def test_group_lobby_creation_rejects_non_boolean_switches(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 1)
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    headers = csrf_headers(current_csrf(client))

    for body in ({"use_group_taste": "no"}, {"use_member_taste": 1}):
        group_response = await client.post(
            f"/api/groups/{group['id']}/lobbies",
            json=body,
            headers=headers,
        )
        general_response = await client.post(
            "/api/lobby/",
            json={"group_uuid": group["id"], **body},
            headers=headers,
        )
        assert group_response.status_code == 422, body
        assert group_response.json()["error"]["code"] == "invalid_request", body
        assert general_response.status_code == 422, body
        assert general_response.json()["error"]["code"] == "invalid_request", body


async def test_taste_action_rebuilds_group_pool_and_broadcasts(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    liked = movie_factory(tmdb_id=310001, title="Liked", media_type="movie", adult=False)
    candidate = movie_factory(tmdb_id=310002, title="Candidate", media_type="movie", adult=False)
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    lobby = await create_group_lobby(client, group["id"])
    assert lobby["pool_strategy"] == "popular"
    assert lobby["version"] == 0

    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        connection.execute(
            "INSERT INTO group_movies (group_id, movie_id, status) VALUES (%s, %s, 'watched')",
            (group["id"], liked),
        )
        user_id = connection.execute("SELECT id FROM users WHERE username = 'alice'").fetchone()[0]
        connection.execute(
            "INSERT INTO personal_entries (user_id, movie_id, status, score) VALUES (%s, %s, 'watched', 8)",
            (user_id, liked),
        )
    await _seed_embeddings(
        app,
        [
            (liked, _vector(1.0, 0.0)),
            (candidate, _vector(0.9, 0.1)),
        ],
    )
    published: list[LobbyChanged] = []

    async def publisher(event: LobbyChanged) -> None:
        published.append(event)

    monkeypatch.setattr(app.state.hub, "publish", publisher)
    headers = csrf_headers(current_csrf(client))

    member_only = await client.post(
        f"/api/lobby/{lobby['uuid']}/taste/",
        json={"use_group_taste": False},
        headers=headers,
    )
    assert member_only.status_code == 200
    member_state = member_only.json()["lobby"]
    assert _switches(member_state) == (False, True)
    assert member_state["version"] == 1
    assert member_state["pool_strategy"] == "taste"
    assert member_state["pool_size"] == 1

    neither = await client.post(
        f"/api/lobby/{lobby['uuid']}/taste/",
        json={"use_member_taste": False},
        headers=headers,
    )
    assert neither.status_code == 200
    neither_state = neither.json()["lobby"]
    assert _switches(neither_state) == (False, False)
    assert neither_state["version"] == 2
    assert neither_state["pool_strategy"] == "popular"

    group_only = await client.post(
        f"/api/lobby/{lobby['uuid']}/taste/",
        json={"use_group_taste": True},
        headers=headers,
    )
    assert group_only.status_code == 200
    group_state = group_only.json()["lobby"]
    assert _switches(group_state) == (True, False)
    assert group_state["version"] == 3
    assert group_state["pool_strategy"] == "taste"

    assert [event.reason for event in published] == ["taste", "taste", "taste"]
    assert [event.version for event in published] == [1, 2, 3]
    assert {event.lobby_id for event in published} == {UUID(lobby["uuid"])}


async def test_taste_action_is_noop_when_switches_and_pool_unchanged(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    insert_movies(movie_factory, 2)
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    lobby = await create_group_lobby(client, group["id"])
    pool_before = _lobby_pool(test_database, lobby["uuid"])
    published: list[LobbyChanged] = []

    async def publisher(event: LobbyChanged) -> None:
        published.append(event)

    monkeypatch.setattr(app.state.hub, "publish", publisher)
    response = await client.post(
        f"/api/lobby/{lobby['uuid']}/taste/",
        json={"use_group_taste": True, "use_member_taste": True},
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 200
    state = response.json()["lobby"]
    assert _switches(state) == (True, True)
    assert state["version"] == lobby["version"]
    assert state["pool_size"] == lobby["pool_size"]
    assert _lobby_pool(test_database, lobby["uuid"]) == pool_before
    assert published == []


async def test_taste_rebuild_excludes_member_scored_up_next_group_film(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    scored = movie_factory(tmdb_id=310003, title="Scored up next", media_type="movie", adult=False)
    candidate = movie_factory(tmdb_id=310004, title="Candidate", media_type="movie", adult=False)
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    async with new_client(app) as bob:
        await register_member(bob, "bob")
        await join_group(bob, group["id"])
    lobby = await create_group_lobby(client, group["id"])
    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        connection.execute(
            "INSERT INTO group_movies (group_id, movie_id, status) VALUES (%s, %s, 'up_next')",
            (group["id"], scored),
        )
        user_id = connection.execute("SELECT id FROM users WHERE username = 'alice'").fetchone()[0]
        connection.execute(
            "INSERT INTO personal_entries (user_id, movie_id, status, score) VALUES (%s, %s, 'watched', 6)",
            (user_id, scored),
        )
    response = await client.post(
        f"/api/lobby/{lobby['uuid']}/taste/",
        json={"use_member_taste": False},
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 200
    state = response.json()["lobby"]
    assert state["pool_strategy"] == "popular"
    assert state["pool_size"] == 1
    started = await lobby_action(client, lobby["uuid"], "start")
    assert started["current_movie"]["id"] == candidate


async def test_group_ready_pool_does_not_rebuild_on_personal_edit_until_start(
    client: AsyncClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    scored = movie_factory(tmdb_id=310007, title="Scored Later", media_type="movie", adult=False, popularity=100.0)
    candidate = movie_factory(tmdb_id=310008, title="Candidate Later", media_type="movie", adult=False, popularity=1.0)
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    await add_film(client, group["id"], 310007)
    lobby = await create_group_lobby(client, group["id"])

    def current_pool() -> list[int]:
        with psycopg.connect(_database_url(test_database)) as connection:
            row = connection.execute("SELECT pool FROM lobbies WHERE id = %s", (UUID(lobby["uuid"]),)).fetchone()
        assert row is not None
        return [int(movie_id) for movie_id in row[0]]

    initial_pool = current_pool()
    assert set(initial_pool) == {scored, candidate}
    assert (await lobby_state(client, lobby["uuid"]))["version"] == 0

    entry = await client.put(
        f"/api/me/list/{scored}",
        json={"status": "watched", "score": 8.0},
        headers=csrf_headers(current_csrf(client)),
    )
    assert entry.status_code == 200

    assert current_pool() == initial_pool
    assert (await lobby_state(client, lobby["uuid"]))["version"] == 0

    ideas = await client.put(
        f"/api/lobby/{lobby['uuid']}/ideas/",
        json={"ideas": [{"kind": "title", "value": "Candidate Later"}]},
        headers=csrf_headers(current_csrf(client)),
    )
    assert ideas.status_code == 200
    started = await lobby_action(client, lobby["uuid"], "start")

    assert started["status"] == "playing"
    assert started["pool_strategy"] == "popular"
    rebuilt_pool = current_pool()
    assert scored not in rebuilt_pool
    assert candidate in rebuilt_pool


async def test_taste_action_rejects_finished_room(
    client: AsyncClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    lobby = await create_group_lobby(client, group["id"])
    headers = csrf_headers(current_csrf(client))
    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        connection.execute(
            "UPDATE lobbies SET status = 'finished' WHERE id = %s",
            (UUID(lobby["uuid"]),),
        )

    response = await client.post(
        f"/api/lobby/{lobby['uuid']}/taste/",
        json={"use_member_taste": False},
        headers=headers,
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "invalid_state"


async def test_group_lobby_restart_excludes_member_scored_up_next_film(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    scored = movie_factory(tmdb_id=310005, title="Scored up next", media_type="movie", adult=False)
    candidate = movie_factory(tmdb_id=310006, title="Candidate", media_type="movie", adult=False)
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    async with new_client(app) as bob:
        await register_member(bob, "bob")
        await join_group(bob, group["id"])
    lobby = await create_group_lobby(client, group["id"])
    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        connection.execute(
            "INSERT INTO group_movies (group_id, movie_id, status) VALUES (%s, %s, 'up_next')",
            (group["id"], scored),
        )
        user_id = connection.execute("SELECT id FROM users WHERE username = 'alice'").fetchone()[0]
        connection.execute(
            "INSERT INTO personal_entries (user_id, movie_id, status, score) VALUES (%s, %s, 'watched', 6)",
            (user_id, scored),
        )
    await lobby_action(client, lobby["uuid"], "end")
    response = await client.post(
        f"/api/lobby/{lobby['uuid']}/restart/",
        json={},
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 201
    restarted = response.json()["lobby"]
    assert restarted["pool_strategy"] == "popular"
    assert restarted["pool_size"] == 1
    started = await lobby_action(client, restarted["uuid"], "start")
    assert started["current_movie"]["id"] == candidate


async def test_taste_action_permissions_and_payload_validation(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 2)
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        await join_group(bob, group["id"])
        lobby = await create_group_lobby(client, group["id"])
        non_host = await bob.post(
            f"/api/lobby/{lobby['uuid']}/taste/",
            json={"use_group_taste": False},
            headers=csrf_headers(current_csrf(bob)),
        )
    assert non_host.status_code == 403
    assert non_host.json()["error"]["code"] == "not_host"
    headers = csrf_headers(current_csrf(client))

    for body in (
        {},
        {"use_group_taste": "no"},
        {"use_member_taste": 1},
        {"other": True},
    ):
        invalid = await client.post(
            f"/api/lobby/{lobby['uuid']}/taste/",
            json=body,
            headers=headers,
        )
        assert invalid.status_code == 400, body
        assert invalid.json()["error"]["code"] == "invalid_choice", body

    started = await lobby_action(client, lobby["uuid"], "start")
    assert started["capabilities"]["can_change_taste"] is False
    locked = await client.post(
        f"/api/lobby/{lobby['uuid']}/taste/",
        json={"use_member_taste": False},
        headers=headers,
    )
    assert locked.status_code == 409
    assert locked.json()["error"]["code"] == "invalid_state"

    open_lobby = await create_lobby(client)
    open_headers = csrf_headers(current_csrf(client))
    open_group = await client.post(
        f"/api/lobby/{open_lobby['uuid']}/taste/",
        json={"use_group_taste": True},
        headers=open_headers,
    )
    assert open_group.status_code == 400
    assert open_group.json()["error"]["code"] == "invalid_choice"
    open_member = await client.post(
        f"/api/lobby/{open_lobby['uuid']}/taste/",
        json={"use_member_taste": False},
        headers=open_headers,
    )
    assert open_member.status_code == 200
    assert _switches(open_member.json()["lobby"]) == (False, False)


async def test_taste_capability_is_host_only_and_ready_only(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 2)
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        await join_group(bob, group["id"])
        lobby = await create_group_lobby(client, group["id"])
        bob_state = await lobby_state(bob, lobby["uuid"])

    host_state = await lobby_state(client, lobby["uuid"])
    assert host_state["capabilities"]["can_change_taste"] is True
    assert bob_state["capabilities"]["can_change_taste"] is False

    await lobby_action(client, lobby["uuid"], "start")
    playing = await lobby_state(client, lobby["uuid"])
    assert playing["capabilities"]["can_change_taste"] is False

    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        connection.execute(
            "UPDATE lobbies SET status = 'final_round' WHERE id = %s",
            (UUID(lobby["uuid"]),),
        )
    final_round = await lobby_state(client, lobby["uuid"])
    assert final_round["capabilities"]["can_change_taste"] is False
    rejected = await client.post(
        f"/api/lobby/{lobby['uuid']}/taste/",
        json={"use_member_taste": False},
        headers=csrf_headers(current_csrf(client)),
    )
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "invalid_state"

    await lobby_action(client, lobby["uuid"], "end")
    finished = await lobby_state(client, lobby["uuid"])
    assert finished["capabilities"]["can_change_taste"] is False


async def _seed_idea_scenario(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> dict:
    liked = movie_factory(tmdb_id=320001, title="Personal liked", media_type="movie", adult=False)
    close = movie_factory(tmdb_id=320002, title="Close", media_type="movie", adult=False, popularity=1.0)
    popular = movie_factory(tmdb_id=320003, title="Popular", media_type="movie", adult=False, popularity=100.0)
    movie_factory(tmdb_id=320004, title="Heat", media_type="movie", adult=False, popularity=0.5)
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    score = await client.put(
        f"/api/me/list/{liked}",
        json={"status": "watched", "score": 8},
        headers=csrf_headers(current_csrf(client)),
    )
    assert score.status_code == 200
    await _seed_embeddings(
        app,
        [
            (liked, _vector(1.0, 0.0)),
            (close, _vector(0.9, 0.1)),
            (popular, _vector(0.0, 1.0)),
        ],
    )
    return await create_group_lobby(client, group["id"])


async def test_group_idea_start_uses_current_switches_for_fill(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    lobby = await _seed_idea_scenario(client, app, movie_factory)
    assert lobby["pool_strategy"] == "taste"
    response = await client.put(
        f"/api/lobby/{lobby['uuid']}/ideas/",
        json={"ideas": [{"kind": "title", "value": "Heat"}]},
        headers=csrf_headers(current_csrf(client)),
    )
    assert response.status_code == 200
    toggled = await client.post(
        f"/api/lobby/{lobby['uuid']}/taste/",
        json={"use_group_taste": False, "use_member_taste": False},
        headers=csrf_headers(current_csrf(client)),
    )
    assert toggled.status_code == 200
    started = await lobby_action(client, lobby["uuid"], "start")

    assert started["status"] == "playing"
    assert started["pool_strategy"] == "popular"
    assert started["current_movie"]["title"] == "Heat"
    state = await lobby_state(client, lobby["uuid"])
    assert state["pool_index"] == 0


async def test_group_idea_start_fill_uses_enabled_blend(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    lobby = await _seed_idea_scenario(client, app, movie_factory)
    response = await client.put(
        f"/api/lobby/{lobby['uuid']}/ideas/",
        json={"ideas": [{"kind": "title", "value": "Heat"}]},
        headers=csrf_headers(current_csrf(client)),
    )
    assert response.status_code == 200
    started = await lobby_action(client, lobby["uuid"], "start")

    assert started["status"] == "playing"
    assert started["pool_strategy"] == "taste"
    assert started["current_movie"]["title"] == "Heat"
    with psycopg.connect(_database_url(test_database)) as connection:
        ids = dict(
            connection.execute("SELECT tmdb_id, id FROM movies WHERE tmdb_id BETWEEN 320001 AND 320004").fetchall()
        )
        row = connection.execute("SELECT pool FROM lobbies WHERE id = %s", (lobby["uuid"],)).fetchone()
    assert row is not None
    pool = [int(movie_id) for movie_id in row[0]]
    assert pool[:4] == [ids[320004], ids[320001], ids[320002], ids[320003]]
