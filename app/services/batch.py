from collections.abc import Callable

from sqlalchemy.orm import Session


class BatchWriter:
    def __init__(
        self,
        session: Session,
        *,
        commit_every: int | None = None,
        on_commit: Callable[[], None] | None = None,
    ) -> None:
        self._session = session
        self._commit_every = commit_every
        self._on_commit = on_commit
        self._written = 0

    def advance(self, count: int = 1) -> None:
        previous = self._written
        self._written += count
        if self._commit_every is None:
            return
        if self._written // self._commit_every > previous // self._commit_every:
            self._commit()

    def finish(self) -> None:
        self._commit()

    def _commit(self) -> None:
        self._session.commit()
        if self._on_commit is not None:
            self._on_commit()
