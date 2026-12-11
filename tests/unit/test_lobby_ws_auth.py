import pytest
from fastapi import FastAPI

from app.core.config import Settings
from app.core.sessions import MemorySessionStore, new_session
from app.realtime import ws_lobby
from app.services.session_service import SessionService


class FakeWebSocket:
    def __init__(self, app: FastAPI, session_id: str) -> None:
        self.app = app
        self.headers = {"cookie": f"wl_session={session_id}"}


async def test_websocket_auth_rejects_a_session_that_vanishes_on_refresh(
    app: FastAPI,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app.state.settings = test_settings
    app.state.session_store = MemorySessionStore()
    service = SessionService(app.state.session_store, test_settings)
    app.state.session_service = service
    data = new_session("member", user_id=1, session_epoch=1)
    session_id = await app.state.session_store.create(data, 60)
    websocket = FakeWebSocket(app, session_id)

    async def vanished(*args: object, **kwargs: object) -> None:
        return None

    monkeypatch.setattr(service, "refresh", vanished)

    assert await ws_lobby._authenticate(websocket) is None


async def test_websocket_auth_keeps_the_session_when_refresh_raises(
    app: FastAPI,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app.state.settings = test_settings
    app.state.session_store = MemorySessionStore()
    service = SessionService(app.state.session_store, test_settings)
    app.state.session_service = service
    data = new_session("member", user_id=1, session_epoch=1)
    session_id = await app.state.session_store.create(data, 60)
    websocket = FakeWebSocket(app, session_id)
    sentinel = object()

    class FakeSessionmaker:
        async def __aenter__(self) -> None:
            return None

        async def __aexit__(self, *args: object) -> None:
            return None

    app.state.sessionmaker = FakeSessionmaker

    async def failed_refresh(*args: object, **kwargs: object) -> None:
        raise RuntimeError("store unavailable")

    async def resolve(*args: object, **kwargs: object) -> object:
        return sentinel

    monkeypatch.setattr(service, "refresh", failed_refresh)
    monkeypatch.setattr(ws_lobby, "resolve_viewer", resolve)

    assert await ws_lobby._authenticate(websocket) is sentinel
