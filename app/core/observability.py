import sentry_sdk
from sentry_sdk.integrations.celery import CeleryIntegration
from sentry_sdk.integrations.fastapi import FastApiIntegration

from app import __version__
from app.core.config import Settings
from app.core.redaction import redact_breadcrumb, redact_event


def _scrub_event(event: dict[str, object], hint: dict[str, object]) -> dict[str, object]:
    try:
        return redact_event(event)
    except Exception:
        return event


def _scrub_breadcrumb(crumb: dict[str, object], hint: dict[str, object]) -> dict[str, object]:
    try:
        return redact_breadcrumb(crumb)
    except Exception:
        return crumb


def init_sentry(settings: Settings) -> None:
    dsn = settings.sentry_dsn.get_secret_value()
    if not dsn:
        return
    sentry_sdk.init(
        dsn=dsn,
        environment=settings.env,
        release=__version__,
        send_default_pii=False,
        max_request_body_size="never",
        before_send=_scrub_event,
        before_breadcrumb=_scrub_breadcrumb,
        traces_sample_rate=0.0,
        integrations=[FastApiIntegration(), CeleryIntegration()],
    )
