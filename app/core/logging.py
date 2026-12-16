import json
import logging
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Final, Literal

from app.core.redaction import RedactSecretsFilter, redact_mapping

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
_HANDLER_NAME = "watchlog"
_TEXT_LOG_FORMAT = "%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s"
_STANDARD_RECORD_KEYS: Final[frozenset[str]] = frozenset(
    {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "message",
        "asctime",
        "taskName",
    }
)


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", "-"),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        extras = {
            key: value
            for key, value in record.__dict__.items()
            if key not in _STANDARD_RECORD_KEYS and key not in payload
        }
        payload.update(redact_mapping(extras))
        return json.dumps(payload, ensure_ascii=False, default=str)


@contextmanager
def run_logging(
    logger: logging.Logger,
    operation: str,
    *,
    warn_when_failed: bool = False,
    **fields: object,
) -> Iterator[dict[str, object]]:
    started = time.monotonic()
    logger.info("%s started", operation, extra=dict(fields))
    counters: dict[str, object] = {}
    try:
        yield counters
    except Exception:
        logger.exception(
            "%s failed",
            operation,
            extra={**fields, **counters, "duration_seconds": time.monotonic() - started},
        )
        raise
    suffix = ", ".join(f"{key}={value}" for key, value in counters.items())
    extra = {**fields, **counters, "duration_seconds": time.monotonic() - started}
    failed_count = counters.get("failed")
    level = logging.WARNING if warn_when_failed and isinstance(failed_count, int) and failed_count > 0 else logging.INFO
    if suffix:
        logger.log(level, "%s finished: %s", operation, suffix, extra=extra)
    else:
        logger.log(level, "%s finished", operation, extra=extra)


def configure_logging(level: str, log_format: Literal["text", "json"] = "text") -> None:
    root = logging.getLogger()
    formatter: logging.Formatter
    if log_format == "json":
        formatter = JsonFormatter()
    else:
        formatter = logging.Formatter(_TEXT_LOG_FORMAT)
    for handler in root.handlers:
        if handler.get_name() == _HANDLER_NAME:
            handler.setFormatter(formatter)
            if not any(isinstance(existing, RedactSecretsFilter) for existing in handler.filters):
                handler.addFilter(RedactSecretsFilter())
            root.setLevel(level.upper())
            _quiet_http_clients()
            return
    handler = logging.StreamHandler(sys.stdout)
    handler.set_name(_HANDLER_NAME)
    handler.setFormatter(formatter)
    handler.addFilter(RequestIdFilter())
    handler.addFilter(RedactSecretsFilter())
    root.addHandler(handler)
    root.setLevel(level.upper())
    _quiet_http_clients()


def _quiet_http_clients() -> None:
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
