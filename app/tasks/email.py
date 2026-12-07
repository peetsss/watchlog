import logging
from datetime import datetime

from sqlalchemy.orm import Session, sessionmaker

from app.celery_app import celery_app
from app.clients.resend import EmailMessage, MailError, build_mailer
from app.core.config import get_settings
from app.services import email_outbox
from app.services.email_outbox import (
    DISPATCH_BATCH_SIZE,
    MAX_SEND_ATTEMPTS,
    OUTBOX_RETENTION_DAYS,
    QUEUED_LEASE_SECONDS,
    RETRY_LIMIT_ERROR,
    SENDING_LEASE_SECONDS,
    TOKEN_RETENTION_DAYS,
)
from app.services.mail import render_email
from app.workers.runtime import get_worker_runtime

logger = logging.getLogger(__name__)

__all__ = [
    "DISPATCH_BATCH_SIZE",
    "MAX_SEND_ATTEMPTS",
    "OUTBOX_RETENTION_DAYS",
    "QUEUED_LEASE_SECONDS",
    "RETRY_LIMIT_ERROR",
    "SENDING_LEASE_SECONDS",
    "TOKEN_RETENTION_DAYS",
    "_mark_failed_or_retry",
    "_mark_sent",
    "cleanup_email_outbox",
    "cleanup_email_tokens",
    "dispatch_email_outbox",
    "send_email",
]


def _now() -> datetime:
    return email_outbox.utcnow()


@celery_app.task(name="watchlog.email.dispatch_outbox")
def dispatch_email_outbox() -> int:
    outbox = email_outbox.EmailOutboxLifecycle(get_worker_runtime().sessionmaker)
    batch = outbox.claim_batch(_now())

    if batch.recovered:
        logger.warning("Recovered %s abandoned queued email outbox rows", batch.recovered)

    for outbox_id in batch.outbox_ids:
        try:
            send_email.delay(outbox_id)
        except Exception:
            logger.exception("Failed to enqueue email outbox row %s", outbox_id)
            outbox.requeue(outbox_id, _now())
    return len(batch.outbox_ids)


@celery_app.task(name="watchlog.email.send")
def send_email(outbox_id: int) -> None:
    outbox = email_outbox.EmailOutboxLifecycle(get_worker_runtime().sessionmaker)
    claim = outbox.claim_one(outbox_id, _now())
    if claim is None:
        return

    try:
        subject, html, text = render_email(claim.template, claim.payload)
        mailer = build_mailer(get_settings())
        mailer.send(EmailMessage(to=claim.recipient, subject=subject, html=html, text=text))
    except MailError as exc:
        logger.exception("Email outbox row %s failed", outbox_id)
        outbox.fail(claim, str(exc), retryable=exc.retryable, now=_now())
        return
    except Exception as exc:
        logger.exception("Email outbox row %s could not be rendered or sent", outbox_id)
        outbox.fail(claim, str(exc), retryable=True, now=_now())
        return

    outbox.complete(claim, _now())


def _mark_sent(
    session_factory: sessionmaker[Session],
    outbox_id: int,
    attempts: int,
) -> None:
    with session_factory() as session:
        email_outbox.mark_sent(session, outbox_id, attempts, _now())


def _mark_failed_or_retry(
    session_factory: sessionmaker[Session],
    outbox_id: int,
    attempts: int,
    error: str,
    *,
    retryable: bool,
) -> None:
    with session_factory() as session:
        email_outbox.mark_failed_or_retry(
            session,
            outbox_id,
            attempts,
            error,
            retryable=retryable,
            now=_now(),
        )


@celery_app.task(name="watchlog.email.cleanup_tokens")
def cleanup_email_tokens() -> int:
    return email_outbox.EmailOutboxLifecycle(get_worker_runtime().sessionmaker).cleanup_tokens(_now())


@celery_app.task(name="watchlog.email.cleanup_outbox")
def cleanup_email_outbox() -> int:
    return email_outbox.EmailOutboxLifecycle(get_worker_runtime().sessionmaker).cleanup_outbox(_now())
