import logging

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import Settings
from app.core.sessions import SessionStore, clear_auth_cookies, set_session_cookie
from app.services.viewer_session import refresh_session

logger = logging.getLogger(__name__)


def _sets_session_cookie(response: Response, cookie_name: str) -> bool:
    prefix = f"{cookie_name}="
    return any(header.lower().startswith(prefix.lower()) for header in response.headers.getlist("set-cookie"))


class SessionMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        settings: Settings = request.app.state.settings
        store: SessionStore = request.app.state.session_store
        request.state.session = None
        request.state.session_id = None
        request.state.session_revoked = False

        session_id = request.cookies.get(settings.session_cookie_name)
        if session_id:
            try:
                data = await store.get(session_id)
            except Exception:
                logger.warning("Failed to load the session", exc_info=True)
                data = None
            if data is not None:
                request.state.session = data
                request.state.session_id = session_id
                try:
                    request.state.session = await refresh_session(store, session_id, data, settings)
                except Exception:
                    logger.warning("Failed to refresh the session", exc_info=True)

        response = await call_next(request)
        if getattr(request.state, "session_revoked", False):
            clear_auth_cookies(response, settings)
            return response
        session = getattr(request.state, "session", None)
        active_id = getattr(request.state, "session_id", None)
        if (
            session is not None
            and active_id is not None
            and not _sets_session_cookie(response, settings.session_cookie_name)
        ):
            set_session_cookie(response, active_id, session, settings)
        return response
