import pytest

from app.core.sessions import SessionData, new_session
from app.services.session_gateway import SessionGateway
from app.services.session_service import SessionRefresh, SessionService


class FakeSessionService(SessionService):
    def __init__(
        self,
        data: SessionData | None,
        *,
        refresh_result: SessionRefresh | None = None,
        refresh_error: bool = False,
    ) -> None:
        self.data = data
        self.refresh_result = refresh_result
        self.refresh_error = refresh_error
        self.loads: list[str] = []
        self.refreshes: list[str] = []

    async def load(self, session_id: str) -> SessionData | None:
        self.loads.append(session_id)
        return self.data

    async def refresh(self, session_id: str, data: SessionData) -> SessionRefresh | None:
        self.refreshes.append(session_id)
        if self.refresh_error:
            raise RuntimeError("store unavailable")
        return self.refresh_result


async def test_open_without_a_session_id_does_not_load() -> None:
    service = FakeSessionService(new_session("member", user_id=1, session_epoch=1))

    state = await SessionGateway(service).open(None)

    assert state.data is None
    assert state.revoked is False
    assert service.loads == []


async def test_open_marks_a_missing_session_as_revoked() -> None:
    service = FakeSessionService(None)

    state = await SessionGateway(service).open("session")

    assert state.data is None
    assert state.revoked is True


async def test_open_marks_a_session_that_cannot_refresh_as_revoked() -> None:
    data = new_session("member", user_id=1, session_epoch=1)
    service = FakeSessionService(data, refresh_result=None)

    state = await SessionGateway(service).open("session")

    assert state.data is None
    assert state.revoked is True


async def test_open_keeps_the_session_when_refresh_fails() -> None:
    data = new_session("member", user_id=1, session_epoch=1)
    service = FakeSessionService(data, refresh_error=True)

    state = await SessionGateway(service).open("session")

    assert state.data is data
    assert state.refreshed is False
    assert state.revoked is False


async def test_open_can_skip_refresh() -> None:
    data = new_session("member", user_id=1, session_epoch=1)
    service = FakeSessionService(data)

    state = await SessionGateway(service).open("session", refresh=False)

    assert state.data is data
    assert service.refreshes == []


@pytest.mark.parametrize("refreshed", [True, False])
async def test_open_returns_the_refreshed_data_and_session_id(refreshed: bool) -> None:
    loaded = new_session("member", user_id=1, session_epoch=1)
    refreshed_data = new_session("member", user_id=2, session_epoch=1)
    service = FakeSessionService(loaded, refresh_result=SessionRefresh(refreshed_data, refreshed))

    state = await SessionGateway(service).open("session")

    assert state.data is refreshed_data
    assert state.session_id == "session"
    assert state.refreshed is refreshed
