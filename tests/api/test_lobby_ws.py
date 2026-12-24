import asyncio
from collections.abc import Callable
from threading import Event
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient, WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from app.core.config import Settings
from app.core.sessions import new_session
from app.realtime.events import LobbyChanged
from tests.conftest import _database_url


def csrf_token(client: TestClient) -> str:
    response = client.get("/api/auth/csrf")
    assert response.status_code == 200
    return response.json()["csrfToken"]


def current_csrf(client: TestClient) -> str:
    token = client.cookies.get("wl_csrf")
    assert token
    return token


def register(client: TestClient, username: str) -> str:
    token = csrf_token(client)
    response = client.post(
        "/api/auth/register",
        json={"username": username, "email": f"{username}@example.com", "password": "correct horse"},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 201
    session_id = client.cookies.get("wl_session")
    assert session_id
    return session_id


def create_lobby(client: TestClient) -> dict:
    response = client.post("/api/lobby/", json={}, headers={"X-CSRF-Token": current_csrf(client)})
    assert response.status_code == 201
    return response.json()["lobby"]


def lobby_action(client: TestClient, lobby_id: str, action: str) -> dict:
    response = client.post(
        f"/api/lobby/{lobby_id}/{action}/",
        json={},
        headers={"X-CSRF-Token": current_csrf(client)},
    )
    assert response.status_code == 200
    return response.json()["lobby"]


def add_participant(test_database: Settings, lobby_id: str, user_id: int, username: str) -> None:
    with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
        connection.execute(
            "INSERT INTO lobby_participants (id, lobby_id, user_id, display_name) VALUES (%s, %s, %s, %s)",
            (uuid4(), UUID(lobby_id), user_id, username),
        )
        connection.execute("UPDATE lobbies SET version = version + 1 WHERE id = %s", (UUID(lobby_id),))


def member_session(app: FastAPI, user_id: int) -> str:
    data = new_session("member", user_id=user_id, session_epoch=1)
    return asyncio.run(app.state.session_store.create(data, 3600))


def websocket_for(
    client: TestClient,
    lobby_id: str,
    session_id: str,
    origin: str | None = None,
) -> WebSocketTestSession:
    headers = {"origin": origin} if origin is not None else {}
    return client.websocket_connect(
        f"/ws/lobby/{lobby_id}/",
        cookies={"wl_session": session_id},
        headers=headers,
    )


def insert_movies(movie_factory: Callable[..., int], count: int) -> None:
    for index in range(count):
        movie_factory(tmdb_id=200000 + index, title=f"WebSocket Movie {index}")


def test_disabled_user_is_rejected_mid_socket(
    ws_client: TestClient,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 2)
    session_id = register(ws_client, "alice")
    lobby = create_lobby(ws_client)

    with websocket_for(ws_client, lobby["uuid"], session_id) as websocket:
        welcome = websocket.receive_json()
        assert welcome["type"] == "lobby.state"
        with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
            connection.execute("UPDATE users SET is_active = false WHERE username = 'alice'")
        websocket.send_json({"action": "state.get"})
        with pytest.raises(WebSocketDisconnect) as exc_info:
            websocket.receive_json()

    assert exc_info.value.code == 4401


def test_disabled_user_socket_is_closed_on_broadcast(
    ws_client: TestClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 1)
    alice_session = register(ws_client, "alice")
    lobby = create_lobby(ws_client)

    with websocket_for(ws_client, lobby["uuid"], alice_session) as alice_socket:
        assert alice_socket.receive_json()["type"] == "lobby.state"
        with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
            row = connection.execute(
                "INSERT INTO users (username, password_hash) VALUES ('bob', 'unused') RETURNING id"
            ).fetchone()
        assert row is not None
        bob_session = member_session(app, int(row[0]))
        add_participant(test_database, lobby["uuid"], int(row[0]), "bob")

        with websocket_for(ws_client, lobby["uuid"], bob_session) as bob_socket:
            assert bob_socket.receive_json()["type"] == "lobby.state"
            with psycopg.connect(_database_url(test_database), autocommit=True) as connection:
                connection.execute("UPDATE users SET is_active = false WHERE username = 'alice'")
            bob_socket.send_json({"action": "ready"})
            with pytest.raises(WebSocketDisconnect) as exc_info:
                alice_socket.receive_json()

    assert exc_info.value.code == 4401


def test_validator_failure_does_not_report_unauthorized(
    ws_client: TestClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 1)
    session_id = register(ws_client, "alice")
    lobby = create_lobby(ws_client)

    async def failing_get(_session_id: str) -> None:
        raise RuntimeError("session store unavailable")

    with websocket_for(ws_client, lobby["uuid"], session_id) as websocket:
        assert websocket.receive_json()["type"] == "lobby.state"
        monkeypatch.setattr(app.state.session_store, "get", failing_get)
        websocket.send_json({"action": "state.get"})
        with pytest.raises(WebSocketDisconnect) as exc_info:
            websocket.receive_json()

    assert exc_info.value.code == 1011


def test_validator_failure_on_broadcast_closes_internal(
    ws_client: TestClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 1)
    session_id = register(ws_client, "alice")
    lobby = create_lobby(ws_client)

    async def failing_get(_session_id: str) -> None:
        raise RuntimeError("session store unavailable")

    with websocket_for(ws_client, lobby["uuid"], session_id) as websocket:
        welcome = websocket.receive_json()
        monkeypatch.setattr(app.state.session_store, "get", failing_get)
        event = LobbyChanged(UUID(lobby["uuid"]), welcome["lobby"]["version"] + 1, "test")
        asyncio.run(app.state.hub.publish(event))
        with pytest.raises(WebSocketDisconnect) as exc_info:
            websocket.receive_json()

    assert exc_info.value.code == 1011


def test_initial_validator_failure_closes_internal(
    ws_client: TestClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 1)
    session_id = register(ws_client, "alice")
    lobby = create_lobby(ws_client)

    async def failing_get(_session_id: str) -> None:
        raise RuntimeError("session store unavailable")

    monkeypatch.setattr(app.state.session_store, "get", failing_get)

    with pytest.raises(WebSocketDisconnect) as exc_info:
        with websocket_for(ws_client, lobby["uuid"], session_id) as websocket:
            websocket.receive_json()

    assert exc_info.value.code == 1011


def test_duplicate_ready_gets_an_acknowledgement(
    ws_client: TestClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 1)
    session_id = register(ws_client, "alice")
    lobby = create_lobby(ws_client)

    with websocket_for(ws_client, lobby["uuid"], session_id) as websocket:
        websocket.receive_json()
        websocket.send_json({"action": "ready"})
        first = websocket.receive_json()["lobby"]
        websocket.send_json({"action": "ready"})
        second = websocket.receive_json()["lobby"]

    assert first["version"] == second["version"]
    assert second["viewer_ready"] is True


def test_websocket_payload_actions_and_final_round_prefetch(
    ws_client: TestClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 1)
    session_id = register(ws_client, "alice")
    lobby = create_lobby(ws_client)
    prefetched: list[UUID] = []
    prefetch_done = Event()

    def record_prefetch(lobby_id: UUID) -> None:
        prefetched.append(lobby_id)
        prefetch_done.set()

    ws_client.app.state.prefetch_finalists = record_prefetch

    with websocket_for(ws_client, lobby["uuid"], session_id) as websocket:
        websocket.receive_json()
        websocket.send_json({"action": "ready"})
        websocket.receive_json()
        websocket.send_json({"action": "start"})
        playing = websocket.receive_json()["lobby"]
        current = playing["current_movie"]["id"]
        websocket.send_json({"action": "vote", "movie_id": current, "choice": "interested"})
        revealed = websocket.receive_json()["lobby"]
        assert revealed["revealed"] is True
        websocket.send_json({"action": "next-round"})
        final = websocket.receive_json()["lobby"]

    assert final["status"] == "final_round"
    assert prefetch_done.wait(10)
    assert prefetched == [UUID(lobby["uuid"])]


def test_websocket_taste_action_accepts_flags_and_broadcasts(
    ws_client: TestClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
    user_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 2)
    alice_session = register(ws_client, "alice")
    lobby = create_lobby(ws_client)
    bob_id = user_factory("bob")
    add_participant(test_database, lobby["uuid"], bob_id, "bob")
    bob_session = member_session(app, bob_id)

    with (
        websocket_for(ws_client, lobby["uuid"], alice_session) as alice_ws,
        websocket_for(ws_client, lobby["uuid"], bob_session) as bob_ws,
    ):
        alice_initial = alice_ws.receive_json()["lobby"]
        bob_ws.receive_json()
        alice_ws.send_json(
            {
                "action": "taste",
                "use_group_taste": False,
                "use_member_taste": False,
            }
        )
        alice_change = alice_ws.receive_json()
        bob_change = bob_ws.receive_json()
        assert alice_change["type"] == "lobby.state"
        assert bob_change["type"] == "lobby.state"
        assert alice_change["reason"] == "taste"
        assert bob_change["reason"] == "taste"
        for update in (alice_change, bob_change):
            assert update["lobby"]["use_group_taste"] is False
            assert update["lobby"]["use_member_taste"] is False
            assert update["lobby"]["version"] == alice_initial["version"] + 1

        bob_ws.send_json({"action": "taste", "use_member_taste": True})
        rejected = bob_ws.receive_json()
        assert rejected["type"] == "lobby.error"
        assert rejected["code"] == "not_host"


def test_guest_can_connect_to_an_open_lobby(
    ws_client: TestClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 2)
    token = csrf_token(ws_client)
    guest = ws_client.post(
        "/api/auth/guest",
        json={"display_name": "Riley"},
        headers={"X-CSRF-Token": token},
    )
    assert guest.status_code == 201
    lobby = create_lobby(ws_client)
    session_id = ws_client.cookies.get("wl_session")
    assert session_id

    with websocket_for(ws_client, lobby["uuid"], session_id) as websocket:
        state = websocket.receive_json()

    assert state["type"] == "lobby.state"
    assert state["lobby"]["players"][0]["is_guest"] is True
    assert state["lobby"]["viewer_is_host"] is True


def test_two_connections_receive_state(
    ws_client: TestClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
    user_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 2)
    alice_session = register(ws_client, "alice")
    lobby = create_lobby(ws_client)
    bob_id = user_factory("bob")
    add_participant(test_database, lobby["uuid"], bob_id, "bob")
    bob_session = member_session(app, bob_id)

    with (
        websocket_for(ws_client, lobby["uuid"], alice_session) as alice_ws,
        websocket_for(ws_client, lobby["uuid"], bob_session) as bob_ws,
    ):
        alice_state = alice_ws.receive_json()
        bob_state = bob_ws.receive_json()
        assert alice_state["type"] == "lobby.state"
        assert alice_state["lobby"]["viewer_is_host"] is True
        assert bob_state["lobby"]["viewer_is_host"] is False

        bob_ws.send_json({"action": "ready"})
        alice_ready = alice_ws.receive_json()
        bob_ready = bob_ws.receive_json()

        assert alice_ready["type"] == "lobby.state"
        assert alice_ready["lobby"]["ready_count"] == 1
        assert alice_ready["lobby"]["viewer_ready"] is False
        assert bob_ready["lobby"]["viewer_ready"] is True


def test_leave_sends_left_and_closes(
    ws_client: TestClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
    user_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 2)
    register(ws_client, "alice")
    lobby = create_lobby(ws_client)
    bob_id = user_factory("bob")
    add_participant(test_database, lobby["uuid"], bob_id, "bob")
    bob_session = member_session(app, bob_id)

    with websocket_for(ws_client, lobby["uuid"], bob_session) as bob_ws:
        bob_ws.receive_json()
        bob_ws.send_json({"action": "leave"})
        left = bob_ws.receive_json()

        assert left == {"type": "lobby.left"}
        with pytest.raises(WebSocketDisconnect) as exc_info:
            bob_ws.receive_json()
        assert exc_info.value.code == 4000


def test_failed_leave_keeps_the_socket_open(
    ws_client: TestClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 2)
    alice_session = register(ws_client, "alice")
    lobby = create_lobby(ws_client)

    with websocket_for(ws_client, lobby["uuid"], alice_session) as alice_ws:
        alice_ws.receive_json()
        alice_ws.send_json({"action": "leave"})
        error = alice_ws.receive_json()

        assert error["type"] == "lobby.error"
        assert error["code"] == "not_a_member"

        alice_ws.send_json({"action": "state.get"})
        state = alice_ws.receive_json()
        assert state["type"] == "lobby.state"


def test_restart_sends_restarted_and_closes(
    ws_client: TestClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 2)
    alice_session = register(ws_client, "alice")
    lobby = create_lobby(ws_client)

    with websocket_for(ws_client, lobby["uuid"], alice_session) as alice_ws:
        alice_ws.receive_json()
        alice_ws.send_json({"action": "end"})
        ended = alice_ws.receive_json()
        assert ended["lobby"]["status"] == "finished"

        alice_ws.send_json({"action": "restart"})
        restarted = alice_ws.receive_json()

        assert restarted["type"] == "lobby.restarted"
        assert restarted["previous_uuid"] == lobby["uuid"]
        assert restarted["new_lobby_uuid"] != lobby["uuid"]
        with pytest.raises(WebSocketDisconnect) as exc_info:
            alice_ws.receive_json()
        assert exc_info.value.code == 4001


def test_unauthorized_socket_is_closed(ws_client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with ws_client.websocket_connect(f"/ws/lobby/{uuid4()}/"):
            pass

    assert exc_info.value.code == 4401


def test_unknown_lobby_is_closed(
    ws_client: TestClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 1)
    alice_session = register(ws_client, "alice")

    with pytest.raises(WebSocketDisconnect) as exc_info:
        with websocket_for(ws_client, str(uuid4()), alice_session):
            pass

    assert exc_info.value.code == 4404


def test_non_member_is_closed(
    ws_client: TestClient,
    app: FastAPI,
    movie_factory: Callable[..., int],
    user_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 1)
    register(ws_client, "alice")
    lobby = create_lobby(ws_client)
    bob_id = user_factory("bob")
    bob_session = member_session(app, bob_id)

    with pytest.raises(WebSocketDisconnect) as exc_info:
        with websocket_for(ws_client, lobby["uuid"], bob_session):
            pass

    assert exc_info.value.code == 4403


def test_bad_origin_is_closed(
    ws_client: TestClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 1)
    alice_session = register(ws_client, "alice")
    lobby = create_lobby(ws_client)

    with pytest.raises(WebSocketDisconnect) as exc_info:
        with websocket_for(ws_client, lobby["uuid"], alice_session, origin="http://evil.example"):
            pass

    assert exc_info.value.code == 4403


def test_removed_member_is_notified_and_closed(
    ws_client: TestClient,
    app: FastAPI,
    test_database: Settings,
    movie_factory: Callable[..., int],
    user_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 2)
    register(ws_client, "alice")
    lobby = create_lobby(ws_client)
    bob_id = user_factory("bob")
    add_participant(test_database, lobby["uuid"], bob_id, "bob")
    bob_session = member_session(app, bob_id)

    with websocket_for(ws_client, lobby["uuid"], bob_session) as bob_ws:
        bob_ws.receive_json()
        lobby_action(ws_client, lobby["uuid"], "start")

        removed = bob_ws.receive_json()
        assert removed["type"] == "lobby.removed"
        assert removed["reason"] == "not_member"
        with pytest.raises(WebSocketDisconnect) as exc_info:
            bob_ws.receive_json()
        assert exc_info.value.code == 4403


def test_state_get_and_invalid_action_keep_the_socket_open(
    ws_client: TestClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 1)
    alice_session = register(ws_client, "alice")
    lobby = create_lobby(ws_client)

    with websocket_for(ws_client, lobby["uuid"], alice_session) as alice_ws:
        alice_ws.receive_json()

        alice_ws.send_json({"action": "state.get"})
        state = alice_ws.receive_json()
        assert state["type"] == "lobby.state"

        alice_ws.send_json({"action": "dance"})
        error = alice_ws.receive_json()
        assert error["type"] == "lobby.error"
        assert error["code"] == "invalid_action"

        alice_ws.send_json({"action": "state.get"})
        assert alice_ws.receive_json()["type"] == "lobby.state"


def test_invalid_json_keeps_the_socket_open(
    ws_client: TestClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 1)
    session_id = register(ws_client, "alice")
    lobby = create_lobby(ws_client)

    with websocket_for(ws_client, lobby["uuid"], session_id) as websocket:
        assert websocket.receive_json()["type"] == "lobby.state"

        websocket.send_text("{not json")
        error = websocket.receive_json()
        assert error["type"] == "lobby.error"
        assert error["code"] == "invalid_action"
        assert error["message"]

        websocket.send_bytes(b"\x00")
        binary_error = websocket.receive_json()
        assert binary_error["type"] == "lobby.error"
        assert binary_error["code"] == "invalid_action"

        websocket.send_json({"action": "state.get"})
        assert websocket.receive_json()["type"] == "lobby.state"


def test_repeated_invalid_frames_close_the_socket(
    ws_client: TestClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 1)
    session_id = register(ws_client, "alice")
    lobby = create_lobby(ws_client)

    with websocket_for(ws_client, lobby["uuid"], session_id) as websocket:
        assert websocket.receive_json()["type"] == "lobby.state"

        for _ in range(20):
            websocket.send_text("{not json")
            error = websocket.receive_json()
            assert error["code"] == "invalid_action"

        websocket.send_text("{not json")
        with pytest.raises(WebSocketDisconnect) as exc_info:
            websocket.receive_json()

    assert exc_info.value.code == 1008


def test_valid_frame_resets_the_invalid_frame_counter(
    ws_client: TestClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 1)
    session_id = register(ws_client, "alice")
    lobby = create_lobby(ws_client)

    with websocket_for(ws_client, lobby["uuid"], session_id) as websocket:
        assert websocket.receive_json()["type"] == "lobby.state"

        for _ in range(20):
            websocket.send_text("{not json")
            assert websocket.receive_json()["code"] == "invalid_action"

        websocket.send_json({"action": "state.get"})
        assert websocket.receive_json()["type"] == "lobby.state"

        for _ in range(20):
            websocket.send_text("{not json")
            assert websocket.receive_json()["code"] == "invalid_action"

        websocket.send_text("{not json")
        with pytest.raises(WebSocketDisconnect) as exc_info:
            websocket.receive_json()

    assert exc_info.value.code == 1008


def test_unknown_action_does_not_reset_the_invalid_frame_counter(
    ws_client: TestClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 1)
    session_id = register(ws_client, "alice")
    lobby = create_lobby(ws_client)

    with websocket_for(ws_client, lobby["uuid"], session_id) as websocket:
        assert websocket.receive_json()["type"] == "lobby.state"

        for _ in range(20):
            websocket.send_text("{not json")
            assert websocket.receive_json()["code"] == "invalid_action"

        websocket.send_json({"action": "dance"})
        assert websocket.receive_json()["code"] == "invalid_action"

        websocket.send_text("{not json")
        with pytest.raises(WebSocketDisconnect) as exc_info:
            websocket.receive_json()

    assert exc_info.value.code == 1008


def test_binary_frames_also_close_the_socket(
    ws_client: TestClient,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 1)
    session_id = register(ws_client, "alice")
    lobby = create_lobby(ws_client)

    with websocket_for(ws_client, lobby["uuid"], session_id) as websocket:
        assert websocket.receive_json()["type"] == "lobby.state"

        for _ in range(20):
            websocket.send_bytes(b"\x00")
            assert websocket.receive_json()["code"] == "invalid_action"

        websocket.send_bytes(b"\x00")
        with pytest.raises(WebSocketDisconnect) as exc_info:
            websocket.receive_json()

    assert exc_info.value.code == 1008


def test_restart_outcome_sends_restarted_without_the_hub(
    ws_client: TestClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
    movie_factory: Callable[..., int],
) -> None:
    insert_movies(movie_factory, 2)
    alice_session = register(ws_client, "alice")
    lobby = create_lobby(ws_client)

    async def no_publish(event: object) -> None:
        return None

    monkeypatch.setattr(app.state.hub, "publish", no_publish)

    with websocket_for(ws_client, lobby["uuid"], alice_session) as alice_ws:
        alice_ws.receive_json()
        alice_ws.send_json({"action": "end"})
        ended = alice_ws.receive_json()
        assert ended["lobby"]["status"] == "finished"

        alice_ws.send_json({"action": "restart"})
        restarted = alice_ws.receive_json()

        assert restarted["type"] == "lobby.restarted"
        assert restarted["previous_uuid"] == lobby["uuid"]
        with pytest.raises(WebSocketDisconnect) as exc_info:
            alice_ws.receive_json()
        assert exc_info.value.code == 4001
