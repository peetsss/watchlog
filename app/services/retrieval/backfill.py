from collections.abc import Callable
from typing import Final

from sqlalchemy import text
from sqlalchemy.orm import Session

DEFAULT_BATCH_SIZE: Final[int] = 2000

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
    WHERE id IN (
        SELECT id FROM movies WHERE search_vector IS NULL ORDER BY id LIMIT :batch
    )
    """
)


def backfill_retrieval_fields(
    session: Session,
    *,
    batch_size: int = DEFAULT_BATCH_SIZE,
    limit: int | None = None,
    progress: Callable[[int], None] | None = None,
) -> int:
    if batch_size <= 0:
        raise ValueError(f"batch_size must be positive, got {batch_size}")
    if limit is not None and limit < 0:
        raise ValueError(f"limit must not be negative, got {limit}")

    processed = 0
    while limit is None or processed < limit:
        remaining = batch_size if limit is None else min(batch_size, limit - processed)
        result = session.execute(UPDATE_BATCH, {"batch": remaining})
        session.commit()
        count = int(result.rowcount or 0)
        if count == 0:
            break
        processed += count
        if progress is not None:
            progress(processed)
    return processed
