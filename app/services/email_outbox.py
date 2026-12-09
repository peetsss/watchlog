from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.models.email import EmailOutbox, EmailToken

DISPATCH_BATCH_SIZE = 20
MAX_SEND_ATTEMPTS = 8
QUEUED_LEASE_SECONDS = 60
SENDING_LEASE_SECONDS = 5 * 60
TOKEN_RETENTION_DAYS = 7
OUTBOX_RETENTION_DAYS = 30
RETRY_LIMIT_ERROR = "Retry limit reached"


@dataclass(frozen=True)
class DispatchBatch:
    outbox_ids: list[int]
    recovered: int


@dataclass(frozen=True)
class SendClaim:
    outbox_id: int
    template: str
    recipient: str
    payload: dict[str, object]
    attempts: int

    @property
    def completion(self) -> Completion:
        return Completion(self.outbox_id, self.attempts)


@dataclass(frozen=True)
class Completion:
    outbox_id: int
    attempts: int


def _retry_delay(attempts: int) -> timedelta:
    return timedelta(seconds=min(30 * (2 ** max(attempts - 1, 0)), 3600))


def claim_dispatch(session: Session, now: datetime, *, limit: int = DISPATCH_BATCH_SIZE) -> DispatchBatch:
    rows = list(
        session.scalars(
            select(EmailOutbox)
            .where(
                EmailOutbox.status.in_(("pending", "sending", "queued")),
                EmailOutbox.next_attempt_at <= now,
            )
            .order_by(EmailOutbox.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )
    recovered = 0
    outbox_ids: list[int] = []
    for row in rows:
        if row.status == "queued":
            recovered += 1
        if row.attempts >= MAX_SEND_ATTEMPTS:
            row.status = "failed"
            row.last_error = row.last_error or RETRY_LIMIT_ERROR
            continue
        row.status = "queued"
        row.next_attempt_at = now + timedelta(seconds=QUEUED_LEASE_SECONDS)
        outbox_ids.append(row.id)
    session.commit()
    return DispatchBatch(outbox_ids=outbox_ids, recovered=recovered)


def claim_send(session: Session, outbox_id: int, now: datetime) -> SendClaim | None:
    row = session.scalar(select(EmailOutbox).where(EmailOutbox.id == outbox_id).with_for_update())
    if row is None or row.status in {"sent", "failed"}:
        return None
    if row.status in {"pending", "sending"} and row.next_attempt_at > now:
        return None
    if row.attempts >= MAX_SEND_ATTEMPTS:
        row.status = "failed"
        row.last_error = row.last_error or RETRY_LIMIT_ERROR
        session.commit()
        return None
    row.status = "sending"
    row.attempts += 1
    row.next_attempt_at = now + timedelta(seconds=SENDING_LEASE_SECONDS)
    claim = SendClaim(
        outbox_id=row.id,
        template=row.template,
        recipient=row.recipient,
        payload=dict(row.payload),
        attempts=row.attempts,
    )
    session.commit()
    return claim


def return_to_pending(session: Session, outbox_id: int, now: datetime, *, delay_seconds: int = 30) -> None:
    row = session.scalar(select(EmailOutbox).where(EmailOutbox.id == outbox_id).with_for_update())
    if row is not None and row.status == "queued":
        row.status = "pending"
        row.next_attempt_at = now + timedelta(seconds=delay_seconds)
        session.commit()


def mark_sent(session: Session, outbox_id: int, attempts: int, now: datetime) -> None:
    row = session.scalar(select(EmailOutbox).where(EmailOutbox.id == outbox_id).with_for_update())
    if row is not None and row.status in {"pending", "sending", "queued"} and row.attempts == attempts:
        row.status = "sent"
        row.sent_at = now
        row.payload = {}
        row.last_error = None
        session.commit()


def mark_failed_or_retry(
    session: Session,
    outbox_id: int,
    attempts: int,
    error: str,
    *,
    retryable: bool,
    now: datetime,
) -> None:
    row = session.scalar(select(EmailOutbox).where(EmailOutbox.id == outbox_id).with_for_update())
    if row is None or row.status != "sending" or row.attempts != attempts:
        return
    if not retryable or attempts >= MAX_SEND_ATTEMPTS:
        row.status = "failed"
    else:
        row.status = "pending"
        row.next_attempt_at = now + _retry_delay(attempts)
    row.last_error = error
    session.commit()


def cleanup_outbox(session: Session, now: datetime) -> int:
    cutoff = now - timedelta(days=OUTBOX_RETENTION_DAYS)
    result = session.execute(
        delete(EmailOutbox).where(
            EmailOutbox.status.in_(("sent", "failed")),
            EmailOutbox.created_at < cutoff,
        )
    )
    session.commit()
    return int(result.rowcount or 0)


def cleanup_tokens(session: Session, now: datetime) -> int:
    cutoff = now - timedelta(days=TOKEN_RETENTION_DAYS)
    result = session.execute(
        delete(EmailToken).where(
            or_(EmailToken.expires_at < cutoff, EmailToken.consumed_at < cutoff),
        )
    )
    session.commit()
    return int(result.rowcount or 0)


def utcnow() -> datetime:
    return datetime.now(UTC)


class EmailOutboxLifecycle:
    def __init__(self, sessionmaker: sessionmaker[Session]) -> None:
        self._sessionmaker = sessionmaker

    def claim_batch(self, now: datetime, *, limit: int = DISPATCH_BATCH_SIZE) -> DispatchBatch:
        with self._sessionmaker() as session:
            return claim_dispatch(session, now, limit=limit)

    def claim_one(self, outbox_id: int, now: datetime) -> SendClaim | None:
        with self._sessionmaker() as session:
            return claim_send(session, outbox_id, now)

    def complete(self, completion: Completion, now: datetime) -> None:
        with self._sessionmaker() as session:
            mark_sent(session, completion.outbox_id, completion.attempts, now)

    def fail(self, completion: Completion, error: str, *, retryable: bool, now: datetime) -> None:
        with self._sessionmaker() as session:
            mark_failed_or_retry(
                session,
                completion.outbox_id,
                completion.attempts,
                error,
                retryable=retryable,
                now=now,
            )

    def requeue(self, outbox_id: int, now: datetime, *, delay_seconds: int = 30) -> None:
        with self._sessionmaker() as session:
            return_to_pending(session, outbox_id, now, delay_seconds=delay_seconds)

    def cleanup_outbox(self, now: datetime) -> int:
        with self._sessionmaker() as session:
            return cleanup_outbox(session, now)

    def cleanup_tokens(self, now: datetime) -> int:
        with self._sessionmaker() as session:
            return cleanup_tokens(session, now)
