from sqlalchemy.orm import Session


class BatchWriter:
    def __init__(self, session: Session, *, commit_every: int | None = None) -> None:
        self._session = session
        self._commit_every = commit_every
        self._written = 0

    def advance(self, count: int = 1) -> None:
        previous = self._written
        self._written += count
        if self._commit_every is None:
            return
        if self._written // self._commit_every > previous // self._commit_every:
            self._session.commit()

    def finish(self) -> None:
        self._session.commit()
