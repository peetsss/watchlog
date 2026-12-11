from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.config import Settings
from app.core.session_middleware import SessionMiddleware, _should_write_auth_cookies
from app.core.sessions import MemorySessionStore, new_session
from app.services.request_session import request_session


def _request(path: str) -> Request:
    return Request({"type": "http", "method": "GET", "path": path, "headers": []})


def test_should_write_auth_cookies_only_for_documents_and_json() -> None:
    assert _should_write_auth_cookies(
        _request("/api/me"),
        Response(content=b"{}", media_type="application/json"),
    )
    assert _should_write_auth_cookies(
        _request("/"),
        Response(content=b"", media_type="text/html"),
    )
    assert not _should_write_auth_cookies(
        _request("/assets/app.js"),
        Response(content=b"", media_type="application/json"),
    )
    assert not _should_write_auth_cookies(
        _request("/api/me"),
        Response(content=b"{}", media_type="application/json", status_code=304),
    )
    assert not _should_write_auth_cookies(
        _request("/robots.txt"),
        Response(content=b"", media_type="text/plain"),
    )


async def _stale_member_session(store: MemorySessionStore, settings: Settings) -> str:
    stale = new_session("member", user_id=1, session_epoch=1).model_copy(
        update={"last_seen": datetime.now(UTC) - timedelta(seconds=settings.session_touch_interval_seconds + 1)}
    )
    return await store.create(stale, 3600)


async def test_middleware_does_not_reissue_the_cookie_on_a_304(test_settings: Settings) -> None:
    store = MemorySessionStore()
    session_id = await _stale_member_session(store, test_settings)
    app = FastAPI()
    app.state.settings = test_settings
    app.state.session_store = store
    app.add_middleware(SessionMiddleware)

    @app.get("/api/thing")
    async def thing() -> Response:
        return Response(status_code=304, media_type="application/json")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.cookies.set(test_settings.session_cookie_name, session_id)
        response = await client.get("/api/thing")

    assert response.status_code == 304
    assert "set-cookie" not in response.headers


async def test_middleware_does_not_reissue_the_cookie_for_an_asset(test_settings: Settings) -> None:
    store = MemorySessionStore()
    session_id = await _stale_member_session(store, test_settings)
    app = FastAPI()
    app.state.settings = test_settings
    app.state.session_store = store
    app.add_middleware(SessionMiddleware)

    @app.get("/assets/app.js")
    async def asset() -> JSONResponse:
        return JSONResponse({"ok": True})

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.cookies.set(test_settings.session_cookie_name, session_id)
        response = await client.get("/assets/app.js")

    assert response.status_code == 200
    assert "set-cookie" not in response.headers


async def test_middleware_clears_a_missing_session_on_a_document(test_settings: Settings) -> None:
    store = MemorySessionStore()
    app = FastAPI()
    app.state.settings = test_settings
    app.state.session_store = store
    app.add_middleware(SessionMiddleware)

    @app.get("/")
    async def document() -> Response:
        return Response(content=b"<html></html>", media_type="text/html")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.cookies.set(test_settings.session_cookie_name, "missing-session")
        response = await client.get("/")

    assert response.status_code == 200
    headers = [header.lower() for header in response.headers.get_list("set-cookie")]
    assert any(header.startswith(f"{test_settings.session_cookie_name}=") for header in headers)
    assert any(header.startswith(f"{test_settings.csrf_cookie_name}=") for header in headers)
    assert any("max-age=0" in header for header in headers)


async def test_middleware_does_not_clear_a_missing_session_on_a_304(test_settings: Settings) -> None:
    store = MemorySessionStore()
    app = FastAPI()
    app.state.settings = test_settings
    app.state.session_store = store
    app.add_middleware(SessionMiddleware)

    @app.get("/api/thing")
    async def thing() -> Response:
        return Response(status_code=304, media_type="application/json")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.cookies.set(test_settings.session_cookie_name, "missing-session")
        response = await client.get("/api/thing")

    assert response.status_code == 304
    assert "set-cookie" not in response.headers


async def test_middleware_does_not_clear_a_missing_session_on_an_asset(test_settings: Settings) -> None:
    store = MemorySessionStore()
    app = FastAPI()
    app.state.settings = test_settings
    app.state.session_store = store
    app.add_middleware(SessionMiddleware)

    @app.get("/assets/app.js")
    async def asset() -> JSONResponse:
        return JSONResponse({"ok": True})

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.cookies.set(test_settings.session_cookie_name, "missing-session")
        response = await client.get("/assets/app.js")

    assert response.status_code == 200
    assert "set-cookie" not in response.headers


async def test_middleware_does_not_reissue_a_fresh_document_cookie(test_settings: Settings) -> None:
    store = MemorySessionStore()
    session_id = await store.create(new_session("member", user_id=1, session_epoch=1), 3600)
    app = FastAPI()
    app.state.settings = test_settings
    app.state.session_store = store
    app.add_middleware(SessionMiddleware)

    @app.get("/")
    async def document() -> Response:
        return Response(content=b"<html></html>", media_type="text/html")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.cookies.set(test_settings.session_cookie_name, session_id)
        response = await client.get("/")

    assert response.status_code == 200
    assert "set-cookie" not in response.headers


async def test_middleware_reissues_the_cookie_on_a_document(test_settings: Settings) -> None:
    store = MemorySessionStore()
    session_id = await _stale_member_session(store, test_settings)
    app = FastAPI()
    app.state.settings = test_settings
    app.state.session_store = store
    app.add_middleware(SessionMiddleware)

    @app.get("/")
    async def document() -> Response:
        return Response(content=b"<html></html>", media_type="text/html")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.cookies.set(test_settings.session_cookie_name, session_id)
        response = await client.get("/")

    assert response.status_code == 200
    assert response.cookies.get(test_settings.session_cookie_name) == session_id
    assert response.cookies.get(test_settings.csrf_cookie_name) is None


async def test_middleware_applies_an_explicit_clear(test_settings: Settings) -> None:
    store = MemorySessionStore()
    session_id = await store.create(new_session("member", user_id=1, session_epoch=1), 3600)
    app = FastAPI()
    app.state.settings = test_settings
    app.state.session_store = store
    app.add_middleware(SessionMiddleware)

    @app.post("/api/logout")
    async def logout(request: Request) -> JSONResponse:
        request_session(request).clear()
        return JSONResponse({"ok": True}, status_code=204)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.cookies.set(test_settings.session_cookie_name, session_id)
        response = await client.post("/api/logout")

    headers = [header.lower() for header in response.headers.get_list("set-cookie")]
    session_headers = [header for header in headers if header.startswith(f"{test_settings.session_cookie_name}=")]
    csrf_headers = [header for header in headers if header.startswith(f"{test_settings.csrf_cookie_name}=")]
    assert len(session_headers) == 1
    assert len(csrf_headers) == 1
    assert all("max-age=0" in header for header in session_headers + csrf_headers)


async def test_middleware_does_not_clear_on_a_304(test_settings: Settings) -> None:
    store = MemorySessionStore()
    app = FastAPI()
    app.state.settings = test_settings
    app.state.session_store = store
    app.add_middleware(SessionMiddleware)

    @app.get("/api/thing")
    async def thing(request: Request) -> Response:
        request_session(request).clear()
        return Response(status_code=304, media_type="application/json")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/thing")

    assert "set-cookie" not in response.headers


async def test_middleware_does_not_clear_on_an_asset(test_settings: Settings) -> None:
    store = MemorySessionStore()
    app = FastAPI()
    app.state.settings = test_settings
    app.state.session_store = store
    app.add_middleware(SessionMiddleware)

    @app.get("/assets/app.js")
    async def asset(request: Request) -> JSONResponse:
        request_session(request).clear()
        return JSONResponse({"ok": True})

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/assets/app.js")

    assert "set-cookie" not in response.headers


async def test_middleware_prefers_an_issued_session_over_a_stale_cookie(test_settings: Settings) -> None:
    store = MemorySessionStore()
    replacement_id = await store.create(new_session("anonymous"), 3600)
    replacement = await store.get(replacement_id)
    assert replacement is not None
    app = FastAPI()
    app.state.settings = test_settings
    app.state.session_store = store
    app.add_middleware(SessionMiddleware)

    @app.get("/")
    async def document(request: Request) -> Response:
        request_session(request).issue(replacement_id, replacement)
        return Response(content=b"<html></html>", media_type="text/html")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        client.cookies.set(test_settings.session_cookie_name, "missing-session")
        response = await client.get("/")

    cookies = response.headers.get_list("set-cookie")
    assert any(header.startswith(f"{test_settings.session_cookie_name}={replacement_id}") for header in cookies)
    assert not any(header.lower().startswith(f'{test_settings.session_cookie_name}="') for header in cookies)
