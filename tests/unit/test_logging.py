import json
import logging

import pytest

from app.core.logging import JsonFormatter, RequestIdFilter, configure_logging, request_id_var, run_logging
from app.core.redaction import RedactSecretsFilter


def test_json_formatter_includes_request_id() -> None:
    record = logging.LogRecord(
        name="watchlog.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="processed %s",
        args=("items",),
        exc_info=None,
    )
    token = request_id_var.set("request-123")
    try:
        RequestIdFilter().filter(record)
    finally:
        request_id_var.reset(token)

    payload = json.loads(JsonFormatter().format(record))

    assert payload["level"] == "INFO"
    assert payload["logger"] == "watchlog.test"
    assert payload["message"] == "processed items"
    assert payload["request_id"] == "request-123"


def test_json_formatter_passes_through_redacted_extras() -> None:
    record = logging.LogRecord(
        name="watchlog.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="run finished",
        args=(),
        exc_info=None,
    )
    record.processed = 10
    record.failed = 2
    record.duration_seconds = 1.5
    record.api_key = "supersecret"
    record.note = "token=abc123 done"

    payload = json.loads(JsonFormatter().format(record))

    assert payload["processed"] == 10
    assert payload["failed"] == 2
    assert payload["duration_seconds"] == 1.5
    assert payload["api_key"] == "[REDACTED]"
    assert payload["note"] == "token=[REDACTED] done"
    assert "pathname" not in payload
    assert "lineno" not in payload


def test_run_logging_emits_started_and_finished_with_counters(caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger("watchlog.test.run")

    with (
        caplog.at_level(logging.INFO, logger="watchlog.test.run"),
        run_logging(logger, "demo run", source="test") as counters,
    ):
        counters["processed"] = 3

    assert [record.getMessage() for record in caplog.records] == [
        "demo run started",
        "demo run finished: processed=3",
    ]
    finished = caplog.records[-1]
    assert finished.levelno == logging.INFO
    assert finished.processed == 3
    assert finished.duration_seconds >= 0
    assert finished.source == "test"


def test_run_logging_warns_when_failed_counter_is_positive(caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger("watchlog.test.run")

    with (
        caplog.at_level(logging.INFO, logger="watchlog.test.run"),
        run_logging(logger, "demo run", warn_when_failed=True) as counters,
    ):
        counters["failed"] = 2

    assert caplog.records[-1].levelno == logging.WARNING


def test_run_logging_stays_info_when_failed_counter_is_zero(caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger("watchlog.test.run")

    with (
        caplog.at_level(logging.INFO, logger="watchlog.test.run"),
        run_logging(logger, "demo run", warn_when_failed=True) as counters,
    ):
        counters["failed"] = 0

    assert caplog.records[-1].levelno == logging.INFO


def test_run_logging_logs_failure_and_reraises(caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger("watchlog.test.run")

    with caplog.at_level(logging.INFO, logger="watchlog.test.run"), pytest.raises(RuntimeError, match="boom"):
        with run_logging(logger, "demo run") as counters:
            counters["processed"] = 1
            raise RuntimeError("boom")

    failed = caplog.records[-1]
    assert failed.getMessage() == "demo run failed"
    assert failed.levelno == logging.ERROR
    assert failed.exc_info is not None
    assert failed.processed == 1


def test_configure_logging_installs_redaction_and_quiets_http_clients() -> None:
    httpx_logger = logging.getLogger("httpx")
    httpcore_logger = logging.getLogger("httpcore")
    previous = (httpx_logger.level, httpcore_logger.level)
    try:
        configure_logging("DEBUG")

        handler = next(handler for handler in logging.getLogger().handlers if handler.get_name() == "watchlog")
        assert any(isinstance(filter_, RedactSecretsFilter) for filter_ in handler.filters)
        assert httpx_logger.level == logging.WARNING
        assert httpcore_logger.level == logging.WARNING
    finally:
        httpx_logger.setLevel(previous[0])
        httpcore_logger.setLevel(previous[1])
