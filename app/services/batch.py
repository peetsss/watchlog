from sqlalchemy.orm import Session


class BatchWriter:
    def __init__(self, session: Session, *, commit_every: int | None = None) -> None:
        self._session = session
        self._commit_every = commit_every
        self._written = 0

    def advance(self, count: int = 1) -> None:
        self._written += count
        if self._commit_every is not None and self._written % self._commit_every == 0:
            self._session.commit()

    def finish(self) -> None:
        self._session.commit()
