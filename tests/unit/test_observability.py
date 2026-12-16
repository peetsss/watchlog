import pytest

from app.core.config import Settings
from app.core.observability import init_sentry


def test_init_sentry_is_a_noop_without_a_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr("app.core.observability.sentry_sdk.init", lambda **kwargs: calls.append(kwargs))

    init_sentry(Settings(_env_file=None))

    assert calls == []


def test_init_sentry_passes_the_configured_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr("app.core.observability.sentry_sdk.init", lambda **kwargs: calls.append(kwargs))

    init_sentry(Settings(_env_file=None, env="test", sentry_dsn="https://public@sentry.example/1"))

    assert calls[0]["dsn"] == "https://public@sentry.example/1"
    assert calls[0]["environment"] == "test"
    assert calls[0]["send_default_pii"] is False
    assert calls[0]["max_request_body_size"] == "never"


def test_scrub_event_removes_bodies_cookies_and_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr("app.core.observability.sentry_sdk.init", lambda **kwargs: calls.append(kwargs))
    init_sentry(Settings(_env_file=None, env="test", sentry_dsn="https://public@sentry.example/1"))

    scrub = calls[0]["before_send"]
    event = {
        "request": {
            "data": {"password": "secret"},
            "cookies": {"session": "secret"},
            "query_string": "token=query-secret",
            "headers": {
                "Authorization": "Bearer bearer-secret",
                "X-Session-Key": "plainvalue",
                "X-Test": "token=header-secret",
                "Accept": "application/json",
            },
        }
    }

    scrubbed = scrub(event, {})

    assert "data" not in scrubbed["request"]
    assert "cookies" not in scrubbed["request"]
    assert "query-secret" not in str(scrubbed)
    assert "bearer-secret" not in str(scrubbed)
    assert "header-secret" not in str(scrubbed)
    assert scrubbed["request"]["headers"]["Accept"] == "application/json"
    assert scrubbed["request"]["headers"]["X-Session-Key"] == "[REDACTED]"


def test_scrub_event_redacts_urls_messages_and_exception_values(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr("app.core.observability.sentry_sdk.init", lambda **kwargs: calls.append(kwargs))
    init_sentry(Settings(_env_file=None, env="test", sentry_dsn="https://public@sentry.example/1"))

    scrub = calls[0]["before_send"]
    event = {
        "request": {"url": "http://testserver/join/group/invite-secret"},
        "logentry": {
            "message": "failed with token=log-secret",
            "formatted": "failed with token=formatted-secret",
            "params": {"password": "hunter2"},
        },
        "exception": {"values": [{"value": "GET /api/group-invites/exception-secret"}]},
    }

    scrubbed = scrub(event, {})

    assert "invite-secret" not in str(scrubbed)
    assert "log-secret" not in str(scrubbed)
    assert "hunter2" not in str(scrubbed)
    assert "exception-secret" not in str(scrubbed)
    assert "formatted-secret" not in str(scrubbed)
    assert scrubbed["logentry"]["params"]["password"] == "[REDACTED]"


def test_scrub_breadcrumb_redacts_invite_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr("app.core.observability.sentry_sdk.init", lambda **kwargs: calls.append(kwargs))
    init_sentry(Settings(_env_file=None, env="test", sentry_dsn="https://public@sentry.example/1"))

    scrub = calls[0]["before_breadcrumb"]
    crumb = {"message": "GET /join/group/invite-secret", "data": {"url": "/api/group-invites/other-secret"}}

    scrubbed = scrub(crumb, {})

    assert "invite-secret" not in str(scrubbed)
    assert "other-secret" not in str(scrubbed)
    assert "[REDACTED]" in scrubbed["message"]


def test_scrub_breadcrumb_redacts_apikey_query_parameters(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr("app.core.observability.sentry_sdk.init", lambda **kwargs: calls.append(kwargs))
    init_sentry(Settings(_env_file=None, env="test", sentry_dsn="https://public@sentry.example/1"))

    scrub = calls[0]["before_breadcrumb"]
    crumb = {
        "message": "POST https://api.mdblist.com/tmdb/movie/?apikey=mdblist-secret",
        "data": {
            "url": "https://api.mdblist.com/tmdb/movie/?apikey=mdblist-secret",
            "http.query": "apikey=mdblist-secret&x=1",
        },
    }

    scrubbed = scrub(crumb, {})

    assert "mdblist-secret" not in str(scrubbed)
    assert "apikey=[REDACTED]" in scrubbed["data"]["url"]
    assert scrubbed["data"]["http.query"] == "apikey=[REDACTED]&x=1"


def test_scrub_breadcrumb_redacts_sensitive_named_data(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr("app.core.observability.sentry_sdk.init", lambda **kwargs: calls.append(kwargs))
    init_sentry(Settings(_env_file=None, env="test", sentry_dsn="https://public@sentry.example/1"))

    scrub = calls[0]["before_breadcrumb"]
    crumb = {"message": "submit", "data": {"password": "hunter2", "url": "/groups/1"}}

    scrubbed = scrub(crumb, {})

    assert scrubbed["data"]["password"] == "[REDACTED]"
    assert scrubbed["data"]["url"] == "/groups/1"


def test_scrubber_never_raises_on_unexpected_shapes(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr("app.core.observability.sentry_sdk.init", lambda **kwargs: calls.append(kwargs))
    init_sentry(Settings(_env_file=None, env="test", sentry_dsn="https://public@sentry.example/1"))

    event = {"request": "unexpected"}
    assert calls[0]["before_send"](event, {}) is event


def test_scrub_event_redacts_header_lists_by_name(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr("app.core.observability.sentry_sdk.init", lambda **kwargs: calls.append(kwargs))
    init_sentry(Settings(_env_file=None, env="test", sentry_dsn="https://public@sentry.example/1"))

    scrub = calls[0]["before_send"]
    event = {"request": {"headers": [["X-Session-Key", "plainvalue"], ["Accept", "application/json"]]}}

    scrubbed = scrub(event, {})

    assert scrubbed["request"]["headers"] == [
        ("X-Session-Key", "[REDACTED]"),
        ("Accept", "application/json"),
    ]


def test_scrub_breadcrumb_redacts_nested_named_data(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr("app.core.observability.sentry_sdk.init", lambda **kwargs: calls.append(kwargs))
    init_sentry(Settings(_env_file=None, env="test", sentry_dsn="https://public@sentry.example/1"))

    scrub = calls[0]["before_breadcrumb"]
    crumb = {"message": "submit", "data": {"request": {"token": "secret"}}}

    scrubbed = scrub(crumb, {})

    assert scrubbed["data"]["request"]["token"] == "[REDACTED]"
