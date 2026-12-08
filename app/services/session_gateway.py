import logging
from dataclasses import dataclass

from app.core.sessions import SessionData
from app.services.session_service import SessionRefresh, SessionService

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SessionState:
    data: SessionData | None
    session_id: str | None
    refreshed: bool
    revoked: bool


class SessionGateway:
    def __init__(self, service: SessionService) -> None:
        self._service = service

    async def open(self, session_id: str | None, *, refresh: bool = True) -> SessionState:
        if session_id is None:
            return SessionState(data=None, session_id=None, refreshed=False, revoked=False)
        data = await self._service.load(session_id)
        if data is None:
            return SessionState(data=None, session_id=None, refreshed=False, revoked=True)
        if not refresh:
            return SessionState(data=data, session_id=session_id, refreshed=False, revoked=False)
        try:
            result = await self._service.refresh(session_id, data)
        except Exception:
            logger.warning("Failed to refresh the session", exc_info=True)
            result = SessionRefresh(data, False)
        if result is None:
            return SessionState(data=None, session_id=None, refreshed=False, revoked=True)
        return SessionState(
            data=result.data,
            session_id=session_id,
            refreshed=result.refreshed,
            revoked=False,
        )
