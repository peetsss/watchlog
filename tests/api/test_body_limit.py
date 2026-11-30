import logging

from httpx import AsyncClient

from tests.api.helpers import csrf_headers, csrf_token


async def test_small_request_is_allowed(client: AsyncClient) -> None:
    response = await client.get("/api/auth/csrf")

    assert response.status_code == 200


async def test_oversized_body_is_rejected_before_parsing(client: AsyncClient, caplog) -> None:
    caplog.set_level(logging.INFO)
    body = b"x" * (1_048_576 + 1)

    response = await client.post(
        "/api/auth/register",
        content=body,
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"
    assert response.headers["cache-control"] == "no-store"
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert "Request body exceeded" in caplog.text
    assert "/api/auth/register" in caplog.text


async def test_oversized_streamed_body_is_rejected(client: AsyncClient) -> None:
    token = await csrf_token(client)

    async def body():
        for _ in range(3):
            yield b"x" * 400_000

    response = await client.post(
        "/api/auth/register",
        content=body(),
        headers={"content-type": "application/json", **csrf_headers(token)},
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"


async def test_body_at_the_limit_reaches_the_app(client: AsyncClient) -> None:
    token = await csrf_token(client)
    prefix = b'{"identifier":"alice","password":"wrong","pad":"'
    suffix = b'"}'
    body = prefix + b"x" * (1_048_576 - len(prefix) - len(suffix)) + suffix
    assert len(body) == 1_048_576

    response = await client.post(
        "/api/auth/login",
        content=body,
        headers={"content-type": "application/json", **csrf_headers(token)},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


async def test_streamed_body_under_the_limit_reaches_the_app(client: AsyncClient) -> None:
    token = await csrf_token(client)
    body = b'{"identifier":"alice","password":"wrong"}'

    async def chunks():
        for index in range(0, len(body), 7):
            yield body[index : index + 7]

    response = await client.post(
        "/api/auth/login",
        content=chunks(),
        headers={"content-type": "application/json", **csrf_headers(token)},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"
