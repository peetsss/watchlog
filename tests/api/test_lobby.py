import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.api.deps import get_prefetch_finalists
from app.core.config import Settings
from app.models.embedding import MovieEmbedding
from app.services.embeddings import EMBED_DIMENSIONS
from tests.api.helpers import (
    add_film,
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


def insert_movies(movie_factory: Callable[..., int], count: int) -> None:
    for index in range(count):
        movie_factory(tmdb_id=100000 + index, title=f"Movie {index}")


async def play_to_final_round(clients: list[AsyncClient], lobby_id: str) -> dict:
    lobby = await lobby_state(clients[0], lobby_id)
    while lobby["status"] == "playing":
        current = lobby["current_movie"]["id"]
        for client in clients:
            lobby = await lobby_action(client, lobby_id, "vote", {"movie_id": current, "choice": "interested"})
        lobby = await lobby_action(clients[0], lobby_id, "next-round")
    return lobby


async def seed_taste_signal(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> dict:
    liked = movie_factory(tmdb_id=510, title="Liked", media_type="movie", adult=False)
    candidate = movie_factory(tmdb_id=511, title="Candidate", media_type="movie", adult=False)
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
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
    async with app.state.sessionmaker() as session:
        session.add_all(
            [
                MovieEmbedding(
                    movie_id=liked,
                    model=app.state.settings.embedding_model,
                    model_digest=app.state.settings.embedding_model_digest,
                    dimensions=EMBED_DIMENSIONS,
                    source_digest="test",
                    embedding=[1.0] + [0.0] * (EMBED_DIMENSIONS - 1),
                ),
                MovieEmbedding(
                    movie_id=candidate,
                    model=app.state.settings.embedding_model,
                    model_digest=app.state.settings.embedding_model_digest,
                    dimensions=EMBED_DIMENSIONS,
                    source_digest="test",
                    embedding=[0.9, 0.1] + [0.0] * (EMBED_DIMENSIONS - 2),
                ),
            ]
        )
        await session.commit()
    return group


async def test_active_is_null(client: AsyncClient) -> None:
    await register_member(client)
    response = await client.get("/api/lobby/active/")

    assert response.status_code == 200
    assert response.json() == {"active": None}


async def test_inactive_member_lobby_session_is_revoked(
    client: AsyncClient,
    test_database: Settings,
) -> None:
    await register_member(client)
    await create_lobby(client)
    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        connection.execute("UPDATE users SET is_active = false WHERE username = 'alice'")

    response = await client.get("/api/lobby/active/")

    assert response.status_code == 401
    session = await client.get("/api/auth/session")
    assert session.json()["mode"] == "anonymous"


async def test_guest_can_host_play_and_claim_an_open_lobby(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    insert_movies(movie_factory, 3)
    guest = await create_guest(client, "Riley")
    assert guest["is_guest"] is True
    assert (await client.get("/api/me")).status_code == 401

    lobby = await create_lobby(client)
    assert lobby["players"][0]["is_guest"] is True
    assert lobby["players"][0]["name"] == "Riley"

    ready = await lobby_action(client, lobby["uuid"], "ready")
    assert ready["status"] == "ready"
    playing = await lobby_action(client, lobby["uuid"], "start")
    assert playing["status"] == "playing"
    published: list[object] = []

    async def fake_publish(event: object) -> None:
        published.append(event)

    monkeypatch.setattr(app.state.hub, "publish", fake_publish)
    await register_member(client)
    claimed = await lobby_state(client, lobby["uuid"])

    assert claimed["viewer_id"] == lobby["viewer_id"]
    assert claimed["players"][0]["name"] == "alice"
    assert claimed["players"][0]["is_guest"] is False
    assert claimed["players"][0]["is_host"] is True
    assert any(getattr(event, "reason", None) == "guest_claim" for event in published)


async def test_guest_claim_merges_into_an_existing_member_seat(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    insert_movies(movie_factory, 2)
    await create_guest(client, "Riley")
    lobby = await create_lobby(client)

    async with new_client(app) as alice:
        await register_member(alice, "alice")
        await join_open_lobby(alice, lobby["uuid"])
        await lobby_action(alice, lobby["uuid"], "ready")

        await lobby_action(client, lobby["uuid"], "ready")
        lobby = await lobby_action(client, lobby["uuid"], "start")
        current = lobby["current_movie"]["id"]
        await lobby_action(client, lobby["uuid"], "vote", {"movie_id": current, "choice": "interested"})
        before = await lobby_state(alice, lobby["uuid"])
        assert before["player_count"] == 2
        published = []

        async def fake_publish(event: object) -> None:
            published.append(event)

        monkeypatch.setattr(app.state.hub, "publish", fake_publish)
        response = await client.post(
            "/api/auth/login",
            json={"identifier": "alice", "password": "correct horse"},
            headers=csrf_headers(current_csrf(client)),
        )
        assert response.status_code == 200

        merged = await lobby_state(alice, lobby["uuid"])
        after = await lobby_state(client, lobby["uuid"])

    assert merged["player_count"] == 1
    assert merged["viewer_is_host"] is True
    assert merged["revealed"] is True
    assert merged["vote_tally"]["interested"] == 1
    assert after["version"] > before["version"]
    assert any(getattr(event, "reason", None) == "guest_claim" for event in published)


async def test_guest_claim_preserves_votes_and_picks(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 3)
    guest = await create_guest(client, "Riley")
    assert guest["is_guest"] is True

    lobby = await create_lobby(client)
    await lobby_action(client, lobby["uuid"], "ready")
    lobby = await lobby_action(client, lobby["uuid"], "start")

    while lobby["status"] == "playing":
        current = lobby["current_movie"]["id"]
        lobby = await lobby_action(
            client,
            lobby["uuid"],
            "vote",
            {"movie_id": current, "choice": "interested"},
        )
        lobby = await lobby_action(client, lobby["uuid"], "next-round")

    assert lobby["status"] == "final_round"
    target = lobby["finalists"][0]["movie"]["id"]
    picked = await lobby_action(client, lobby["uuid"], "pick", {"movie_ids": [target]})
    assert picked["picks_revealed"] is True

    await register_member(client)
    claimed = await lobby_state(client, lobby["uuid"])

    assert claimed["status"] == "final_round"
    assert claimed["viewer_is_host"] is True
    assert claimed["viewer_picks"] == [target]
    assert claimed["picks_revealed"] is True
    assert [item["movie"]["id"] for item in claimed["finalists"]] == [
        item["movie"]["id"] for item in lobby["finalists"]
    ]

    finished = await lobby_action(client, lobby["uuid"], "finalize")
    assert [item["movie"]["id"] for item in finished["winners"]] == [target]
    assert finished["winners"][0]["pick_count"] == 1


async def test_guest_can_join_an_open_lobby(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 2)
    await register_member(client)
    lobby = await create_lobby(client)

    async with new_client(app) as guest_client:
        await create_guest(guest_client, "Riley")
        preview = await guest_client.get(f"/api/lobby/{lobby['uuid']}/preview/")
        assert preview.status_code == 200
        assert preview.json()["preview"]["is_participant"] is False
        assert preview.json()["preview"]["can_join"] is True

        joined = await join_open_lobby(guest_client, lobby["uuid"])
        assert joined["player_count"] == 2
        assert any(player["is_guest"] for player in joined["players"])


async def test_create_state_and_etag(client: AsyncClient, movie_factory: Callable[..., int]) -> None:
    await register_member(client)
    insert_movies(movie_factory, 3)

    lobby = await create_lobby(client)

    assert lobby["type"] == "open"
    assert lobby["status"] == "ready"
    assert lobby["version"] == 0
    assert lobby["player_count"] == 1
    assert lobby["pool_size"] == 3
    assert lobby["viewer_id"] == lobby["host_id"]
    assert lobby["players"][0]["name"] == "alice"
    assert lobby["players"][0]["is_host"] is True
    assert lobby["capabilities"]["can_start"] is True

    state = await client.get(f"/api/lobby/{lobby['uuid']}/")
    assert state.headers["ETag"] == '"v0"'

    unchanged = await client.get(
        f"/api/lobby/{lobby['uuid']}/",
        headers={"If-None-Match": '"v0"'},
    )
    assert unchanged.status_code == 304

    ready = await lobby_action(client, lobby["uuid"], "ready")
    assert ready["version"] == 1
    changed = await client.get(f"/api/lobby/{lobby['uuid']}/")
    assert changed.headers["ETag"] == '"v1"'

    active = await client.get("/api/lobby/active/")
    assert active.json()["active"]["uuid"] == lobby["uuid"]


async def test_create_rejects_malformed_and_unknown_groups(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    insert_movies(movie_factory, 1)
    headers = csrf_headers(current_csrf(client))

    malformed = await client.post("/api/lobby/", json={"group_uuid": "not-a-uuid"}, headers=headers)
    assert malformed.status_code == 400
    assert malformed.json()["error"]["code"] == "invalid_action"

    unknown = await client.post("/api/lobby/", json={"group_uuid": str(uuid4())}, headers=headers)
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "not_found"


async def test_ready_unready_and_start(client: AsyncClient, movie_factory: Callable[..., int]) -> None:
    await register_member(client)
    insert_movies(movie_factory, 2)
    lobby = await create_lobby(client)

    ready = await lobby_action(client, lobby["uuid"], "ready")
    assert ready["viewer_ready"] is True
    assert ready["version"] == 1

    unready = await lobby_action(client, lobby["uuid"], "unready")
    assert unready["viewer_ready"] is False
    assert unready["version"] == 2

    await lobby_action(client, lobby["uuid"], "ready")
    started = await lobby_action(client, lobby["uuid"], "start")

    assert started["status"] == "playing"
    assert started["current_movie"] is not None
    assert started["viewer_is_host"] is True
    assert started["capabilities"]["can_advance"] is True


async def test_non_host_cannot_start(client: AsyncClient, app: FastAPI, movie_factory: Callable[..., int]) -> None:
    await register_member(client)
    insert_movies(movie_factory, 2)
    lobby = await create_lobby(client)

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_open_lobby(bob_client, lobby["uuid"])

        response = await bob_client.post(
            f"/api/lobby/{lobby['uuid']}/start/",
            json={},
            headers=csrf_headers(current_csrf(bob_client)),
        )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "not_host"
    assert "user:" not in response.text
    assert lobby["uuid"] not in response.text


async def test_join_preview_and_join(client: AsyncClient, app: FastAPI, movie_factory: Callable[..., int]) -> None:
    await register_member(client)
    insert_movies(movie_factory, 2)
    lobby = await create_lobby(client)

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")

        preview = await bob_client.get(f"/api/lobby/{lobby['uuid']}/preview/")
        assert preview.status_code == 200
        assert preview.json()["preview"]["can_join"] is True
        assert preview.json()["preview"]["is_participant"] is False

        joined = await join_open_lobby(bob_client, lobby["uuid"])
        assert joined["player_count"] == 2

        again = await join_open_lobby(bob_client, lobby["uuid"])
        assert again["player_count"] == 2
        assert again["version"] == joined["version"]

        member_preview = await bob_client.get(f"/api/lobby/{lobby['uuid']}/preview/")
        assert member_preview.json()["preview"]["is_participant"] is True
        assert member_preview.json()["preview"]["can_join"] is False


async def test_host_start_removes_unready_members(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    insert_movies(movie_factory, 2)
    lobby = await create_lobby(client)

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_open_lobby(bob_client, lobby["uuid"])

        await lobby_action(client, lobby["uuid"], "ready")
        started = await lobby_action(client, lobby["uuid"], "start")

        assert started["player_count"] == 1
        assert (await bob_client.get(f"/api/lobby/{lobby['uuid']}/")).status_code == 403


async def test_vote_reveal_and_next_round(client: AsyncClient, movie_factory: Callable[..., int]) -> None:
    await register_member(client)
    insert_movies(movie_factory, 3)
    lobby = await create_lobby(client)
    await lobby_action(client, lobby["uuid"], "ready")
    started = await lobby_action(client, lobby["uuid"], "start")
    current = started["current_movie"]["id"]

    invalid = await client.post(
        f"/api/lobby/{lobby['uuid']}/vote/",
        json={"movie_id": current, "choice": "maybe"},
        headers=csrf_headers(current_csrf(client)),
    )
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "invalid_choice"

    revealed = await lobby_action(
        client,
        lobby["uuid"],
        "vote",
        {"movie_id": current, "choice": "interested"},
    )
    assert revealed["revealed"] is True
    assert revealed["shortlisted"] is True
    assert revealed["vote_tally"] == {"interested": 1, "watched": 0, "not_interested": 0, "total": 1}
    assert revealed["ballot"][0]["name"] == "alice"
    assert revealed["finalists"][0]["movie"]["id"] == current

    again = await client.post(
        f"/api/lobby/{lobby['uuid']}/vote/",
        json={"movie_id": current, "choice": "watched"},
        headers=csrf_headers(current_csrf(client)),
    )
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "invalid_state"

    next_round = await lobby_action(client, lobby["uuid"], "next-round")
    assert next_round["revealed"] is False
    assert next_round["shortlisted"] is False
    assert next_round["pool_index"] == 1
    assert next_round["round_number"] == 2

    advanced = await lobby_action(client, lobby["uuid"], "advance")
    assert advanced["pool_index"] == 2
    assert advanced["status"] == "playing"


async def test_lobby_movie_refs_carry_media_type(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    movie_factory(tmdb_id=424242, title="Shared Series", media_type="series")
    await register_member(client)
    lobby = await create_lobby(client)
    await lobby_action(client, lobby["uuid"], "ready")
    started = await lobby_action(client, lobby["uuid"], "start")

    assert started["current_movie"]["media_type"] == "series"

    current = started["current_movie"]["id"]
    await lobby_action(
        client,
        lobby["uuid"],
        "vote",
        {"movie_id": current, "choice": "interested"},
    )
    final = await lobby_action(client, lobby["uuid"], "next-round")
    assert final["finalists"][0]["movie"]["media_type"] == "series"

    target = final["finalists"][0]["movie"]["id"]
    await lobby_action(client, lobby["uuid"], "pick", {"movie_ids": [target]})
    finished = await lobby_action(client, lobby["uuid"], "finalize")

    assert finished["winners"][0]["movie"]["media_type"] == "series"


async def test_final_round_and_finalize(client: AsyncClient, movie_factory: Callable[..., int]) -> None:
    await register_member(client)
    insert_movies(movie_factory, 10)
    lobby = await create_lobby(client)
    await lobby_action(client, lobby["uuid"], "ready")
    lobby = await lobby_action(client, lobby["uuid"], "start")

    while lobby["status"] == "playing":
        current = lobby["current_movie"]["id"]
        lobby = await lobby_action(
            client,
            lobby["uuid"],
            "vote",
            {"movie_id": current, "choice": "interested"},
        )
        assert lobby["revealed"] is True
        lobby = await lobby_action(client, lobby["uuid"], "next-round")

    assert lobby["status"] == "final_round"
    assert len(lobby["finalists"]) == 10
    assert lobby["picks_revealed"] is False
    assert lobby["viewer_picks"] == []
    assert lobby["submitted_count"] == 0
    assert lobby["finalists"][0]["pick_count"] is None

    target = lobby["finalists"][0]["movie"]["id"]
    lobby = await lobby_action(client, lobby["uuid"], "pick", {"movie_ids": [target]})
    assert lobby["picks_revealed"] is True
    assert lobby["viewer_picks"] == [target]
    assert lobby["submitted_count"] == 1
    assert lobby["finalists"][0]["viewer_picked"] is True
    assert lobby["finalists"][0]["pick_count"] == 1

    finished = await lobby_action(client, lobby["uuid"], "finalize")
    assert finished["status"] == "finished"
    assert [item["movie"]["id"] for item in finished["winners"]] == [target]
    assert finished["winners"][0]["pick_count"] == 1
    assert finished["winners"][0]["watch"] is None
    assert finished["capabilities"]["can_restart"] is True


async def test_split_final_round_finishes_without_winners(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    insert_movies(movie_factory, 3)
    lobby = await create_lobby(client)

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_open_lobby(bob_client, lobby["uuid"])
        await lobby_action(client, lobby["uuid"], "ready")
        await lobby_action(bob_client, lobby["uuid"], "ready")
        lobby = await lobby_action(client, lobby["uuid"], "start")

        while lobby["status"] == "playing":
            current = lobby["current_movie"]["id"]
            await lobby_action(
                client,
                lobby["uuid"],
                "vote",
                {"movie_id": current, "choice": "interested"},
            )
            lobby = await lobby_action(
                bob_client,
                lobby["uuid"],
                "vote",
                {"movie_id": current, "choice": "interested"},
            )
            lobby = await lobby_action(client, lobby["uuid"], "next-round")

        assert lobby["status"] == "final_round"
        first, second = lobby["finalists"][0]["movie"]["id"], lobby["finalists"][1]["movie"]["id"]

        await lobby_action(client, lobby["uuid"], "pick", {"movie_ids": [first]})
        lobby = await lobby_action(bob_client, lobby["uuid"], "pick", {"movie_ids": [second]})

        assert lobby["picks_revealed"] is True
        assert lobby["viewer_picks"] == [second]

        finished = await lobby_action(client, lobby["uuid"], "finalize")
        assert finished["status"] == "finished"
        assert finished["winners"] == []
        assert finished["picks_revealed"] is True
        assert finished["viewer_picks"] == [first]
        counts = {item["movie"]["id"]: item["pick_count"] for item in finished["finalists"]}
        assert counts[first] == 1
        assert counts[second] == 1


async def test_multi_pick_ballot_locks_reveals_and_reports_counts(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 4)
    await register_member(client)
    lobby = await create_lobby(client)

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_open_lobby(bob_client, lobby["uuid"])
        await lobby_action(client, lobby["uuid"], "ready")
        await lobby_action(bob_client, lobby["uuid"], "ready")
        lobby = await lobby_action(client, lobby["uuid"], "start")
        lobby = await play_to_final_round([client, bob_client], lobby["uuid"])

        assert lobby["status"] == "final_round"
        finalist_ids = [item["movie"]["id"] for item in lobby["finalists"]]
        assert len(finalist_ids) >= 3
        first, second, third = finalist_ids[:3]
        missing_id = max(finalist_ids) + 1_000_000
        assert lobby["viewer_picks"] == []
        assert lobby["submitted_count"] == 0
        assert lobby["picks_revealed"] is False
        assert all(item["pick_count"] is None for item in lobby["finalists"])
        assert all(item["viewer_picked"] is False for item in lobby["finalists"])

        for invalid_payload in (
            {"movie_ids": []},
            {"movie_ids": [missing_id]},
            {"movie_ids": "bad"},
            {"movie_id": first},
        ):
            rejected = await client.post(
                f"/api/lobby/{lobby['uuid']}/pick/",
                json=invalid_payload,
                headers=csrf_headers(current_csrf(client)),
            )
            assert rejected.status_code == 400
            assert rejected.json()["error"]["code"] == "invalid_choice"

        picked = await lobby_action(client, lobby["uuid"], "pick", {"movie_ids": [first, first, second]})
        assert picked["viewer_picks"] == [first, second]
        assert picked["submitted_count"] == 1
        assert picked["picks_revealed"] is False
        assert all(item["pick_count"] is None for item in picked["finalists"])
        by_id = {item["movie"]["id"]: item for item in picked["finalists"]}
        assert by_id[first]["viewer_picked"] is True
        assert by_id[second]["viewer_picked"] is True
        assert by_id[third]["viewer_picked"] is False
        locked_version = picked["version"]

        repeated = await lobby_action(client, lobby["uuid"], "pick", {"movie_ids": [third]})
        assert repeated["version"] == locked_version
        assert repeated["viewer_picks"] == [first, second]
        assert repeated["submitted_count"] == 1

        rejected_repeat = await client.post(
            f"/api/lobby/{lobby['uuid']}/pick/",
            json={"movie_ids": [missing_id]},
            headers=csrf_headers(current_csrf(client)),
        )
        assert rejected_repeat.status_code == 400
        assert rejected_repeat.json()["error"]["code"] == "invalid_choice"

        revealed = await lobby_action(bob_client, lobby["uuid"], "pick", {"movie_ids": [second, third]})
        assert revealed["picks_revealed"] is True
        assert revealed["submitted_count"] == 2
        assert revealed["viewer_picks"] == [second, third]
        counts = {item["movie"]["id"]: item["pick_count"] for item in revealed["finalists"]}
        assert counts[first] == 1
        assert counts[second] == 2
        assert counts[third] == 1
        by_id = {item["movie"]["id"]: item for item in revealed["finalists"]}
        assert by_id[first]["viewer_picked"] is False
        assert by_id[second]["viewer_picked"] is True
        assert by_id[third]["viewer_picked"] is True
        revealed_version = revealed["version"]

        repeated_after_reveal = await lobby_action(bob_client, lobby["uuid"], "pick", {"movie_ids": [first]})
        assert repeated_after_reveal["version"] == revealed_version
        assert repeated_after_reveal["viewer_picks"] == [second, third]
        assert {item["movie"]["id"]: item["pick_count"] for item in repeated_after_reveal["finalists"]} == counts

        finished = await lobby_action(client, lobby["uuid"], "finalize")
        assert finished["status"] == "finished"
        assert [item["movie"]["id"] for item in finished["winners"]] == [second]
        assert finished["winners"][0]["pick_count"] == 2
        assert finished["winners"][0]["watch"] is None
        assert finished["viewer_picks"] == [first, second]


async def test_host_early_finalize_uses_only_submitted_pick_sets(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 3)
    await register_member(client)
    lobby = await create_lobby(client)

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_open_lobby(bob_client, lobby["uuid"])
        await lobby_action(client, lobby["uuid"], "ready")
        await lobby_action(bob_client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "start")
        lobby = await play_to_final_round([client, bob_client], lobby["uuid"])

    first, second, third = (item["movie"]["id"] for item in lobby["finalists"][:3])
    picked = await lobby_action(client, lobby["uuid"], "pick", {"movie_ids": [first, second]})
    assert picked["picks_revealed"] is False
    assert picked["submitted_count"] == 1
    assert picked["capabilities"]["can_finalize"] is True

    finished = await lobby_action(client, lobby["uuid"], "finalize")
    assert finished["status"] == "finished"
    assert finished["picks_revealed"] is True
    assert [item["movie"]["id"] for item in finished["winners"]] == [first, second]
    assert [item["pick_count"] for item in finished["winners"]] == [1, 1]
    assert finished["viewer_picks"] == [first, second]
    counts = {item["movie"]["id"]: item["pick_count"] for item in finished["finalists"]}
    assert counts[first] == 1
    assert counts[second] == 1
    assert counts[third] == 0


async def test_host_early_finalize_with_no_picks_finishes_without_winner(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 2)
    await register_member(client)
    lobby = await create_lobby(client)

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_open_lobby(bob_client, lobby["uuid"])
        await lobby_action(client, lobby["uuid"], "ready")
        await lobby_action(bob_client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "start")
        lobby = await play_to_final_round([client, bob_client], lobby["uuid"])

    assert lobby["status"] == "final_round"
    finished = await lobby_action(client, lobby["uuid"], "finalize")
    assert finished["status"] == "finished"
    assert finished["winners"] == []
    assert finished["picks_revealed"] is True
    assert finished["viewer_picks"] == []
    assert all(item["pick_count"] == 0 for item in finished["finalists"])


async def test_open_lobby_reports_multiple_unanimous_winners_with_watch(
    client: AsyncClient,
    movie_factory: Callable[..., int],
    test_database: Settings,
) -> None:
    insert_movies(movie_factory, 4)
    await register_member(client)
    lobby = await create_lobby(client)
    await lobby_action(client, lobby["uuid"], "ready")
    await lobby_action(client, lobby["uuid"], "start")
    lobby = await play_to_final_round([client], lobby["uuid"])
    finalist_ids = [item["movie"]["id"] for item in lobby["finalists"]]
    assert len(finalist_ids) >= 3
    first, third = finalist_ids[0], finalist_ids[2]
    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        connection.execute(
            """
            INSERT INTO movie_watch_regions (movie_id, region, tmdb_link, fetched_at, offer_count)
            VALUES (%s, 'PL', %s, %s, 0)
            """,
            (first, "https://example.test/watch", datetime.now(UTC)),
        )

    picked = await lobby_action(client, lobby["uuid"], "pick", {"movie_ids": [third, first]})
    assert picked["picks_revealed"] is True
    assert picked["viewer_picks"] == [first, third]

    finished = await lobby_action(client, lobby["uuid"], "finalize")
    assert finished["status"] == "finished"
    assert [item["movie"]["id"] for item in finished["winners"]] == [first, third]
    assert [item["pick_count"] for item in finished["winners"]] == [1, 1]
    assert finished["winners"][0]["watch"]["region"] == "PL"
    assert finished["winners"][0]["watch"]["link"] == "https://example.test/watch"
    assert finished["winners"][0]["watch"]["stale"] is False
    assert finished["winners"][1]["watch"] is None
    assert finished["capabilities"]["can_restart"] is True
    assert finished["capabilities"]["can_finalize"] is False


async def test_guest_claim_merges_pick_sets_with_duplicates_dropped(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 3)
    await create_guest(client, "Riley")
    lobby = await create_lobby(client)

    async with new_client(app) as alice:
        await register_member(alice, "alice")
        await join_open_lobby(alice, lobby["uuid"])
        await lobby_action(client, lobby["uuid"], "ready")
        await lobby_action(alice, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "start")
        lobby = await play_to_final_round([client, alice], lobby["uuid"])

        first, second, third = (item["movie"]["id"] for item in lobby["finalists"][:3])
        await lobby_action(client, lobby["uuid"], "pick", {"movie_ids": [first, second]})
        await lobby_action(alice, lobby["uuid"], "pick", {"movie_ids": [second, third]})
        login = await client.post(
            "/api/auth/login",
            json={"identifier": "alice", "password": "correct horse"},
            headers=csrf_headers(current_csrf(client)),
        )
        assert login.status_code == 200
        claimed = await lobby_state(client, lobby["uuid"])

    assert claimed["player_count"] == 1
    assert claimed["viewer_is_host"] is True
    assert claimed["viewer_picks"] == [first, second, third]
    assert claimed["submitted_count"] == 1
    counts = {item["movie"]["id"]: item["pick_count"] for item in claimed["finalists"]}
    assert counts[first] == 1
    assert counts[second] == 1
    assert counts[third] == 1


async def test_final_round_transition_calls_the_injected_prefetch(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    insert_movies(movie_factory, 1)
    lobby = await create_lobby(client)
    await lobby_action(client, lobby["uuid"], "ready")
    started = await lobby_action(client, lobby["uuid"], "start")
    calls: list[UUID] = []
    app.dependency_overrides[get_prefetch_finalists] = lambda: calls.append
    try:
        current = started["current_movie"]["id"]
        await lobby_action(client, lobby["uuid"], "vote", {"movie_id": current, "choice": "interested"})
        final = await lobby_action(client, lobby["uuid"], "next-round")
    finally:
        app.dependency_overrides.pop(get_prefetch_finalists, None)

    assert final["status"] == "final_round"
    assert calls == [UUID(lobby["uuid"])]


async def test_leave_and_host_leave(client: AsyncClient, app: FastAPI, movie_factory: Callable[..., int]) -> None:
    await register_member(client)
    insert_movies(movie_factory, 2)
    lobby = await create_lobby(client)

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_open_lobby(bob_client, lobby["uuid"])

        left = await bob_client.post(
            f"/api/lobby/{lobby['uuid']}/leave/",
            json={},
            headers=csrf_headers(current_csrf(bob_client)),
        )
        assert left.status_code == 204
        assert (await bob_client.get(f"/api/lobby/{lobby['uuid']}/")).status_code == 403

        host_leave = await client.post(
            f"/api/lobby/{lobby['uuid']}/leave/",
            json={},
            headers=csrf_headers(current_csrf(client)),
        )
        assert host_leave.status_code == 403


async def test_end_and_restart(client: AsyncClient, movie_factory: Callable[..., int]) -> None:
    await register_member(client)
    insert_movies(movie_factory, 2)
    lobby = await create_lobby(client)

    ended = await lobby_action(client, lobby["uuid"], "end")
    assert ended["status"] == "finished"

    restarted = await client.post(
        f"/api/lobby/{lobby['uuid']}/restart/",
        json={},
        headers=csrf_headers(current_csrf(client)),
    )
    assert restarted.status_code == 201
    body = restarted.json()
    assert body["previous_uuid"] == lobby["uuid"]
    assert body["lobby"]["uuid"] != lobby["uuid"]
    assert body["lobby"]["status"] == "ready"

    active = await client.get("/api/lobby/active/")
    assert active.json()["active"]["uuid"] == body["lobby"]["uuid"]


async def test_group_lobby_skips_inactive_members(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_group(bob_client, group["id"])

    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        connection.execute("UPDATE users SET is_active = false WHERE username = 'bob'")

    lobby = await create_group_lobby(client, group["id"])

    assert lobby["type"] == "group"
    assert lobby["viewer_is_host"] is True
    assert lobby["player_count"] == 1
    assert [player["name"] for player in lobby["players"]] == ["alice"]


async def test_group_lobby_pool_keeps_up_next_and_excludes_watched(
    client: AsyncClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    up_next = movie_factory(tmdb_id=501, title="Up next", media_type="movie", adult=False)
    movie_factory(tmdb_id=502, title="Adult", media_type="movie", adult=True)
    watched = movie_factory(tmdb_id=503, title="Watched", media_type="movie", adult=False)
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

    assert lobby["pool_strategy"] == "popular"
    assert lobby["pool_size"] == 1
    started = await lobby_action(client, lobby["uuid"], "start")
    assert started["current_movie"]["id"] == up_next


async def test_group_lobby_pool_excludes_group_film_scored_by_a_member(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_group(bob_client, group["id"])
    scored = movie_factory(tmdb_id=504, title="Scored up next", media_type="movie", adult=False)
    unscored = movie_factory(tmdb_id=505, title="Unscored up next", media_type="movie", adult=False)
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

    assert lobby["pool_strategy"] == "popular"
    assert lobby["pool_size"] == 1
    started = await lobby_action(client, lobby["uuid"], "start")
    assert started["current_movie"]["id"] == unscored


async def test_group_lobby_falls_back_to_popular_without_taste_signals(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 3)
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    lobby = await create_group_lobby(client, group["id"])

    assert lobby["pool_strategy"] == "popular"
    assert lobby["pool_size"] == 3


async def test_group_lobby_resolves_a_taste_pool(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    group = await seed_taste_signal(client, app, test_database, movie_factory)

    lobby = await create_group_lobby(client, group["id"])

    assert lobby["pool_strategy"] == "taste"
    assert lobby["pool_size"] == 1


async def test_group_lobby_restarts_a_taste_pool(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    group = await seed_taste_signal(client, app, test_database, movie_factory)
    lobby = await create_group_lobby(client, group["id"])
    await lobby_action(client, lobby["uuid"], "end")

    response = await client.post(
        f"/api/lobby/{lobby['uuid']}/restart/",
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 201
    restarted = response.json()["lobby"]
    assert restarted["pool_strategy"] == "taste"
    assert restarted["pool_size"] == 1


async def test_open_lobby_uses_a_diverse_popular_pool(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 3)
    await register_member(client)

    lobby = await create_lobby(client)

    assert lobby["pool_strategy"] == "popular"
    assert lobby["pool_size"] == 3


async def test_group_lobby_restart_skips_inactive_members(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 2)
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_group(bob_client, group["id"])

    lobby = await create_group_lobby(client, group["id"])
    await lobby_action(client, lobby["uuid"], "end")
    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        connection.execute("UPDATE users SET is_active = false WHERE username = 'bob'")

    response = await client.post(
        f"/api/lobby/{lobby['uuid']}/restart/",
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 201
    restarted = response.json()["lobby"]
    assert restarted["player_count"] == 1
    assert [player["name"] for player in restarted["players"]] == ["alice"]


async def test_deactivated_member_keeps_an_existing_seat(
    client: AsyncClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 2)
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_group(bob_client, group["id"])

    lobby = await create_group_lobby(client, group["id"])
    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        connection.execute("UPDATE users SET is_active = false WHERE username = 'bob'")

    state = await lobby_state(client, lobby["uuid"])

    assert state["player_count"] == 2
    assert {player["name"] for player in state["players"]} == {"alice", "bob"}


async def test_group_lobby_and_privacy(client: AsyncClient, app: FastAPI) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_group(bob_client, group["id"])

        lobby = await create_group_lobby(client, group["id"])
        assert lobby["type"] == "group"
        assert lobby["group_uuid"] == group["id"]
        assert lobby["player_count"] == 2

        duplicate = await client.post(
            "/api/lobby/",
            json={"group_uuid": group["id"]},
            headers=csrf_headers(current_csrf(client)),
        )
        assert duplicate.status_code == 409
        assert duplicate.json()["error"]["code"] == "already_active"

    async with new_client(app) as carol_client:
        await register_member(carol_client, "carol")

        preview = await carol_client.get(f"/api/lobby/{lobby['uuid']}/preview/")
        assert preview.status_code == 403
        assert preview.json()["error"]["code"] == "not_a_member"

        join = await carol_client.post(
            f"/api/lobby/{lobby['uuid']}/join/",
            headers=csrf_headers(current_csrf(carol_client)),
        )
        assert join.status_code == 409
        assert join.json()["error"]["code"] == "not_joinable"

        group_denied = await carol_client.post(
            f"/api/groups/{group['id']}/lobbies",
            headers=csrf_headers(current_csrf(carol_client)),
        )
        assert group_denied.status_code == 403


async def test_group_member_can_rejoin_while_waiting(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    insert_movies(movie_factory, 2)
    group = await create_group(client, "Friday Film Club")

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_group(bob_client, group["id"])
        lobby = await create_group_lobby(client, group["id"])

        left = await bob_client.post(
            f"/api/lobby/{lobby['uuid']}/leave/",
            json={},
            headers=csrf_headers(current_csrf(bob_client)),
        )
        assert left.status_code == 204

        detail = await bob_client.get(f"/api/groups/{group['id']}")
        active = detail.json()["active_lobby"]
        assert active["can_join"] is True
        assert active["is_participant"] is False
        assert active["is_group_member"] is True

        rejoined = await bob_client.post(
            f"/api/lobby/{lobby['uuid']}/join/",
            headers=csrf_headers(current_csrf(bob_client)),
        )
        assert rejoined.status_code == 200
        assert rejoined.json()["lobby"]["player_count"] == 2

        await lobby_action(client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "start")

        denied = await bob_client.post(
            f"/api/lobby/{lobby['uuid']}/join/",
            headers=csrf_headers(current_csrf(bob_client)),
        )
        assert denied.status_code == 409
        assert denied.json()["error"]["code"] == "not_joinable"


async def test_group_lobby_winner_is_added_to_the_watchlist(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    movie_factory(tmdb_id=100001, title="Winner")
    lobby = await create_group_lobby(client, group["id"])

    await lobby_action(client, lobby["uuid"], "ready")
    started = await lobby_action(client, lobby["uuid"], "start")
    current = started["current_movie"]["id"]
    await lobby_action(client, lobby["uuid"], "vote", {"movie_id": current, "choice": "interested"})
    final = await lobby_action(client, lobby["uuid"], "next-round")
    assert final["status"] == "final_round"

    target = final["finalists"][0]["movie"]["id"]
    await lobby_action(client, lobby["uuid"], "pick", {"movie_ids": [target]})
    finished = await lobby_action(client, lobby["uuid"], "finalize")
    assert finished["status"] == "finished"

    watchlist = await client.get(f"/api/groups/{group['id']}/watchlist")

    assert watchlist.status_code == 200
    films = watchlist.json()["films"]
    assert len(films) == 1
    assert films[0]["movie"]["id"] == target
    assert films[0]["source"] == "movie_night"
    assert films[0]["added_by"] is None


async def test_group_lobby_adds_every_winner_to_the_watchlist_and_is_idempotent(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    movies = [movie_factory(tmdb_id=940000 + index, title=f"Finalist {index}") for index in range(3)]
    await add_film(client, group["id"], 940000)
    lobby = await create_group_lobby(client, group["id"])
    await lobby_action(client, lobby["uuid"], "ready")
    await lobby_action(client, lobby["uuid"], "start")
    lobby = await play_to_final_round([client], lobby["uuid"])
    finalist_ids = [item["movie"]["id"] for item in lobby["finalists"]]
    assert set(finalist_ids) == set(movies)

    await lobby_action(client, lobby["uuid"], "pick", {"movie_ids": finalist_ids})
    finished = await lobby_action(client, lobby["uuid"], "finalize")
    assert [item["movie"]["id"] for item in finished["winners"]] == finalist_ids
    assert [item["pick_count"] for item in finished["winners"]] == [1, 1, 1]

    watchlist = await client.get(f"/api/groups/{group['id']}/watchlist")
    assert watchlist.status_code == 200
    films = watchlist.json()["films"]
    assert {film["movie"]["id"] for film in films} == set(finalist_ids)
    by_id = {film["movie"]["id"]: film for film in films}
    assert by_id[movies[0]]["source"] == "member"
    assert by_id[movies[0]]["added_by"]["username"] == "alice"
    for movie_id in finalist_ids:
        if movie_id == movies[0]:
            continue
        assert by_id[movie_id]["source"] == "movie_night"
        assert by_id[movie_id]["added_by"] is None

    version = finished["version"]
    repeated = await lobby_action(client, lobby["uuid"], "finalize")
    assert repeated["status"] == "finished"
    assert repeated["version"] == version
    assert repeated["winners"] == finished["winners"]
    watchlist_again = await client.get(f"/api/groups/{group['id']}/watchlist")
    assert watchlist_again.json()["films"] == films


async def test_group_lobby_split_pick_leaves_watchlist_unchanged(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 3)
    await register_member(client)
    group = await create_group(client, "Friday Film Club")

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_group(bob_client, group["id"])
        lobby = await create_group_lobby(client, group["id"])
        await lobby_action(client, lobby["uuid"], "ready")
        await lobby_action(bob_client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "start")
        lobby = await play_to_final_round([client, bob_client], lobby["uuid"])
        first, second = (item["movie"]["id"] for item in lobby["finalists"][:2])
        await lobby_action(client, lobby["uuid"], "pick", {"movie_ids": [first]})
        lobby = await lobby_action(bob_client, lobby["uuid"], "pick", {"movie_ids": [second]})
        assert lobby["picks_revealed"] is True
        finished = await lobby_action(client, lobby["uuid"], "finalize")

    assert finished["status"] == "finished"
    assert finished["winners"] == []
    watchlist = await client.get(f"/api/groups/{group['id']}/watchlist")
    assert watchlist.status_code == 200
    assert watchlist.json()["films"] == []


async def test_repeated_next_round_is_a_no_op(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 2)
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    lobby = await create_group_lobby(client, group["id"])
    await lobby_action(client, lobby["uuid"], "ready")
    started = await lobby_action(client, lobby["uuid"], "start")
    current = started["current_movie"]["id"]
    await lobby_action(client, lobby["uuid"], "vote", {"movie_id": current, "choice": "interested"})
    first = await lobby_action(client, lobby["uuid"], "next-round")

    second = await lobby_action(client, lobby["uuid"], "next-round")

    assert first["status"] == "playing"
    assert second["status"] == first["status"]
    assert second["pool_index"] == first["pool_index"]
    assert second["round_number"] == first["round_number"]
    assert second["current_movie"]["id"] == first["current_movie"]["id"]

    await lobby_action(
        client,
        lobby["uuid"],
        "vote",
        {"movie_id": second["current_movie"]["id"], "choice": "interested"},
    )
    final = await lobby_action(client, lobby["uuid"], "next-round")
    duplicate_final = await lobby_action(client, lobby["uuid"], "next-round")

    assert final["status"] == "final_round"
    assert duplicate_final["status"] == "final_round"
    assert duplicate_final["version"] == final["version"]
    assert duplicate_final["finalists"] == final["finalists"]

    target = final["finalists"][0]["movie"]["id"]
    await lobby_action(client, lobby["uuid"], "pick", {"movie_ids": [target]})
    finished = await lobby_action(client, lobby["uuid"], "finalize")
    duplicate_finished = await lobby_action(client, lobby["uuid"], "next-round")
    duplicate_finalize = await lobby_action(client, lobby["uuid"], "finalize")

    assert finished["status"] == "finished"
    assert duplicate_finished["status"] == "finished"
    assert duplicate_finished["version"] == finished["version"]
    assert duplicate_finalize["version"] == finished["version"]
    assert [item["movie"]["id"] for item in duplicate_finalize["winners"]] == [target]


async def test_a_pre_existing_manual_row_stays_a_member_entry(
    client: AsyncClient,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    movie_id = movie_factory(tmdb_id=930001, title="Already suggested")
    await add_film(client, group["id"], 930001)
    lobby = await create_group_lobby(client, group["id"])
    await lobby_action(client, lobby["uuid"], "ready")
    started = await lobby_action(client, lobby["uuid"], "start")
    assert started["current_movie"]["id"] == movie_id
    await lobby_action(client, lobby["uuid"], "vote", {"movie_id": movie_id, "choice": "interested"})
    final = await lobby_action(client, lobby["uuid"], "next-round")
    target = final["finalists"][0]["movie"]["id"]
    await lobby_action(client, lobby["uuid"], "pick", {"movie_ids": [target]})
    await lobby_action(client, lobby["uuid"], "finalize")

    watchlist = await client.get(f"/api/groups/{group['id']}/watchlist")

    assert watchlist.status_code == 200
    films = watchlist.json()["films"]
    assert len(films) == 1
    assert films[0]["source"] == "member"
    assert films[0]["added_by"]["username"] == "alice"


async def test_backfilled_finished_lobby_displays_a_one_item_winners_list(
    client: AsyncClient,
    movie_factory: Callable[..., int],
    test_database: Settings,
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    winner_id = movie_factory(tmdb_id=930101, title="Old Winner", media_type="movie")
    lobby = await create_group_lobby(client, group["id"])
    lobby_id = UUID(lobby["uuid"])
    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        participant_id = connection.execute(
            "SELECT id FROM lobby_participants WHERE lobby_id = %s",
            (lobby_id,),
        ).fetchone()[0]
        connection.execute(
            """
            UPDATE lobbies
            SET status = 'finished', pool = %s::jsonb, finalists = %s::jsonb,
                winner_movie_ids = %s::jsonb,
                picks_revealed = true, finished_at = now()
            WHERE id = %s
            """,
            (f"[{winner_id}]", f"[{winner_id}]", f"[{winner_id}]", lobby_id),
        )
        connection.execute(
            "INSERT INTO lobby_picks (lobby_id, participant_id, movie_id) VALUES (%s, %s, %s)",
            (lobby_id, participant_id, winner_id),
        )

    state = await lobby_state(client, lobby["uuid"])

    assert state["status"] == "finished"
    assert [item["movie"]["id"] for item in state["winners"]] == [winner_id]
    assert state["winners"][0]["movie"]["title"] == "Old Winner"
    assert state["winners"][0]["pick_count"] == 1
    assert state["winners"][0]["watch"] is None
    assert state["picks_revealed"] is True
    assert state["viewer_picks"] == [winner_id]


async def test_group_lobby_restart_copies_current_members(
    client: AsyncClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
) -> None:
    await register_member(client)
    group = await create_group(client, "Friday Film Club")
    movie_factory(tmdb_id=27205, title="Inception")
    async with new_client(app) as bob:
        await register_member(bob, "bob")
        await join_group(bob, group["id"])
        lobby = await create_group_lobby(client, group["id"])
        await lobby_action(client, lobby["uuid"], "ready")
        await lobby_action(client, lobby["uuid"], "start")
        await lobby_action(client, lobby["uuid"], "end")
        response = await client.post(
            f"/api/lobby/{lobby['uuid']}/restart/",
            json={},
            headers=csrf_headers(current_csrf(client)),
        )
        assert response.status_code == 201
        restarted = response.json()["lobby"]
        state = await lobby_state(client, restarted["uuid"])

    assert state["type"] == "group"
    assert state["group_uuid"] == group["id"]
    assert state["status"] == "ready"
    assert state["player_count"] == 2


async def test_invalid_action_and_malformed_json(client: AsyncClient, movie_factory: Callable[..., int]) -> None:
    await register_member(client)
    insert_movies(movie_factory, 1)
    lobby = await create_lobby(client)

    unknown = await client.post(
        f"/api/lobby/{lobby['uuid']}/dance/",
        json={},
        headers=csrf_headers(current_csrf(client)),
    )
    assert unknown.status_code == 400
    assert unknown.json()["error"]["code"] == "invalid_action"

    malformed = await client.post(
        f"/api/lobby/{lobby['uuid']}/ready/",
        content="{not json",
        headers={**csrf_headers(current_csrf(client)), "Content-Type": "application/json"},
    )
    assert malformed.status_code == 400
    assert malformed.json()["error"]["code"] == "invalid_action"


async def test_concurrent_votes(client: AsyncClient, app: FastAPI, movie_factory: Callable[..., int]) -> None:
    await register_member(client)
    insert_movies(movie_factory, 2)
    lobby = await create_lobby(client)

    async with new_client(app) as bob_client:
        await register_member(bob_client, "bob")
        await join_open_lobby(bob_client, lobby["uuid"])
        await lobby_action(client, lobby["uuid"], "ready")
        await lobby_action(bob_client, lobby["uuid"], "ready")
        started = await lobby_action(client, lobby["uuid"], "start")
        current = started["current_movie"]["id"]

        await asyncio.gather(
            lobby_action(client, lobby["uuid"], "vote", {"movie_id": current, "choice": "interested"}),
            lobby_action(bob_client, lobby["uuid"], "vote", {"movie_id": current, "choice": "watched"}),
        )

    state = await lobby_state(client, lobby["uuid"])

    assert state["revealed"] is True
    assert state["vote_tally"]["total"] == 2
    assert len(state["ballot"]) == 2
    assert state["submitted_count"] == 2


async def test_unauthenticated_lobby_requests(client: AsyncClient) -> None:
    response = await client.get("/api/lobby/active/")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


async def test_ending_a_finished_lobby_is_a_noop(client: AsyncClient) -> None:
    await register_member(client)
    lobby = await create_lobby(client)
    finished = await lobby_action(client, lobby["uuid"], "end")

    again = await lobby_action(client, lobby["uuid"], "end")

    assert again["status"] == "finished"
    assert again["version"] == finished["version"]


def _all_keys(payload: object) -> set[str]:
    if isinstance(payload, dict):
        keys = set(payload)
        for value in payload.values():
            keys |= _all_keys(value)
        return keys
    if isinstance(payload, list):
        keys = set()
        for item in payload:
            keys |= _all_keys(item)
        return keys
    return set()


async def test_lobby_payload_carries_no_external_score_fields(
    client: AsyncClient, movie_factory: Callable[..., int]
) -> None:
    insert_movies(movie_factory, 3)
    await register_member(client)
    lobby = await create_lobby(client)
    started = await lobby_action(client, lobby["uuid"], "start")
    state = await lobby_state(client, lobby["uuid"])

    assert started["status"] == "playing"
    assert started["pool_size"] > 0
    keys = _all_keys(started) | _all_keys(state)
    forbidden = ("external", "mdblist", "letterboxd", "trakt", "popcorn", "tomatoes", "metacritic")
    assert not {key for key in keys if any(part in key for part in forbidden)}
