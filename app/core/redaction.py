import logging
import re
from collections.abc import Mapping

_TOKEN_QUERY = re.compile(r"(?i)\b(token|api_key|apikey|access_token|csrf|password)=([^&\s\"']+)")
_INVITE_PATH = re.compile(r"(?i)(/(?:api/group-invites|join/group)/)([^/?#\s\"']+)")
_BEARER = re.compile(r"(?i)\b(bearer\s+)([A-Za-z0-9._~+/=-]+)")
_SENSITIVE_NAMES = ("authorization", "cookie", "token", "key", "secret", "password")


def redact_text(value: str) -> str:
    value = _TOKEN_QUERY.sub(r"\1=[REDACTED]", value)
    value = _INVITE_PATH.sub(r"\1[REDACTED]", value)
    value = _BEARER.sub(r"\1[REDACTED]", value)
    return value


def redact_path(path: str) -> str:
    value = redact_text(path)
    return "".join(character if character.isprintable() else "?" for character in value)


def is_sensitive(name: str) -> bool:
    lowered = name.lower()
    return any(part in lowered for part in _SENSITIVE_NAMES)


def redact_value(name: str, value: object) -> object:
    return _redact_value(name, value, set())


def _redact_value(name: str, value: object, seen: set[int]) -> object:
    if is_sensitive(name):
        return "[REDACTED]"
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        if id(value) in seen:
            return "[REDACTED]"
        nested = seen | {id(value)}
        return {str(key): _redact_value(str(key), item, nested) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        if id(value) in seen:
            return "[REDACTED]"
        nested = seen | {id(value)}
        scrubbed = [_redact_value(name, item, nested) for item in value]
        return tuple(scrubbed) if isinstance(value, tuple) else scrubbed
    return value


def redact_mapping(values: Mapping[str, object]) -> dict[str, object]:
    return {str(name): redact_value(str(name), value) for name, value in values.items()}


def redact_headers(headers: object) -> object:
    if isinstance(headers, Mapping):
        return redact_mapping(headers)
    if isinstance(headers, list):
        scrubbed: list[object] = []
        for item in headers:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                name, value = item
                scrubbed.append((name, redact_value(str(name), value)))
            else:
                scrubbed.append(item)
        return scrubbed
    return headers


def redact_event(event: dict[str, object]) -> dict[str, object]:
    request = event.get("request")
    if isinstance(request, dict):
        request.pop("data", None)
        request.pop("cookies", None)
        if isinstance(request.get("url"), str):
            request["url"] = redact_path(request["url"])
        if isinstance(request.get("query_string"), str):
            request["query_string"] = redact_text(request["query_string"])
        if request.get("headers"):
            request["headers"] = redact_headers(request["headers"])
    logentry = event.get("logentry")
    if isinstance(logentry, dict):
        for field in ("message", "formatted"):
            if isinstance(logentry.get(field), str):
                logentry[field] = redact_text(logentry[field])
        params = logentry.get("params")
        if isinstance(params, Mapping):
            logentry["params"] = redact_mapping(params)
        elif isinstance(params, (list, tuple)):
            logentry["params"] = redact_value("params", params)
    exception = event.get("exception")
    if isinstance(exception, dict) and isinstance(exception.get("values"), list):
        for value in exception["values"]:
            if isinstance(value, dict) and isinstance(value.get("value"), str):
                value["value"] = redact_text(value["value"])
    return event


def redact_breadcrumb(crumb: dict[str, object]) -> dict[str, object]:
    message = crumb.get("message")
    if isinstance(message, str):
        crumb["message"] = redact_text(message)
    data = crumb.get("data")
    if isinstance(data, Mapping):
        crumb["data"] = redact_mapping(data)
    return crumb


class RedactSecretsFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            message = None
        if isinstance(message, str):
            redacted = redact_text(message)
            if redacted != message:
                record.msg = redacted
                record.args = ()
                return True
        if isinstance(record.msg, str):
            record.msg = redact_text(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(
                redact_mapping(arg) if isinstance(arg, Mapping) else redact_text(arg) if isinstance(arg, str) else arg
                for arg in record.args
            )
        elif isinstance(record.args, Mapping):
            record.args = redact_mapping(record.args)
        return True
