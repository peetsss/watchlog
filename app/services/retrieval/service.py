from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.movie import Movie

from .filters import SearchFilters
from .lexical import build_browse_statement, build_lexical_statement

DEFAULT_LIMIT: int = 20


@dataclass(frozen=True)
class SearchHit:
    movie: Movie
    score: float


async def search(
    db: AsyncSession,
    text: str,
    filters: SearchFilters | None = None,
    *,
    limit: int = DEFAULT_LIMIT,
) -> list[SearchHit]:
    if limit <= 0:
        raise ValueError("limit must be positive")
    resolved_filters = filters if filters is not None else SearchFilters()
    statement = (
        build_lexical_statement(text, resolved_filters, limit)
        if text.strip()
        else build_browse_statement(resolved_filters, limit)
    )
    rows = (await db.execute(statement)).all()
    return [SearchHit(movie, float(score)) for movie, score in rows]
