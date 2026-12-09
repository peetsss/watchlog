from dataclasses import dataclass
from typing import Literal

from starlette.requests import Request

from app.core.sessions import SessionData

CookieIntent = Literal["keep", "issue", "clear"]


@dataclass
class RequestSession:
    data: SessionData | None = None
    session_id: str | None = None
    refreshed: bool = False
    revoked: bool = False
    cookie_intent: CookieIntent = "keep"
    issued_session_id: str | None = None
    issued_data: SessionData | None = None

    def issue(self, session_id: str, data: SessionData) -> None:
        self.cookie_intent = "issue"
        self.issued_session_id = session_id
        self.issued_data = data

    def clear(self) -> None:
        self.cookie_intent = "clear"

    def revoke(self) -> None:
        self.revoked = True


def request_session(request: Request) -> RequestSession:
    record = getattr(request.state, "request_session", None)
    if record is None:
        record = RequestSession()
        request.state.request_session = record
    return record
