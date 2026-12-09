import logging

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import Settings
from app.core.sessions import clear_auth_cookies, set_session_cookie
from app.services.session_service import SessionRefresh, SessionService

logger = logging.getLogger(__name__)


def _sets_session_cookie(response: Response, cookie_name: str) -> bool:
    prefix = f"{cookie_name}="
    return any(header.lower().startswith(prefix.lower()) for header in response.headers.getlist("set-cookie"))


def _should_write_auth_cookies(request: Request, response: Response) -> bool:
    if response.status_code == 304 or request.url.path.startswith("/assets/"):
        return False
    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    return content_type in {"text/html", "application/json"}


def _sets_auth_cookie(response: Response, settings: Settings) -> bool:
    return _sets_session_cookie(response, settings.session_cookie_name) or _sets_session_cookie(
        response, settings.csrf_cookie_name
    )


class SessionMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        settings: Settings = request.app.state.settings
        service: SessionService = getattr(request.app.state, "session_service", None) or SessionService(
            request.app.state.session_store,
            settings,
        )
        request.state.session = None
        request.state.session_id = None
        request.state.session_revoked = False
        request.state.session_refreshed = False

        session_id = request.cookies.get(settings.session_cookie_name)
        if session_id:
            load_failed = False
            try:
                data = await service.load(session_id)
            except Exception:
                logger.warning("Failed to load the session", exc_info=True)
                data = None
                load_failed = True
            if data is None and not load_failed:
                request.state.session_revoked = True
            elif data is not None:
                request.state.session = data
                request.state.session_id = session_id
                try:
                    result = await service.refresh(session_id, data)
                except Exception:
                    logger.warning("Failed to refresh the session", exc_info=True)
                    result = SessionRefresh(data, False)
                if result is None:
                    request.state.session = None
                    request.state.session_id = None
                    request.state.session_revoked = True
                else:
                    request.state.session = result.data
                    request.state.session_refreshed = result.refreshed

        response = await call_next(request)
        if getattr(request.state, "session_revoked", False):
            if _should_write_auth_cookies(request, response) and not _sets_auth_cookie(response, settings):
                clear_auth_cookies(response, settings)
            return response
        session = getattr(request.state, "session", None)
        active_id = getattr(request.state, "session_id", None)
        if (
            session is not None
            and active_id is not None
            and getattr(request.state, "session_refreshed", False)
            and _should_write_auth_cookies(request, response)
            and not _sets_session_cookie(response, settings.session_cookie_name)
        ):
            set_session_cookie(response, active_id, session, settings)
        return response
