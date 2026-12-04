from starlette.requests import Request
from starlette.responses import Response

from app.core.session_middleware import _should_write_auth_cookies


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
