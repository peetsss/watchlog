import logging

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import Settings
from app.core.sessions import clear_auth_cookies, set_auth_cookies, set_session_cookie
from app.services.request_session import RequestSession
from app.services.session_gateway import SessionGateway, SessionState
from app.services.session_service import SessionService

logger = logging.getLogger(__name__)


def _should_write_auth_cookies(request: Request, response: Response) -> bool:
    if response.status_code == 304 or request.url.path.startswith("/assets/"):
        return False
    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    return content_type in {"text/html", "application/json"}


class SessionMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        settings: Settings = request.app.state.settings
        service: SessionService = getattr(request.app.state, "session_service", None) or SessionService(
            request.app.state.session_store,
            settings,
        )
        record = RequestSession()
        request.state.request_session = record

        try:
            state = await SessionGateway(service).open(request.cookies.get(settings.session_cookie_name) or None)
        except Exception:
            logger.warning("Failed to load the session", exc_info=True)
            state = SessionState(data=None, session_id=None, refreshed=False, revoked=False)
        record.data = state.data
        record.session_id = state.session_id
        record.revoked = state.revoked
        record.refreshed = state.refreshed

        response = await call_next(request)
        if response.status_code == 304 or request.url.path.startswith("/assets/"):
            return response
        if record.cookie_intent == "clear":
            clear_auth_cookies(response, settings)
            return response
        if not _should_write_auth_cookies(request, response):
            return response
        if record.cookie_intent == "issue" and record.issued_session_id is not None and record.issued_data is not None:
            set_auth_cookies(response, record.issued_session_id, record.issued_data, settings)
            return response
        if record.revoked:
            clear_auth_cookies(response, settings)
            return response
        if record.refreshed and record.session_id is not None and record.data is not None:
            set_session_cookie(response, record.session_id, record.data, settings)
        return response
