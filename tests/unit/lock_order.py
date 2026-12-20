from dataclasses import dataclass

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

LOCK_TABLES: tuple[tuple[str, str], ...] = (
    ("from users", "user"),
    ("from movies", "movie"),
    ("from guest_seen_entries", "guest_seen"),
    ("from guests", "guest"),
    ("from groups", "group"),
    ("from lobbies", "lobby"),
    ("from personal_entries", "personal"),
)


@dataclass(frozen=True)
class LockRecord:
    label: str
    statement: str
    params: tuple[object, ...] = ()


def labels(records: list[LockRecord]) -> list[str]:
    return [record.label for record in records]


def _describe(statement: object) -> tuple[str, tuple[object, ...]]:
    try:
        compiled = statement.compile(dialect=postgresql.dialect())
        text = str(compiled).lower()
        values: list[object] = []
        for value in compiled.params.values():
            if isinstance(value, (list, tuple)):
                values.extend(value)
            else:
                values.append(value)
        return text, tuple(values)
    except Exception:
        return str(statement).lower(), ()


def _record(records: list[LockRecord], statement: object) -> None:
    text, params = _describe(statement)
    if "for update" not in text:
        return
    for prefix, label in LOCK_TABLES:
        if prefix in text:
            records.append(LockRecord(label=label, statement=text, params=params))
            return


def record_async_locks(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> list[LockRecord]:
    records: list[LockRecord] = []
    original_execute = db_session.execute
    original_scalar = db_session.scalar

    async def execute(statement: object, *args: object, **kwargs: object) -> object:
        _record(records, statement)
        return await original_execute(statement, *args, **kwargs)

    async def scalar(statement: object, *args: object, **kwargs: object) -> object:
        _record(records, statement)
        return await original_scalar(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "execute", execute)
    monkeypatch.setattr(db_session, "scalar", scalar)
    return records


def record_sync_locks(session: Session, monkeypatch: pytest.MonkeyPatch) -> list[LockRecord]:
    records: list[LockRecord] = []
    original_execute = session.execute
    original_scalar = session.scalar
    original_scalars = session.scalars

    def execute(statement: object, *args: object, **kwargs: object) -> object:
        _record(records, statement)
        return original_execute(statement, *args, **kwargs)

    def scalar(statement: object, *args: object, **kwargs: object) -> object:
        _record(records, statement)
        return original_scalar(statement, *args, **kwargs)

    def scalars(statement: object, *args: object, **kwargs: object) -> object:
        _record(records, statement)
        return original_scalars(statement, *args, **kwargs)

    monkeypatch.setattr(session, "execute", execute)
    monkeypatch.setattr(session, "scalar", scalar)
    monkeypatch.setattr(session, "scalars", scalars)
    return records
