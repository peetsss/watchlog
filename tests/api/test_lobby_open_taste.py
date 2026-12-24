from collections.abc import Callable

import psycopg
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.core.config import Settings
from app.models.embedding import MovieEmbedding
from app.realtime.events import LobbyChanged
from app.services.embeddings import EMBED_DIMENSIONS
from tests.api.helpers import (
    create_guest,
    create_lobby,
    csrf_headers,
    current_csrf,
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


async def _set_entry(
    client: AsyncClient,
    movie_id: int,
    body: dict[str, object],
) -> None:
    response = await client.put(
        f"/api/me/list/{movie_id}",
        json=body,
        headers=csrf_headers(current_csrf(client)),
    )
    assert response.status_code == 200


def _lobby_pool(test_database: Settings, lobby_id: str) -> list[int]:
    with psycopg.connect(_database_url(test_database)) as connection:
        row = connection.execute("SELECT pool FROM lobbies WHERE id = %s", (lobby_id,)).fetchone()
    assert row is not None
    return [int(movie_id) for movie_id in row[0]]


async def _register_member_with_entries(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
    *,
    username: str = "alice",
) -> tuple[int, int, int, int, int, int]:
    liked = movie_factory(tmdb_id=400001, title="Liked", media_type="movie", adult=False, popularity=1.0)
    seen_movie = movie_factory(tmdb_id=400002, title="Seen", media_type="movie", adult=False, popularity=90.0)
    wanted_movie = movie_factory(tmdb_id=400003, title="Wanted", media_type="movie", adult=False, popularity=50.0)
    taste_close = movie_factory(tmdb_id=400004, title="Taste close", media_type="movie", adult=False, popularity=1.0)
    popular_far = movie_factory(tmdb_id=400005, title="Popular far", media_type="movie", adult=False, popularity=100.0)
    other = movie_factory(tmdb_id=400006, title="Other", media_type="movie", adult=False, popularity=10.0)
    await register_member(client, username)
    await _set_entry(client, liked, {"status": "watched", "score": 8})
    await _set_entry(client, seen_movie, {"status": "seen"})
    await _set_entry(client, wanted_movie, {"status": "want_to_watch"})
    await _seed_embeddings(
        app,
        [
            (liked, _vector(1.0, 0.0)),
            (taste_close, _vector(0.9, 0.1)),
            (popular_far, _vector(0.0, 1.0)),
        ],
    )
    return liked, seen_movie, wanted_movie, taste_close, popular_far, other


async def test_open_lobby_creation_uses_players_taste_and_always_excludes_seen_watched(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    liked, seen_movie, wanted_movie, taste_close, _popular, _other = await _register_member_with_entries(
        client, app, movie_factory
    )

    lobby = await create_lobby(client)

    assert (lobby["use_group_taste"], lobby["use_member_taste"]) == (False, True)
    assert lobby["pool_strategy"] == "taste"
    pool = _lobby_pool(test_database, lobby["uuid"])
    assert liked not in pool
    assert seen_movie not in pool
    assert wanted_movie in pool
    assert taste_close in pool
    await lobby_action(client, lobby["uuid"], "end")

    switched_off = await create_lobby(client, flags={"use_member_taste": False})

    assert (switched_off["use_group_taste"], switched_off["use_member_taste"]) == (False, False)
    assert switched_off["pool_strategy"] == "popular"
    off_pool = _lobby_pool(test_database, switched_off["uuid"])
    assert liked not in off_pool
    assert seen_movie not in off_pool
    assert wanted_movie in off_pool


async def test_open_taste_action_rebuilds_pool_and_broadcasts(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    liked, _seen, wanted, _taste_close, _popular, _other = await _register_member_with_entries(
        client, app, movie_factory
    )
    lobby = await create_lobby(client)
    assert lobby["pool_strategy"] == "taste"
    published: list[LobbyChanged] = []

    async def publisher(event: LobbyChanged) -> None:
        published.append(event)

    monkeypatch.setattr(app.state.hub, "publish", publisher)
    headers = csrf_headers(current_csrf(client))

    off = await client.post(
        f"/api/lobby/{lobby['uuid']}/taste/",
        json={"use_member_taste": False},
        headers=headers,
    )
    assert off.status_code == 200
    off_state = off.json()["lobby"]
    assert (off_state["use_group_taste"], off_state["use_member_taste"]) == (False, False)
    assert off_state["version"] == 1
    assert off_state["pool_strategy"] == "popular"
    assert liked not in _lobby_pool(test_database, lobby["uuid"])

    on = await client.post(
        f"/api/lobby/{lobby['uuid']}/taste/",
        json={"use_member_taste": True},
        headers=headers,
    )
    assert on.status_code == 200
    on_state = on.json()["lobby"]
    assert (on_state["use_group_taste"], on_state["use_member_taste"]) == (False, True)
    assert on_state["version"] == 2
    assert on_state["pool_strategy"] == "taste"
    pool = _lobby_pool(test_database, lobby["uuid"])
    assert liked not in pool
    assert wanted in pool

    assert [event.reason for event in published] == ["taste", "taste"]
    assert [event.version for event in published] == [1, 2]


async def test_open_taste_action_is_noop_when_switch_and_pool_unchanged(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _register_member_with_entries(client, app, movie_factory)
    lobby = await create_lobby(client)
    assert (lobby["use_group_taste"], lobby["use_member_taste"]) == (False, True)
    pool_before = _lobby_pool(test_database, lobby["uuid"])
    published: list[LobbyChanged] = []

    async def publisher(event: LobbyChanged) -> None:
        published.append(event)

    monkeypatch.setattr(app.state.hub, "publish", publisher)
    response = await client.post(
        f"/api/lobby/{lobby['uuid']}/taste/",
        json={"use_member_taste": True},
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 200
    state = response.json()["lobby"]
    assert (state["use_group_taste"], state["use_member_taste"]) == (False, True)
    assert state["version"] == lobby["version"]
    assert _lobby_pool(test_database, lobby["uuid"]) == pool_before
    assert published == []


async def test_open_guest_host_can_change_players_taste_and_non_host_rejected(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    movie_factory(tmdb_id=400011, title="One", media_type="movie", adult=False)
    movie_factory(tmdb_id=400012, title="Two", media_type="movie", adult=False)
    await create_guest(client, "Riley")
    lobby = await create_lobby(client)
    assert lobby["players"][0]["is_guest"] is True
    assert lobby["capabilities"]["can_change_taste"] is True
    headers = csrf_headers(current_csrf(client))

    changed = await client.post(
        f"/api/lobby/{lobby['uuid']}/taste/",
        json={"use_member_taste": False},
        headers=headers,
    )

    assert changed.status_code == 200
    assert (changed.json()["lobby"]["use_group_taste"], changed.json()["lobby"]["use_member_taste"]) == (
        False,
        False,
    )
    assert changed.json()["lobby"]["capabilities"]["can_change_taste"] is True
    invalid = await client.post(
        f"/api/lobby/{lobby['uuid']}/taste/",
        json={"use_group_taste": True},
        headers=headers,
    )
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "invalid_choice"

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        await join_open_lobby(bob, lobby["uuid"])
        bob_state = await lobby_state(bob, lobby["uuid"])
        rejected = await bob.post(
            f"/api/lobby/{lobby['uuid']}/taste/",
            json={"use_member_taste": True},
            headers=csrf_headers(current_csrf(bob)),
        )
    assert bob_state["capabilities"]["can_change_taste"] is False
    assert rejected.status_code == 403
    assert rejected.json()["error"]["code"] == "not_host"

    await lobby_action(client, lobby["uuid"], "start")
    locked = await client.post(
        f"/api/lobby/{lobby['uuid']}/taste/",
        json={"use_member_taste": True},
        headers=headers,
    )
    assert locked.status_code == 409
    assert locked.json()["error"]["code"] == "invalid_state"


async def test_open_lobby_rebuilds_pool_when_ready_members_join_and_leave(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    liked = movie_factory(tmdb_id=400021, title="Liked", media_type="movie", adult=False, popularity=1.0)
    seen_movie = movie_factory(tmdb_id=400022, title="Seen", media_type="movie", adult=False, popularity=100.0)
    wanted = movie_factory(tmdb_id=400023, title="Wanted", media_type="movie", adult=False, popularity=50.0)
    taste_close = movie_factory(tmdb_id=400024, title="Taste close", media_type="movie", adult=False, popularity=1.0)
    other = movie_factory(tmdb_id=400025, title="Other", media_type="movie", adult=False, popularity=20.0)
    await register_member(client)
    lobby = await create_lobby(client)
    assert lobby["pool_strategy"] == "popular"
    await _seed_embeddings(
        app,
        [
            (liked, _vector(1.0, 0.0)),
            (taste_close, _vector(0.9, 0.1)),
            (other, _vector(0.0, 1.0)),
        ],
    )
    published: list[LobbyChanged] = []

    async def publisher(event: LobbyChanged) -> None:
        published.append(event)

    monkeypatch.setattr(app.state.hub, "publish", publisher)

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        await _set_entry(bob, liked, {"status": "watched", "score": 8})
        await _set_entry(bob, seen_movie, {"status": "seen"})
        await _set_entry(bob, wanted, {"status": "want_to_watch"})
        joined = await join_open_lobby(bob, lobby["uuid"])
        joined_pool = _lobby_pool(test_database, lobby["uuid"])
        assert joined["pool_strategy"] == "taste"
        assert liked not in joined_pool
        assert seen_movie not in joined_pool
        assert wanted in joined_pool
        assert taste_close in joined_pool
        left = await bob.post(
            f"/api/lobby/{lobby['uuid']}/leave/",
            json={},
            headers=csrf_headers(current_csrf(bob)),
        )
        assert left.status_code == 204

    after_pool = _lobby_pool(test_database, lobby["uuid"])
    state = await lobby_state(client, lobby["uuid"])
    assert state["pool_strategy"] == "popular"
    assert set(after_pool) == {liked, seen_movie, wanted, taste_close, other}
    assert [event.reason for event in published] == ["join", "leave"]


async def test_open_restart_carries_taste_switch_and_recomputes_from_seats(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    liked, seen_movie, wanted, taste_close, _popular, _other = await _register_member_with_entries(
        client, app, movie_factory
    )
    lobby = await create_lobby(client)
    await lobby_action(client, lobby["uuid"], "end")
    response = await client.post(
        f"/api/lobby/{lobby['uuid']}/restart/",
        json={},
        headers=csrf_headers(current_csrf(client)),
    )
    assert response.status_code == 201
    restarted = response.json()["lobby"]
    assert (restarted["use_group_taste"], restarted["use_member_taste"]) == (False, True)
    assert restarted["pool_strategy"] == "taste"
    restarted_pool = _lobby_pool(test_database, restarted["uuid"])
    assert liked not in restarted_pool
    assert seen_movie not in restarted_pool
    assert wanted in restarted_pool
    assert taste_close in restarted_pool
    await lobby_action(client, restarted["uuid"], "end")

    switched_off = await create_lobby(client, flags={"use_member_taste": False})
    await lobby_action(client, switched_off["uuid"], "end")
    off_restart = await client.post(
        f"/api/lobby/{switched_off['uuid']}/restart/",
        json={},
        headers=csrf_headers(current_csrf(client)),
    )
    assert off_restart.status_code == 201
    off_state = off_restart.json()["lobby"]
    assert (off_state["use_group_taste"], off_state["use_member_taste"]) == (False, False)
    assert off_state["pool_strategy"] == "popular"
    off_pool = _lobby_pool(test_database, off_state["uuid"])
    assert liked not in off_pool
    assert seen_movie not in off_pool
    assert wanted in off_pool


async def test_open_start_recomputes_pool_from_final_remaining_players(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    popular = movie_factory(tmdb_id=400031, title="Popular", media_type="movie", adult=False, popularity=100.0)
    other = movie_factory(tmdb_id=400032, title="Other", media_type="movie", adult=False, popularity=10.0)
    await register_member(client)
    lobby = await create_lobby(client)
    assert set(_lobby_pool(test_database, lobby["uuid"])) == {popular, other}

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        await _set_entry(bob, popular, {"status": "seen"})
        await join_open_lobby(bob, lobby["uuid"])
        after_join = _lobby_pool(test_database, lobby["uuid"])
        assert popular not in after_join
        assert other in after_join
        await lobby_action(client, lobby["uuid"], "start")
        started = await lobby_state(client, lobby["uuid"])
        pool = _lobby_pool(test_database, lobby["uuid"])
        assert started["status"] == "playing"
        assert started["player_count"] == 1
        assert popular in pool
        assert started["current_movie"]["id"] == popular


async def test_open_idea_start_uses_open_switch_exclusions_and_fill(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    idea_movie = movie_factory(tmdb_id=400041, title="Idea Movie", media_type="movie", adult=False, popularity=1.0)
    seen_title = movie_factory(tmdb_id=400042, title="Seen Exact", media_type="movie", adult=False, popularity=2.0)
    liked, seen_movie, wanted, taste_close, popular_far, _other = await _register_member_with_entries(
        client, app, movie_factory
    )
    await _set_entry(client, seen_title, {"status": "seen"})
    lobby = await create_lobby(client)
    await client.put(
        f"/api/lobby/{lobby['uuid']}/ideas/",
        json={
            "ideas": [
                {"kind": "title", "value": "Idea Movie"},
                {"kind": "title", "value": "Seen Exact"},
            ]
        },
        headers=csrf_headers(current_csrf(client)),
    )

    started = await lobby_action(client, lobby["uuid"], "start")

    pool = _lobby_pool(test_database, lobby["uuid"])
    assert started["status"] == "playing"
    assert started["pool_strategy"] == "taste"
    assert pool[0] == idea_movie
    assert liked not in pool
    assert seen_movie not in pool
    assert seen_title not in pool
    assert wanted in pool
    assert taste_close in pool
    await lobby_action(client, lobby["uuid"], "end")

    off_lobby = await create_lobby(client, flags={"use_member_taste": False})
    await client.put(
        f"/api/lobby/{off_lobby['uuid']}/ideas/",
        json={"ideas": [{"kind": "title", "value": "Idea Movie"}]},
        headers=csrf_headers(current_csrf(client)),
    )
    off_started = await lobby_action(client, off_lobby["uuid"], "start")
    off_pool = _lobby_pool(test_database, off_lobby["uuid"])
    assert off_started["pool_strategy"] == "popular"
    assert off_pool[0] == idea_movie
    assert liked not in off_pool
    assert seen_movie not in off_pool
    assert wanted in off_pool
    assert popular_far in off_pool
    assert off_pool[1] == popular_far


async def test_open_guest_claim_conversion_rebuilds_ready_pool(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    popular = movie_factory(tmdb_id=400051, title="Popular", media_type="movie", adult=False, popularity=100.0)
    other = movie_factory(tmdb_id=400052, title="Other", media_type="movie", adult=False, popularity=10.0)
    await register_member(client)
    lobby = await create_lobby(client)
    assert set(_lobby_pool(test_database, lobby["uuid"])) == {popular, other}

    async with new_client(app) as bob:
        await register_member(bob, "bob")
        await _set_entry(bob, popular, {"status": "seen"})

    async with new_client(app) as guest:
        await create_guest(guest, "Riley")
        joined = await join_open_lobby(guest, lobby["uuid"])
        assert joined["player_count"] == 2
        assert popular in _lobby_pool(test_database, lobby["uuid"])
        login = await guest.post(
            "/api/auth/login",
            json={"identifier": "bob", "password": "correct horse"},
            headers=csrf_headers(current_csrf(guest)),
        )
        assert login.status_code == 200

    state = await lobby_state(client, lobby["uuid"])
    pool = _lobby_pool(test_database, lobby["uuid"])
    assert state["player_count"] == 2
    assert popular not in pool
    assert other in pool


async def test_open_guest_claim_merges_seen_log_before_ready_pool_rebuild(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    popular = movie_factory(tmdb_id=400061, title="Popular", media_type="movie", adult=False, popularity=100.0)
    other = movie_factory(tmdb_id=400062, title="Other", media_type="movie", adult=False, popularity=10.0)
    await register_member(client)
    lobby = await create_lobby(client)
    assert set(_lobby_pool(test_database, lobby["uuid"])) == {popular, other}

    async with new_client(app) as bob:
        await register_member(bob, "bob")

    async with new_client(app) as guest:
        await create_guest(guest, "Riley")
        joined = await join_open_lobby(guest, lobby["uuid"])
        assert joined["player_count"] == 2
        guest_lobby = await create_lobby(guest)
        started = await lobby_action(guest, guest_lobby["uuid"], "start")
        voted_movie = started["current_movie"]["id"]
        assert voted_movie in {popular, other}
        await lobby_action(
            guest,
            guest_lobby["uuid"],
            "vote",
            {"movie_id": voted_movie, "choice": "watched"},
        )
        assert voted_movie in _lobby_pool(test_database, lobby["uuid"])
        login = await guest.post(
            "/api/auth/login",
            json={"identifier": "bob", "password": "correct horse"},
            headers=csrf_headers(current_csrf(guest)),
        )
        assert login.status_code == 200
        entries = {entry["movie"]["id"]: entry for entry in (await guest.get("/api/me/list")).json()["entries"]}
        assert (entries[voted_movie]["status"], entries[voted_movie]["score"]) == ("seen", None)

    state = await lobby_state(client, lobby["uuid"])
    pool = _lobby_pool(test_database, lobby["uuid"])
    assert state["player_count"] == 2
    assert voted_movie not in pool
    assert ({popular, other} - {voted_movie}) <= set(pool)


async def test_open_personal_edit_does_not_rebuild_ready_pool_until_taste_toggle(
    client: AsyncClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    seen_movie = movie_factory(tmdb_id=400071, title="Seen Later", media_type="movie", adult=False, popularity=100.0)
    other = movie_factory(tmdb_id=400072, title="Other", media_type="movie", adult=False, popularity=10.0)
    await register_member(client)
    lobby = await create_lobby(client)
    assert lobby["pool_strategy"] == "popular"
    initial_pool = _lobby_pool(test_database, lobby["uuid"])
    assert set(initial_pool) == {seen_movie, other}
    assert (await lobby_state(client, lobby["uuid"]))["version"] == 0

    await _set_entry(client, seen_movie, {"status": "seen"})

    assert _lobby_pool(test_database, lobby["uuid"]) == initial_pool
    assert (await lobby_state(client, lobby["uuid"]))["version"] == 0

    unchanged = await client.post(
        f"/api/lobby/{lobby['uuid']}/taste/",
        json={"use_member_taste": True},
        headers=csrf_headers(current_csrf(client)),
    )
    assert unchanged.status_code == 200
    assert unchanged.json()["lobby"]["version"] == 0
    assert _lobby_pool(test_database, lobby["uuid"]) == initial_pool

    response = await client.post(
        f"/api/lobby/{lobby['uuid']}/taste/",
        json={"use_member_taste": False},
        headers=csrf_headers(current_csrf(client)),
    )
    assert response.status_code == 200
    state = response.json()["lobby"]
    pool = _lobby_pool(test_database, lobby["uuid"])
    assert state["version"] == 1
    assert seen_movie not in pool
    assert other in pool


async def test_open_start_recomputes_pool_after_ready_personal_edits(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    liked = movie_factory(tmdb_id=400081, title="Liked Later", media_type="movie", adult=False, popularity=1.0)
    seen_movie = movie_factory(tmdb_id=400082, title="Seen Later", media_type="movie", adult=False, popularity=100.0)
    taste_close = movie_factory(tmdb_id=400083, title="Taste Close", media_type="movie", adult=False, popularity=2.0)
    await register_member(client)
    await _seed_embeddings(
        app,
        [
            (liked, _vector(1.0, 0.0)),
            (taste_close, _vector(0.9, 0.1)),
            (seen_movie, _vector(0.0, 1.0)),
        ],
    )
    lobby = await create_lobby(client)
    assert lobby["pool_strategy"] == "popular"
    initial_pool = _lobby_pool(test_database, lobby["uuid"])
    assert set(initial_pool) == {liked, seen_movie, taste_close}
    assert (await lobby_state(client, lobby["uuid"]))["version"] == 0

    await _set_entry(client, liked, {"status": "watched", "score": 8})
    await _set_entry(client, seen_movie, {"status": "seen"})

    assert _lobby_pool(test_database, lobby["uuid"]) == initial_pool
    assert (await lobby_state(client, lobby["uuid"]))["version"] == 0

    started = await lobby_action(client, lobby["uuid"], "start")
    pool = _lobby_pool(test_database, lobby["uuid"])

    assert started["status"] == "playing"
    assert started["pool_strategy"] == "taste"
    assert liked not in pool
    assert seen_movie not in pool
    assert taste_close in pool
    assert started["current_movie"]["id"] == taste_close
