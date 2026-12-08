import logging
from dataclasses import dataclass
from typing import Protocol

from app.core.sessions import SessionData
from app.services.session_service import SessionRefresh

logger = logging.getLogger(__name__)


class SessionServiceLike(Protocol):
    async def load(self, session_id: str) -> SessionData | None: ...

    async def refresh(self, session_id: str, data: SessionData) -> SessionRefresh | None: ...


@dataclass(frozen=True)
class SessionState:
    data: SessionData | None
    session_id: str | None
    refreshed: bool
    revoked: bool


class SessionGateway:
    def __init__(self, service: SessionServiceLike) -> None:
        self._service = service

    async def open(self, session_id: str | None, *, refresh: bool = True) -> SessionState:
        if session_id is None:
            return SessionState(None, None, False, False)
        data = await self._service.load(session_id)
        if data is None:
            return SessionState(None, None, False, True)
        if not refresh:
            return SessionState(data, session_id, False, False)
        try:
            result = await self._service.refresh(session_id, data)
        except Exception:
            logger.warning("Failed to refresh the session", exc_info=True)
            result = SessionRefresh(data, False)
        if result is None:
            return SessionState(None, None, False, True)
        return SessionState(result.data, session_id, result.refreshed, False)
