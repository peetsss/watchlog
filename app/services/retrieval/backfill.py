import logging
from collections.abc import Callable
from typing import Final

from sqlalchemy import bindparam, select, text
from sqlalchemy.orm import Session

from app.models.movie import Movie

logger = logging.getLogger(__name__)

DEFAULT_BATCH_SIZE: Final[int] = 2000


class RetrievalBackfillError(RuntimeError):
    def __init__(self, message: str, *, processed: int, failed_batches: int) -> None:
        super().__init__(message)
        self.processed = processed
        self.failed_batches = failed_batches


UPDATE_BATCH = text(
    r"""
    UPDATE movies SET
        search_vector = movies_search_document(
            title,
            original_title,
            actors,
            director,
            keywords,
            description
        ),
        genres_arr = CASE
            WHEN genres IS NULL OR btrim(genres) = '' THEN NULL
            ELSE regexp_split_to_array(genres, '\s*,\s*')
        END,
        release_year = EXTRACT(YEAR FROM release_date)::smallint
    WHERE id IN :ids
    """
).bindparams(bindparam("ids", expanding=True))


def backfill_retrieval_fields(
    session: Session,
    *,
    batch_size: int = DEFAULT_BATCH_SIZE,
    limit: int | None = None,
    progress: Callable[[int], None] | None = None,
    fail_fast: bool = False,
) -> int:
    if batch_size <= 0:
        raise ValueError(f"batch_size must be positive, got {batch_size}")
    if limit is not None and limit < 0:
        raise ValueError(f"limit must not be negative, got {limit}")

    processed = 0
    failed_batches = 0
    last_error: Exception | None = None
    cursor = 0
    while limit is None or processed < limit:
        remaining = batch_size if limit is None else min(batch_size, limit - processed)
        ids = list(
            session.scalars(
                select(Movie.id)
                .where(Movie.search_vector.is_(None), Movie.id > cursor)
                .order_by(Movie.id)
                .limit(remaining)
            )
        )
        if not ids:
            break
        cursor = ids[-1]
        try:
            result = session.execute(UPDATE_BATCH, {"ids": ids})
            session.commit()
        except Exception as exc:
            session.rollback()
            if fail_fast:
                raise
            failed_batches += 1
            last_error = exc
            logger.exception(
                "retrieval backfill batch failed",
                extra={"batch_movies": len(ids), "first_id": ids[0], "last_id": ids[-1]},
            )
            continue
        count = int(result.rowcount or 0)
        processed += count
        if progress is not None:
            progress(processed)
    if failed_batches:
        raise RetrievalBackfillError(
            f"retrieval backfill: {failed_batches} batch(es) failed",
            processed=processed,
            failed_batches=failed_batches,
        ) from last_error
    return processed
