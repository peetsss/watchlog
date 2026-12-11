from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.clients.resend import EmailMessage, MailError
from app.core.config import Settings
from app.models.email import EmailOutbox
from app.services.email_outbox import Completion, EmailOutboxLifecycle, utcnow
from app.tasks.email import (
    MAX_SEND_ATTEMPTS,
    QUEUED_LEASE_SECONDS,
    dispatch_email_outbox,
    send_email,
)
from app.workers.runtime import dispose_worker_runtime, get_worker_runtime, init_worker_runtime


def _mark_sent(sessionmaker: sessionmaker[Session], outbox_id: int, attempts: int) -> None:
    EmailOutboxLifecycle(sessionmaker).complete(Completion(outbox_id, attempts), utcnow())


def _mark_failed_or_retry(
    sessionmaker: sessionmaker[Session],
    outbox_id: int,
    attempts: int,
    error: str,
    *,
    retryable: bool,
) -> None:
    EmailOutboxLifecycle(sessionmaker).fail(
        Completion(outbox_id, attempts),
        error,
        retryable=retryable,
        now=utcnow(),
    )


class FakeMailer:
    def __init__(self) -> None:
        self.messages: list[EmailMessage] = []

    def send(self, message: EmailMessage) -> None:
        self.messages.append(message)


def _outbox_row() -> EmailOutbox:
    return EmailOutbox(
        template="verify_email",
        recipient="alice@example.com",
        payload={
            "username": "alice",
            "public_url": "https://watchlog.example",
            "token": "token-123",
        },
        status="pending",
        attempts=0,
        next_attempt_at=datetime.now(UTC),
    )


def test_send_email_marks_a_message_as_sent(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    init_worker_runtime(test_settings)
    mailer = FakeMailer()
    monkeypatch.setattr("app.tasks.email.build_mailer", lambda _: mailer)
    row = _outbox_row()
    sync_session.add(row)
    sync_session.commit()

    try:
        send_email.apply(args=[row.id])
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert stored is not None
    assert stored.status == "sent"
    assert stored.sent_at is not None
    assert stored.payload == {}
    assert mailer.messages[0].to == "alice@example.com"
    assert "token-123" in mailer.messages[0].text


def test_send_email_schedules_a_retry_for_transient_failures(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    init_worker_runtime(test_settings)

    class FailingMailer:
        def send(self, _: EmailMessage) -> None:
            raise MailError("provider unavailable", retryable=True)

    monkeypatch.setattr("app.tasks.email.build_mailer", lambda _: FailingMailer())
    row = _outbox_row()
    sync_session.add(row)
    sync_session.commit()

    try:
        send_email.apply(args=[row.id])
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert stored is not None
    assert stored.status == "pending"
    assert stored.attempts == 1
    assert stored.last_error == "provider unavailable"
    assert stored.next_attempt_at > datetime.now(UTC)


def test_dispatch_marks_rows_queued_and_enqueues_them(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    init_worker_runtime(test_settings)
    enqueued: list[int] = []
    monkeypatch.setattr("app.tasks.email.send_email.delay", lambda outbox_id: enqueued.append(outbox_id))
    row = _outbox_row()
    sync_session.add(row)
    sync_session.commit()

    try:
        count = dispatch_email_outbox.apply().get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert count == 1
    assert stored is not None
    assert stored.status == "queued"
    assert stored.next_attempt_at >= datetime.now(UTC) + timedelta(seconds=QUEUED_LEASE_SECONDS - 1)
    assert stored.attempts == 0
    assert enqueued == [row.id]


def test_late_failure_does_not_overwrite_a_completed_row(
    sync_session: Session,
    test_settings: Settings,
) -> None:
    init_worker_runtime(test_settings)
    row = _outbox_row()
    row.status = "sent"
    row.attempts = 2
    row.payload = {}
    sync_session.add(row)
    sync_session.commit()

    try:
        _mark_failed_or_retry(get_worker_runtime().sessionmaker, row.id, 2, "late failure", retryable=True)
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert stored is not None
    assert stored.status == "sent"
    assert stored.last_error is None


def test_stale_attempt_number_cannot_record_a_failure(
    sync_session: Session,
    test_settings: Settings,
) -> None:
    init_worker_runtime(test_settings)
    row = _outbox_row()
    row.status = "sending"
    row.attempts = 2
    row.next_attempt_at = datetime(2026, 1, 1, tzinfo=UTC)
    sync_session.add(row)
    sync_session.commit()

    try:
        _mark_failed_or_retry(get_worker_runtime().sessionmaker, row.id, 1, "stale failure", retryable=True)
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert stored is not None
    assert stored.status == "sending"
    assert stored.attempts == 2
    assert stored.last_error is None
    assert stored.next_attempt_at == datetime(2026, 1, 1, tzinfo=UTC)


def test_same_attempt_cannot_mark_an_already_sent_row_again(
    sync_session: Session,
    test_settings: Settings,
) -> None:
    init_worker_runtime(test_settings)
    row = _outbox_row()
    row.status = "sent"
    row.attempts = 2
    row.sent_at = datetime(2026, 1, 1, tzinfo=UTC)
    sync_session.add(row)
    sync_session.commit()
    payload = dict(row.payload)

    try:
        _mark_sent(get_worker_runtime().sessionmaker, row.id, 2)
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert stored is not None
    assert stored.status == "sent"
    assert stored.sent_at == datetime(2026, 1, 1, tzinfo=UTC)
    assert stored.payload == payload


def test_stale_attempt_number_cannot_mark_a_sending_row_sent(
    sync_session: Session,
    test_settings: Settings,
) -> None:
    init_worker_runtime(test_settings)
    row = _outbox_row()
    row.status = "sending"
    row.attempts = 3
    sync_session.add(row)
    sync_session.commit()
    payload = dict(row.payload)

    try:
        _mark_sent(get_worker_runtime().sessionmaker, row.id, 2)
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert stored is not None
    assert stored.status == "sending"
    assert stored.sent_at is None
    assert stored.payload == payload


def test_send_fails_a_row_at_the_attempt_ceiling(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    init_worker_runtime(test_settings)
    mailer = FakeMailer()
    monkeypatch.setattr("app.tasks.email.build_mailer", lambda _: mailer)
    row = _outbox_row()
    row.status = "queued"
    row.attempts = MAX_SEND_ATTEMPTS
    row.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
    sync_session.add(row)
    sync_session.commit()

    try:
        send_email.apply(args=[row.id])
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert stored is not None
    assert stored.status == "failed"
    assert stored.attempts == MAX_SEND_ATTEMPTS
    assert stored.last_error == "Retry limit reached"
    assert mailer.messages == []


def test_live_final_attempt_is_not_failed_by_a_duplicate_task(
    sync_session: Session,
    test_settings: Settings,
) -> None:
    init_worker_runtime(test_settings)
    row = _outbox_row()
    row.status = "sending"
    row.attempts = MAX_SEND_ATTEMPTS
    row.next_attempt_at = datetime.now(UTC) + timedelta(seconds=60)
    sync_session.add(row)
    sync_session.commit()

    try:
        send_email.apply(args=[row.id]).get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert stored is not None
    assert stored.status == "sending"
    assert stored.attempts == MAX_SEND_ATTEMPTS
    assert stored.last_error is None


def test_expired_final_sending_attempt_is_failed(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    init_worker_runtime(test_settings)
    mailer = FakeMailer()
    monkeypatch.setattr("app.tasks.email.build_mailer", lambda _: mailer)
    row = _outbox_row()
    row.status = "sending"
    row.attempts = MAX_SEND_ATTEMPTS
    row.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
    sync_session.add(row)
    sync_session.commit()

    try:
        send_email.apply(args=[row.id]).get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert stored is not None
    assert stored.status == "failed"
    assert stored.last_error == "Retry limit reached"
    assert mailer.messages == []


def test_queued_live_lease_is_sent_immediately(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    init_worker_runtime(test_settings)
    mailer = FakeMailer()
    monkeypatch.setattr("app.tasks.email.build_mailer", lambda _: mailer)
    row = _outbox_row()
    row.status = "queued"
    row.next_attempt_at = datetime.now(UTC) + timedelta(seconds=QUEUED_LEASE_SECONDS)
    sync_session.add(row)
    sync_session.commit()

    try:
        send_email.apply(args=[row.id]).get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert stored is not None
    assert stored.status == "sent"
    assert len(mailer.messages) == 1


def test_queued_late_success_is_recorded(
    sync_session: Session,
    test_settings: Settings,
) -> None:
    init_worker_runtime(test_settings)
    row = _outbox_row()
    row.status = "queued"
    row.attempts = 2
    row.next_attempt_at = datetime.now(UTC) + timedelta(seconds=QUEUED_LEASE_SECONDS)
    sync_session.add(row)
    sync_session.commit()

    try:
        _mark_sent(get_worker_runtime().sessionmaker, row.id, 2)
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert stored is not None
    assert stored.status == "sent"
    assert stored.sent_at is not None
    assert stored.payload == {}


def test_pending_late_success_is_recorded(
    sync_session: Session,
    test_settings: Settings,
) -> None:
    init_worker_runtime(test_settings)
    row = _outbox_row()
    row.status = "pending"
    row.attempts = 2
    row.next_attempt_at = datetime.now(UTC) + timedelta(seconds=30)
    sync_session.add(row)
    sync_session.commit()

    try:
        _mark_sent(get_worker_runtime().sessionmaker, row.id, 2)
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert stored is not None
    assert stored.status == "sent"
    assert stored.sent_at is not None


def test_failed_row_ignores_late_success(
    sync_session: Session,
    test_settings: Settings,
) -> None:
    init_worker_runtime(test_settings)
    row = _outbox_row()
    row.status = "failed"
    row.attempts = 2
    row.last_error = "provider rejected the message"
    sync_session.add(row)
    sync_session.commit()
    payload = dict(row.payload)

    try:
        _mark_sent(get_worker_runtime().sessionmaker, row.id, 2)
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert stored is not None
    assert stored.status == "failed"
    assert stored.sent_at is None
    assert stored.payload == payload
    assert stored.last_error == "provider rejected the message"


def test_queued_late_success_with_a_newer_attempt_is_ignored(
    sync_session: Session,
    test_settings: Settings,
) -> None:
    init_worker_runtime(test_settings)
    row = _outbox_row()
    row.status = "queued"
    row.attempts = 3
    row.next_attempt_at = datetime(2026, 1, 1, tzinfo=UTC)
    sync_session.add(row)
    sync_session.commit()
    payload = dict(row.payload)

    try:
        _mark_sent(get_worker_runtime().sessionmaker, row.id, 2)
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert stored is not None
    assert stored.status == "queued"
    assert stored.sent_at is None
    assert stored.payload == payload


def test_dispatch_skips_a_queued_row_with_a_live_lease(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    init_worker_runtime(test_settings)
    enqueued: list[int] = []
    monkeypatch.setattr("app.tasks.email.send_email.delay", lambda outbox_id: enqueued.append(outbox_id))
    row = _outbox_row()
    row.status = "queued"
    row.next_attempt_at = datetime.now(UTC) + timedelta(seconds=QUEUED_LEASE_SECONDS)
    sync_session.add(row)
    sync_session.commit()

    try:
        count = dispatch_email_outbox.apply().get()
    finally:
        dispose_worker_runtime()

    assert count == 0
    assert enqueued == []


def test_dispatch_returns_a_row_to_pending_when_enqueue_fails(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    init_worker_runtime(test_settings)

    def fail(_: int) -> None:
        raise RuntimeError("broker unavailable")

    monkeypatch.setattr("app.tasks.email.send_email.delay", fail)
    row = _outbox_row()
    sync_session.add(row)
    sync_session.commit()

    try:
        count = dispatch_email_outbox.apply().get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert count == 1
    assert stored is not None
    assert stored.status == "pending"
    assert stored.next_attempt_at > datetime.now(UTC)


def test_send_skips_a_pending_retry(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    init_worker_runtime(test_settings)
    mailer = FakeMailer()
    monkeypatch.setattr("app.tasks.email.build_mailer", lambda _: mailer)
    row = _outbox_row()
    row.status = "pending"
    row.attempts = 1
    row.next_attempt_at = datetime.now(UTC) + timedelta(seconds=30)
    sync_session.add(row)
    sync_session.commit()

    try:
        send_email.apply(args=[row.id])
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert stored is not None
    assert stored.status == "pending"
    assert stored.attempts == 1
    assert mailer.messages == []


def test_send_skips_a_live_leased_sending_row(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    init_worker_runtime(test_settings)
    mailer = FakeMailer()
    monkeypatch.setattr("app.tasks.email.build_mailer", lambda _: mailer)
    row = _outbox_row()
    row.status = "sending"
    row.attempts = 1
    row.next_attempt_at = datetime.now(UTC) + timedelta(minutes=5)
    sync_session.add(row)
    sync_session.commit()

    try:
        send_email.apply(args=[row.id])
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert stored is not None
    assert stored.status == "sending"
    assert stored.attempts == 1
    assert mailer.messages == []


def test_send_recovers_an_expired_sending_row(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    init_worker_runtime(test_settings)
    mailer = FakeMailer()
    monkeypatch.setattr("app.tasks.email.build_mailer", lambda _: mailer)
    row = _outbox_row()
    row.status = "sending"
    row.attempts = 1
    row.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
    sync_session.add(row)
    sync_session.commit()

    try:
        send_email.apply(args=[row.id])
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert stored is not None
    assert stored.status == "sent"
    assert stored.attempts == 2
    assert len(mailer.messages) == 1


def test_dispatch_recovers_an_abandoned_queued_row(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    init_worker_runtime(test_settings)
    enqueued: list[int] = []
    monkeypatch.setattr("app.tasks.email.send_email.delay", lambda outbox_id: enqueued.append(outbox_id))
    row = _outbox_row()
    row.status = "queued"
    row.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
    sync_session.add(row)
    sync_session.commit()

    try:
        count = dispatch_email_outbox.apply().get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert count == 1
    assert stored is not None
    assert stored.status == "queued"
    assert stored.next_attempt_at >= datetime.now(UTC) + timedelta(seconds=QUEUED_LEASE_SECONDS - 1)
    assert stored.attempts == 0
    assert enqueued == [row.id]


def test_dispatch_fails_a_recovered_row_at_the_attempt_ceiling(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    init_worker_runtime(test_settings)
    enqueued: list[int] = []
    monkeypatch.setattr("app.tasks.email.send_email.delay", lambda outbox_id: enqueued.append(outbox_id))
    row = _outbox_row()
    row.status = "queued"
    row.attempts = MAX_SEND_ATTEMPTS
    row.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
    sync_session.add(row)
    sync_session.commit()

    try:
        count = dispatch_email_outbox.apply().get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(EmailOutbox, row.id)
    assert count == 0
    assert stored is not None
    assert stored.status == "failed"
    assert stored.attempts == MAX_SEND_ATTEMPTS
    assert stored.last_error == "Retry limit reached"
    assert enqueued == []
