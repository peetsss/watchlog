from datetime import UTC, datetime, timedelta

import psycopg
import pytest
import time_machine
from fastapi import FastAPI
from httpx import AsyncClient

from app.core.config import Settings
from tests.api.helpers import create_group, new_client
from tests.conftest import _database_url

REGISTER = {"username": "alice", "email": "alice@example.com", "password": "correct horse"}
LOGIN = {"identifier": "alice", "password": "correct horse"}


async def csrf_token(client: AsyncClient) -> str:
    response = await client.get("/api/auth/csrf")
    assert response.status_code == 200
    return response.json()["csrfToken"]


def csrf_headers(token: str) -> dict[str, str]:
    return {"X-CSRF-Token": token}


def current_csrf(client: AsyncClient) -> str:
    token = client.cookies.get("wl_csrf")
    assert token
    return token


def latest_outbox(settings: Settings, template: str) -> dict:
    with psycopg.connect(_database_url(settings)) as connection:
        row = connection.execute(
            "SELECT payload FROM email_outbox WHERE template = %s ORDER BY id DESC LIMIT 1",
            (template,),
        ).fetchone()
    assert row is not None
    return row[0]


async def test_registration_rolls_back_when_guest_claim_fails(
    client: AsyncClient,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = await csrf_token(client)
    guest = await client.post(
        "/api/auth/guest",
        json={"display_name": "Riley"},
        headers=csrf_headers(token),
    )
    assert guest.status_code == 201

    async def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("claim failed")

    monkeypatch.setattr("app.services.guest.claim_guest", fail)
    response = await client.post(
        "/api/auth/register",
        json=REGISTER,
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "guest_claim_failed"
    session = await client.get("/api/auth/session")
    assert session.json()["mode"] == "guest"
    with psycopg.connect(_database_url(test_settings)) as connection:
        row = connection.execute("SELECT id FROM users WHERE username = 'alice'").fetchone()
        outbox = connection.execute("SELECT id FROM email_outbox WHERE template = 'verify_email'").fetchone()
    assert row is None
    assert outbox is None


async def test_login_keeps_guest_session_when_claim_fails(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    await client.post("/api/auth/logout", headers=csrf_headers(current_csrf(client)))

    token = await csrf_token(client)
    guest = await client.post(
        "/api/auth/guest",
        json={"display_name": "Riley"},
        headers=csrf_headers(token),
    )
    assert guest.status_code == 201

    async def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("claim failed")

    monkeypatch.setattr("app.services.guest.claim_guest", fail)
    response = await client.post(
        "/api/auth/login",
        json=LOGIN,
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "guest_claim_failed"
    session = await client.get("/api/auth/session")
    assert session.json()["mode"] == "guest"


async def test_login_continues_when_the_guest_claim_expired(
    client: AsyncClient,
    test_settings: Settings,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    await client.post("/api/auth/logout", headers=csrf_headers(current_csrf(client)))

    token = await csrf_token(client)
    guest = await client.post(
        "/api/auth/guest",
        json={"display_name": "Riley"},
        headers=csrf_headers(token),
    )
    assert guest.status_code == 201
    with psycopg.connect(_database_url(test_settings)) as connection:
        connection.execute(
            "UPDATE guests SET expires_at = now() - interval '1 minute' WHERE claimed_by_user_id IS NULL"
        )

    response = await client.post(
        "/api/auth/login",
        json=LOGIN,
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 200
    session = await client.get("/api/auth/session")
    assert session.json()["mode"] == "member"


async def register(client: AsyncClient, token: str) -> dict:
    response = await client.post("/api/auth/register", json=REGISTER, headers=csrf_headers(token))
    assert response.status_code == 201
    return response.json()["viewer"]


async def test_inactive_member_cannot_login_or_use_the_session(
    client: AsyncClient,
    test_settings: Settings,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    with psycopg.connect(_database_url(test_settings), autocommit=True) as connection:
        connection.execute("UPDATE users SET is_active = false WHERE username = 'alice'")

    login = await client.post(
        "/api/auth/login",
        json=LOGIN,
        headers=csrf_headers(current_csrf(client)),
    )
    me = await client.get("/api/me")
    session = await client.get("/api/auth/session")

    assert login.status_code == 401
    assert me.status_code == 401
    assert session.json()["mode"] == "anonymous"
    assert client.cookies.get("wl_session") is None


async def test_authenticated_responses_refresh_the_session_cookie(
    client: AsyncClient,
    app: FastAPI,
    test_settings: Settings,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    session_id = client.cookies.get("wl_session")
    assert session_id

    response = await client.get("/api/me")

    assert response.status_code == 200
    assert response.cookies.get("wl_session") is None

    store = app.state.session_store
    data = await store.get(session_id)
    assert data is not None
    stale = data.model_copy(
        update={"last_seen": datetime.now(UTC) - timedelta(seconds=test_settings.session_touch_interval_seconds + 1)}
    )
    await store.save(session_id, stale, 3600)

    response = await client.get("/api/me")

    assert response.status_code == 200
    assert response.cookies.get("wl_session") == session_id


async def test_orphaned_session_cookie_does_not_delete_a_new_csrf_session(
    client: AsyncClient,
    app: FastAPI,
) -> None:
    first = await client.get("/api/auth/csrf")
    assert first.status_code == 200
    orphaned = client.cookies.get("wl_session")
    assert orphaned
    await app.state.session_store.delete(orphaned)

    response = await client.get("/api/auth/csrf")

    assert response.status_code == 200
    replacement = client.cookies.get("wl_session")
    assert replacement
    assert replacement != orphaned
    assert response.cookies.get("wl_session") == replacement
    set_cookies = [header.lower() for header in response.headers.get_list("set-cookie")]
    assert not any(header.startswith('wl_session=""') for header in set_cookies)
    assert not any(header.startswith('wl_csrf=""') for header in set_cookies)
    assert await app.state.session_store.get(replacement) is not None
    session_response = await client.get("/api/auth/session")
    assert session_response.json()["mode"] == "anonymous"


async def test_missing_server_session_clears_the_auth_cookies(
    client: AsyncClient,
    app: FastAPI,
) -> None:
    first = await client.get("/api/auth/csrf")
    assert first.status_code == 200
    session_id = client.cookies.get("wl_session")
    assert session_id
    await app.state.session_store.delete(session_id)

    response = await client.get("/api/me")

    assert response.status_code == 401
    assert response.cookies.get("wl_session") is None
    assert response.cookies.get("wl_csrf") is None
    assert client.cookies.get("wl_session") is None
    assert client.cookies.get("wl_csrf") is None


async def test_session_store_failure_does_not_clear_the_cookie(
    client: AsyncClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    session_id = client.cookies.get("wl_session")
    csrf_cookie = client.cookies.get("wl_csrf")
    assert session_id
    assert csrf_cookie

    async def fail(_: str) -> None:
        raise RuntimeError("redis unavailable")

    with monkeypatch.context() as patched:
        patched.setattr(app.state.session_store, "get", fail)
        response = await client.get("/api/me")

    assert response.status_code == 401
    assert client.cookies.get("wl_session") == session_id
    assert client.cookies.get("wl_csrf") == csrf_cookie


async def test_login_keeps_the_rotated_cookie_when_the_old_session_is_stale(
    client: AsyncClient,
    app: FastAPI,
    test_settings: Settings,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    old_session = client.cookies.get("wl_session")
    assert old_session

    store = app.state.session_store
    data = await store.get(old_session)
    assert data is not None
    stale = data.model_copy(
        update={"last_seen": datetime.now(UTC) - timedelta(seconds=test_settings.session_touch_interval_seconds + 1)}
    )
    await store.save(old_session, stale, 3600)

    response = await client.post("/api/auth/login", json=LOGIN, headers=csrf_headers(current_csrf(client)))

    assert response.status_code == 200
    new_session = client.cookies.get("wl_session")
    assert new_session
    assert new_session != old_session
    assert (await client.get("/api/me")).status_code == 200


async def test_refresh_failure_revokes_the_session(
    client: AsyncClient,
    app: FastAPI,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    session_id = client.cookies.get("wl_session")
    assert session_id

    store = app.state.session_store
    data = await store.get(session_id)
    assert data is not None
    stale = data.model_copy(
        update={"last_seen": datetime.now(UTC) - timedelta(seconds=test_settings.session_touch_interval_seconds + 1)}
    )
    await store.save(session_id, stale, 3600)

    async def no_refresh(*args: object, **kwargs: object) -> bool:
        return False

    with monkeypatch.context() as patched:
        patched.setattr(store, "refresh", no_refresh)
        response = await client.get("/api/me")

    assert response.status_code == 401
    assert response.cookies.get("wl_session") is None
    assert response.cookies.get("wl_csrf") is None
    assert client.cookies.get("wl_session") is None
    assert client.cookies.get("wl_csrf") is None


async def test_refresh_exception_keeps_the_session(
    client: AsyncClient,
    app: FastAPI,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    session_id = client.cookies.get("wl_session")
    csrf_cookie = client.cookies.get("wl_csrf")
    assert session_id
    assert csrf_cookie

    store = app.state.session_store
    data = await store.get(session_id)
    assert data is not None
    stale = data.model_copy(
        update={"last_seen": datetime.now(UTC) - timedelta(seconds=test_settings.session_touch_interval_seconds + 1)}
    )
    await store.save(session_id, stale, 3600)

    async def fail(*args: object, **kwargs: object) -> bool:
        raise RuntimeError("redis unavailable")

    with monkeypatch.context() as patched:
        patched.setattr(store, "refresh", fail)
        response = await client.get("/api/me")

    assert response.status_code == 200
    assert response.cookies.get("wl_session") is None
    assert client.cookies.get("wl_session") == session_id
    assert client.cookies.get("wl_csrf") == csrf_cookie


async def test_csrf_bootstraps_an_anonymous_session(client: AsyncClient) -> None:
    response = await client.get("/api/auth/csrf")

    assert response.status_code == 200
    assert response.json()["csrfToken"]
    assert client.cookies.get("wl_session")
    assert client.cookies.get("wl_csrf")


async def test_private_api_responses_are_not_cached(client: AsyncClient) -> None:
    csrf_response = await client.get("/api/auth/csrf")
    assert csrf_response.headers["cache-control"] == "no-store"

    await register(client, current_csrf(client))

    me = await client.get("/api/me")
    assert me.headers["cache-control"] == "no-store"
    session = await client.get("/api/auth/session")
    assert session.headers["cache-control"] == "no-store"


async def test_register_rejects_reserved_and_blocked_usernames(client: AsyncClient) -> None:
    for username in ("admin", "watchlog", "fuckyou"):
        response = await client.post(
            "/api/auth/register",
            json={
                "username": username,
                "email": f"{username}@example.com",
                "password": "correct horse",
            },
            headers=csrf_headers(await csrf_token(client)),
        )
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "username_not_allowed"


async def test_guest_rejects_blocked_display_names(client: AsyncClient) -> None:
    response = await client.post(
        "/api/auth/guest",
        json={"display_name": "watchlog support"},
        headers=csrf_headers(await csrf_token(client)),
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "display_name_not_allowed"


async def test_register_me_logout_and_login(client: AsyncClient) -> None:
    token = await csrf_token(client)
    viewer = await register(client, token)

    assert viewer["mode"] == "member"
    assert viewer["name"] == "alice"
    assert viewer["initials"] == "AL"
    assert viewer["color"].startswith("#")
    assert viewer["email_verified"] is False

    member_session = client.cookies.get("wl_session")
    member_token = client.cookies.get("wl_csrf")
    assert member_session
    assert member_token
    assert member_token != token

    me = await client.get("/api/me")
    assert me.status_code == 200
    assert me.json()["viewer"] == viewer
    assert me.json()["stats"] == {"titles_watched": 0, "average_score": None}
    assert me.json()["email"] == "alice@example.com"

    logout = await client.post("/api/auth/logout", headers=csrf_headers(member_token))
    assert logout.status_code == 204
    assert client.cookies.get("wl_session") is None
    assert (await client.get("/api/me")).status_code == 401

    token = await csrf_token(client)
    login = await client.post("/api/auth/login", json=LOGIN, headers=csrf_headers(token))

    assert login.status_code == 200
    assert login.json()["viewer"]["name"] == "alice"
    assert client.cookies.get("wl_session") != member_session


async def test_register_and_login_return_a_session_envelope(client: AsyncClient) -> None:
    token = await csrf_token(client)
    registered = await client.post("/api/auth/register", json=REGISTER, headers=csrf_headers(token))

    assert registered.status_code == 201
    payload = registered.json()
    assert payload["mode"] == "member"
    assert payload["email"] == "alice@example.com"
    assert payload["stats"] == {"titles_watched": 0, "average_score": None}

    member_token = client.cookies.get("wl_csrf")
    assert member_token
    await client.post("/api/auth/logout", headers=csrf_headers(member_token))
    login = await client.post(
        "/api/auth/login",
        json=LOGIN,
        headers=csrf_headers(await csrf_token(client)),
    )

    assert login.status_code == 200
    body = login.json()
    assert body["mode"] == "member"
    assert body["email"] == payload["email"]
    assert body["stats"] == payload["stats"]
    assert body["viewer"] == payload["viewer"]


async def test_register_without_csrf_is_rejected(client: AsyncClient) -> None:
    response = await client.post("/api/auth/register", json=REGISTER)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"


async def test_register_with_wrong_csrf_is_rejected(client: AsyncClient) -> None:
    await csrf_token(client)

    response = await client.post("/api/auth/register", json=REGISTER, headers=csrf_headers("wrong"))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"


async def test_register_rejects_a_disallowed_origin(client: AsyncClient) -> None:
    token = await csrf_token(client)

    response = await client.post(
        "/api/auth/register",
        json=REGISTER,
        headers={**csrf_headers(token), "Origin": "http://evil.example"},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"


async def test_register_accepts_a_trusted_origin(client: AsyncClient) -> None:
    token = await csrf_token(client)

    response = await client.post(
        "/api/auth/register",
        json=REGISTER,
        headers={**csrf_headers(token), "Origin": "http://localhost:5173"},
    )

    assert response.status_code == 201


async def test_session_id_rotates_on_register(client: AsyncClient) -> None:
    token = await csrf_token(client)
    anonymous_session = client.cookies.get("wl_session")

    await register(client, token)

    assert client.cookies.get("wl_session") != anonymous_session


async def test_duplicate_username_is_rejected(client: AsyncClient) -> None:
    token = await csrf_token(client)
    await register(client, token)
    member_token = client.cookies.get("wl_csrf")
    await client.post("/api/auth/logout", headers=csrf_headers(member_token))

    token = await csrf_token(client)
    response = await client.post("/api/auth/register", json=REGISTER, headers=csrf_headers(token))

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "username_taken"


async def test_csrf_bootstrap_is_rate_limited(client: AsyncClient) -> None:
    for _ in range(60):
        response = await client.get("/api/auth/csrf")
        assert response.status_code == 200

    blocked = await client.get("/api/auth/csrf")

    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"
    assert blocked.headers["Retry-After"]


async def test_registration_is_rate_limited(client: AsyncClient) -> None:
    await csrf_token(client)
    for index in range(5):
        response = await client.post(
            "/api/auth/register",
            json={
                "username": f"rate_user_{index}",
                "email": f"rate_user_{index}@example.com",
                "password": "correct horse",
            },
            headers=csrf_headers(current_csrf(client)),
        )
        assert response.status_code == 201

    blocked = await client.post(
        "/api/auth/register",
        json={
            "username": "rate_user_blocked",
            "email": "rate_user_blocked@example.com",
            "password": "correct horse",
        },
        headers=csrf_headers(current_csrf(client)),
    )

    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"
    assert blocked.headers["Retry-After"]


async def test_duplicate_email_is_rejected(client: AsyncClient) -> None:
    token = await csrf_token(client)
    await register(client, token)
    member_token = client.cookies.get("wl_csrf")
    await client.post("/api/auth/logout", headers=csrf_headers(member_token))

    token = await csrf_token(client)
    response = await client.post(
        "/api/auth/register",
        json={"username": "bob", "email": "alice@example.com", "password": "correct horse"},
        headers=csrf_headers(token),
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "email_taken"


async def test_invalid_credentials_are_rejected(client: AsyncClient) -> None:
    token = await csrf_token(client)
    response = await client.post(
        "/api/auth/login",
        json={"identifier": "nobody", "password": "wrong password"},
        headers=csrf_headers(token),
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


@pytest.mark.parametrize(
    "payload",
    [
        {"username": "ab", "email": "alice@example.com", "password": "long enough"},
        {"username": "bad name", "email": "alice@example.com", "password": "long enough"},
        {"username": "alice", "password": "long enough"},
        {"username": "alice", "email": "not-an-email", "password": "long enough"},
        {"username": "alice", "email": "alice@example.com", "password": "short"},
        {"username": "alice", "email": "alice@example.com", "password": "12345678"},
        {"username": "alice", "email": "alice@example.com", "password": "alice"},
    ],
)
async def test_invalid_registration_payloads(client: AsyncClient, payload: dict[str, str]) -> None:
    token = await csrf_token(client)

    response = await client.post("/api/auth/register", json=payload, headers=csrf_headers(token))

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


async def test_me_requires_authentication(client: AsyncClient) -> None:
    response = await client.get("/api/me")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


async def test_logout_revokes_the_server_side_session(client: AsyncClient) -> None:
    token = await csrf_token(client)
    await register(client, token)
    member_session = client.cookies.get("wl_session")
    member_token = client.cookies.get("wl_csrf")

    await client.post("/api/auth/logout", headers=csrf_headers(member_token))

    response = await client.get("/api/me", headers={"Cookie": f"wl_session={member_session}"})
    assert response.status_code == 401
    assert client.cookies.get("wl_session") is None
    assert client.cookies.get("wl_csrf") is None


async def test_expired_session_is_rejected(client: AsyncClient) -> None:
    token = await csrf_token(client)
    await register(client, token)

    with time_machine.travel(datetime.now(UTC) + timedelta(days=15), tick=False):
        response = await client.get("/api/me")

    assert response.status_code == 401


async def test_email_verification_marks_the_account_verified(
    client: AsyncClient,
    test_settings: Settings,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    assert (await client.get("/api/me")).json()["viewer"]["email_verified"] is False
    verification = latest_outbox(test_settings, "verify_email")

    response = await client.post(
        "/api/auth/verify-email",
        json={"token": verification["token"]},
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 204
    me = await client.get("/api/me")
    assert me.json()["viewer"]["email_verified"] is True
    assert me.json()["email"] == "alice@example.com"


async def test_resend_invalidates_the_previous_verification_token(
    client: AsyncClient,
    test_settings: Settings,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    initial = latest_outbox(test_settings, "verify_email")["token"]

    response = await client.post(
        "/api/auth/resend-verification",
        json={"email": "alice@example.com"},
        headers=csrf_headers(current_csrf(client)),
    )

    assert response.status_code == 202
    replacement = latest_outbox(test_settings, "verify_email")["token"]
    assert (
        await client.post(
            "/api/auth/verify-email",
            json={"token": initial},
            headers=csrf_headers(current_csrf(client)),
        )
    ).status_code == 400
    assert (
        await client.post(
            "/api/auth/verify-email",
            json={"token": replacement},
            headers=csrf_headers(current_csrf(client)),
        )
    ).status_code == 204


async def test_password_reset_changes_the_password_and_revokes_sessions(
    client: AsyncClient,
    app: FastAPI,
    test_settings: Settings,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    verification = latest_outbox(test_settings, "verify_email")
    await client.post(
        "/api/auth/verify-email",
        json={"token": verification["token"]},
        headers=csrf_headers(current_csrf(client)),
    )
    member_token = current_csrf(client)

    response = await client.post(
        "/api/auth/forgot-password",
        json={"email": "alice@example.com"},
        headers=csrf_headers(member_token),
    )
    assert response.status_code == 202
    reset = latest_outbox(test_settings, "reset_password")

    member_session = client.cookies.get("wl_session")
    assert member_session
    reset_response = await client.post(
        "/api/auth/reset-password",
        json={"token": reset["token"], "new_password": "new correct horse"},
        headers=csrf_headers(member_token),
    )
    assert reset_response.status_code == 204
    assert (await client.get("/api/me")).status_code == 401
    assert (await client.get("/api/me", headers={"Cookie": f"wl_session={member_session}"})).status_code == 401
    assert client.cookies.get("wl_session") is None
    assert client.cookies.get("wl_csrf") is None

    async with new_client(app) as stale_client:
        stale_client.cookies.set("wl_session", member_session)
        stale_client.cookies.set("wl_csrf", member_token)
        stale = await stale_client.post(
            "/api/auth/login",
            json={"identifier": "alice@example.com", "password": "new correct horse"},
            headers=csrf_headers(member_token),
        )
        assert stale.status_code == 403
        assert stale.json()["error"]["code"] == "csrf_failed"

        token = await csrf_token(stale_client)
        login = await stale_client.post(
            "/api/auth/login",
            json={"identifier": "alice@example.com", "password": "new correct horse"},
            headers=csrf_headers(token),
        )
        assert login.status_code == 200
        assert (await stale_client.get("/api/me")).status_code == 200


async def test_invalid_reset_token_keeps_the_session(client: AsyncClient) -> None:
    token = await csrf_token(client)
    await register(client, token)
    member_session = client.cookies.get("wl_session")
    member_token = current_csrf(client)

    response = await client.post(
        "/api/auth/reset-password",
        json={"token": "not-a-token", "new_password": "new correct horse"},
        headers=csrf_headers(member_token),
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_token"
    assert client.cookies.get("wl_session") == member_session
    assert client.cookies.get("wl_csrf") == member_token
    assert (await client.get("/api/me")).status_code == 200


async def test_wrong_current_password_keeps_the_session(client: AsyncClient) -> None:
    token = await csrf_token(client)
    await register(client, token)
    member_session = client.cookies.get("wl_session")
    member_token = current_csrf(client)

    response = await client.post(
        "/api/auth/change-password",
        json={"current_password": "wrong password", "new_password": "new correct horse"},
        headers=csrf_headers(member_token),
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"
    assert client.cookies.get("wl_session") == member_session
    assert client.cookies.get("wl_csrf") == member_token
    assert (await client.get("/api/me")).status_code == 200


async def test_session_revocation_failure_clears_cookies(
    client: AsyncClient,
    app: FastAPI,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    verification = latest_outbox(test_settings, "verify_email")
    await client.post(
        "/api/auth/verify-email",
        json={"token": verification["token"]},
        headers=csrf_headers(current_csrf(client)),
    )
    member_token = current_csrf(client)
    forgot = await client.post(
        "/api/auth/forgot-password",
        json={"email": "alice@example.com"},
        headers=csrf_headers(member_token),
    )
    assert forgot.status_code == 202
    reset = latest_outbox(test_settings, "reset_password")

    async def fail(_: int) -> None:
        raise RuntimeError("redis unavailable")

    with monkeypatch.context() as patched:
        patched.setattr(app.state.session_store, "revoke_user_sessions", fail)
        response = await client.post(
            "/api/auth/reset-password",
            json={"token": reset["token"], "new_password": "new correct horse"},
            headers=csrf_headers(member_token),
        )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "session_revocation_failed"
    assert client.cookies.get("wl_session") is None
    assert client.cookies.get("wl_csrf") is None

    token = await csrf_token(client)
    assert (
        await client.post(
            "/api/auth/login",
            json={"identifier": "alice", "password": "correct horse"},
            headers=csrf_headers(token),
        )
    ).status_code == 401
    token = await csrf_token(client)
    assert (
        await client.post(
            "/api/auth/login",
            json={"identifier": "alice", "password": "new correct horse"},
            headers=csrf_headers(token),
        )
    ).status_code == 200


async def test_change_email_requires_confirmation_at_the_new_address(
    client: AsyncClient,
    test_settings: Settings,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    verification = latest_outbox(test_settings, "verify_email")
    await client.post(
        "/api/auth/verify-email",
        json={"token": verification["token"]},
        headers=csrf_headers(current_csrf(client)),
    )

    response = await client.post(
        "/api/auth/change-email",
        json={"new_email": "new@example.com", "password": "correct horse"},
        headers=csrf_headers(current_csrf(client)),
    )
    assert response.status_code == 202
    confirmation = latest_outbox(test_settings, "verify_email")
    assert confirmation["token"]

    await client.post(
        "/api/auth/verify-email",
        json={"token": confirmation["token"]},
        headers=csrf_headers(current_csrf(client)),
    )

    account = await client.get("/api/account")
    assert account.json()["email"] == "new@example.com"
    assert account.json()["email_verified"] is True
    assert latest_outbox(test_settings, "email_changed")["email"] == "new@example.com"


async def test_change_password_revokes_sessions_and_requires_the_new_password(
    client: AsyncClient,
    test_settings: Settings,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    member_token = current_csrf(client)
    member_session = client.cookies.get("wl_session")
    assert member_session

    response = await client.post(
        "/api/auth/change-password",
        json={"current_password": "correct horse", "new_password": "new correct horse"},
        headers=csrf_headers(member_token),
    )

    assert response.status_code == 204
    assert (await client.get("/api/me")).status_code == 401
    assert (await client.get("/api/me", headers={"Cookie": f"wl_session={member_session}"})).status_code == 401
    assert client.cookies.get("wl_session") is None
    assert client.cookies.get("wl_csrf") is None
    assert latest_outbox(test_settings, "password_changed")["username"] == "alice"

    token = await csrf_token(client)
    assert (
        await client.post(
            "/api/auth/login",
            json={"identifier": "alice", "password": "correct horse"},
            headers=csrf_headers(token),
        )
    ).status_code == 401
    token = await csrf_token(client)
    assert (
        await client.post(
            "/api/auth/login",
            json={"identifier": "alice", "password": "new correct horse"},
            headers=csrf_headers(token),
        )
    ).status_code == 200


async def test_password_change_invalidates_a_stale_session_without_redis_revocation(
    client: AsyncClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    member_token = current_csrf(client)
    member_session = client.cookies.get("wl_session")
    assert member_session

    async def noop(_: int) -> None:
        return None

    with monkeypatch.context() as patched:
        patched.setattr(app.state.session_store, "revoke_user_sessions", noop)
        response = await client.post(
            "/api/auth/change-password",
            json={"current_password": "correct horse", "new_password": "new correct horse"},
            headers=csrf_headers(member_token),
        )

    assert response.status_code == 204
    async with new_client(app) as stale_client:
        stale_client.cookies.set("wl_session", member_session)
        stale = await stale_client.get("/api/me")
    assert stale.status_code == 401
    assert stale.cookies.get("wl_session") is None
    assert await app.state.session_store.get(member_session) is None


async def test_password_reset_invalidates_a_stale_session_without_redis_revocation(
    client: AsyncClient,
    app: FastAPI,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    verification = latest_outbox(test_settings, "verify_email")
    await client.post(
        "/api/auth/verify-email",
        json={"token": verification["token"]},
        headers=csrf_headers(current_csrf(client)),
    )
    member_token = current_csrf(client)
    forgot = await client.post(
        "/api/auth/forgot-password",
        json={"email": "alice@example.com"},
        headers=csrf_headers(member_token),
    )
    assert forgot.status_code == 202
    reset = latest_outbox(test_settings, "reset_password")
    member_session = client.cookies.get("wl_session")
    assert member_session

    async def noop(_: int) -> None:
        return None

    with monkeypatch.context() as patched:
        patched.setattr(app.state.session_store, "revoke_user_sessions", noop)
        response = await client.post(
            "/api/auth/reset-password",
            json={"token": reset["token"], "new_password": "new correct horse"},
            headers=csrf_headers(member_token),
        )

    assert response.status_code == 204
    async with new_client(app) as stale_client:
        stale_client.cookies.set("wl_session", member_session)
        stale = await stale_client.get("/api/me")
    assert stale.status_code == 401
    assert stale.cookies.get("wl_session") is None
    assert await app.state.session_store.get(member_session) is None


async def test_change_password_revocation_failure_clears_cookies_and_keeps_the_new_password(
    client: AsyncClient,
    app: FastAPI,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    member_token = current_csrf(client)

    async def fail(_: int) -> None:
        raise RuntimeError("redis unavailable")

    with monkeypatch.context() as patched:
        patched.setattr(app.state.session_store, "revoke_user_sessions", fail)
        response = await client.post(
            "/api/auth/change-password",
            json={"current_password": "correct horse", "new_password": "new correct horse"},
            headers=csrf_headers(member_token),
        )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "session_revocation_failed"
    assert client.cookies.get("wl_session") is None
    assert client.cookies.get("wl_csrf") is None

    token = await csrf_token(client)
    assert (
        await client.post(
            "/api/auth/login",
            json={"identifier": "alice", "password": "correct horse"},
            headers=csrf_headers(token),
        )
    ).status_code == 401
    token = await csrf_token(client)
    assert (
        await client.post(
            "/api/auth/login",
            json={"identifier": "alice", "password": "new correct horse"},
            headers=csrf_headers(token),
        )
    ).status_code == 200


async def test_account_export_returns_profile_and_attachment(
    client: AsyncClient,
    test_settings: Settings,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    verification = latest_outbox(test_settings, "verify_email")
    await client.post(
        "/api/auth/verify-email",
        json={"token": verification["token"]},
        headers=csrf_headers(current_csrf(client)),
    )
    group = await create_group(client, "Friday Film Club", "Weekly picks")

    response = await client.get("/api/account/export")

    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="watchlog-export.json"'
    payload = response.json()
    assert payload["profile"]["username"] == "alice"
    assert payload["profile"]["email"] == "alice@example.com"
    assert payload["profile"]["pending_email"] is None
    assert payload["profile"]["email_verified"] is True
    assert payload["profile"]["region"]
    assert payload["profile"]["created_at"]
    assert payload["exported_at"]
    assert payload["groups"] == [
        {
            "id": group["id"],
            "name": "Friday Film Club",
            "joined_at": payload["groups"][0]["joined_at"],
        }
    ]
    assert payload["film_scores"] == []


async def test_session_endpoint_describes_a_member(client: AsyncClient) -> None:
    token = await csrf_token(client)
    await register(client, token)

    response = await client.get("/api/auth/session")

    assert response.status_code == 200
    payload = response.json()
    assert payload["mode"] == "member"
    assert payload["viewer"]["name"] == "alice"
    assert payload["viewer"]["email_verified"] is False
    assert payload["email"] == "alice@example.com"
    assert payload["stats"] == {"titles_watched": 0, "average_score": None}


async def test_session_endpoint_describes_a_guest(client: AsyncClient) -> None:
    token = await csrf_token(client)
    response = await client.post(
        "/api/auth/guest",
        json={"display_name": "Riley"},
        headers=csrf_headers(token),
    )
    assert response.status_code == 201

    session = await client.get("/api/auth/session")

    assert session.status_code == 200
    payload = session.json()
    assert payload["mode"] == "guest"
    assert payload["viewer"]["name"] == "Riley"
    assert payload["viewer"]["is_guest"] is True
    assert payload["stats"] is None
    assert payload["email"] is None


async def test_unverified_accounts_cannot_create_groups(
    client: AsyncClient,
    app: FastAPI,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    original = app.state.settings.require_verified_email
    app.state.settings.require_verified_email = True
    try:
        response = await client.post(
            "/api/groups",
            json={"name": "The club"},
            headers=csrf_headers(current_csrf(client)),
        )
    finally:
        app.state.settings.require_verified_email = original

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "email_unverified"


async def test_session_endpoint_clears_an_invalid_member_session(
    client: AsyncClient,
    test_settings: Settings,
) -> None:
    token = await csrf_token(client)
    await register(client, token)
    assert client.cookies.get("wl_session")
    with psycopg.connect(_database_url(test_settings), autocommit=True) as connection:
        connection.execute("UPDATE users SET is_active = false WHERE username = 'alice'")

    response = await client.get("/api/auth/session")

    assert response.json()["mode"] == "anonymous"
    assert client.cookies.get("wl_session") is None
    assert client.cookies.get("wl_csrf") is None
    set_cookies = [header.lower() for header in response.headers.get_list("set-cookie")]
    assert any(header.startswith("wl_session=") and "max-age=0" in header for header in set_cookies)
    assert any(header.startswith("wl_csrf=") and "max-age=0" in header for header in set_cookies)
