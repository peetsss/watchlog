from dataclasses import dataclass
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.embedding import MovieEmbedding
from app.models.movie import Movie
from app.services.embeddings import EMBED_DIMENSIONS

from .filters import SearchFilters
from .fusion import reciprocal_rank_fusion
from .lexical import build_browse_statement, build_lexical_statement
from .vector import CANDIDATE_LIMIT, build_vector_statement

DEFAULT_LIMIT: int = 20
MAX_LIMIT: int = 1000
SearchStrategy = Literal["lexical", "vector", "hybrid"]


@dataclass(frozen=True)
class SearchHit:
    movie: Movie
    score: float
    sources: tuple[str, ...]


class NoVectorCandidatesError(ValueError):
    pass


def _fuse(
    lexical_rows: list[tuple[Movie, float]],
    vector_rows: list[tuple[Movie, float]],
    limit: int,
) -> list[SearchHit]:
    movies: dict[int, Movie] = {}
    sources: dict[int, set[str]] = {}
    for name, rows in (("lexical", lexical_rows), ("vector", vector_rows)):
        for movie, _score in rows:
            movies[movie.id] = movie
            sources.setdefault(movie.id, set()).add(name)
    rankings = [
        [movie.id for movie, _score in lexical_rows],
        [movie.id for movie, _score in vector_rows],
    ]
    fused = reciprocal_rank_fusion([ranking for ranking in rankings if ranking])[:limit]
    return [
        SearchHit(movie=movies[movie_id], score=score, sources=tuple(sorted(sources[movie_id])))
        for movie_id, score in fused
    ]


async def _has_active_embeddings(db: AsyncSession, model: str, model_digest: str) -> bool:
    return bool(
        await db.scalar(
            select(MovieEmbedding.id)
            .where(MovieEmbedding.model == model, MovieEmbedding.model_digest == model_digest)
            .limit(1)
        )
    )


async def search(
    db: AsyncSession,
    text: str,
    filters: SearchFilters | None = None,
    *,
    query_vector: list[float] | None = None,
    strategy: SearchStrategy = "hybrid",
    model: str | None = None,
    model_digest: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> list[SearchHit]:
    if limit <= 0:
        raise ValueError("limit must be positive")
    if limit > MAX_LIMIT:
        raise ValueError(f"limit must not exceed {MAX_LIMIT}")
    if strategy not in {"lexical", "vector", "hybrid"}:
        raise ValueError(f"unsupported strategy: {strategy}")
    if query_vector is not None and len(query_vector) != EMBED_DIMENSIONS:
        raise ValueError(f"query_vector must have {EMBED_DIMENSIONS} dimensions")
    if query_vector is not None and (model is None or model_digest is None):
        raise ValueError("model and model_digest are required with a query vector")
    vector_ready = query_vector is not None and model is not None and model_digest is not None
    if strategy == "vector" and not vector_ready:
        raise ValueError("query_vector, model and model_digest are required for the vector strategy")

    resolved_filters = filters if filters is not None else SearchFilters()
    candidate_limit = max(CANDIDATE_LIMIT, limit) if strategy in {"vector", "hybrid"} and vector_ready else limit
    lexical_rows: list[tuple[Movie, float]] = []
    vector_rows: list[tuple[Movie, float]] = []
    if strategy in {"lexical", "hybrid"}:
        statement = (
            build_lexical_statement(text, resolved_filters, candidate_limit)
            if text.strip()
            else build_browse_statement(resolved_filters, candidate_limit)
        )
        lexical_rows = list((await db.execute(statement)).all())
    if strategy in {"vector", "hybrid"} and vector_ready:
        await db.execute(select(func.set_config("hnsw.ef_search", str(candidate_limit), True)))
        await db.execute(select(func.set_config("hnsw.iterative_scan", "strict_order", True)))
        statement = build_vector_statement(
            query_vector,
            resolved_filters,
            model=model,
            model_digest=model_digest,
            limit=candidate_limit,
        )
        vector_rows = list((await db.execute(statement)).all())

    if strategy == "lexical":
        return [SearchHit(movie, float(score), ("lexical",)) for movie, score in lexical_rows[:limit]]
    if strategy == "vector":
        return [SearchHit(movie, float(score), ("vector",)) for movie, score in vector_rows[:limit]]
    if not vector_ready:
        return [SearchHit(movie, float(score), ("lexical",)) for movie, score in lexical_rows[:limit]]
    if not vector_rows:
        if not await _has_active_embeddings(db, model, model_digest):
            raise NoVectorCandidatesError("no vector candidates for the active model and digest")
        return [SearchHit(movie, float(score), ("lexical",)) for movie, score in lexical_rows[:limit]]
    return _fuse(lexical_rows, vector_rows, limit)
