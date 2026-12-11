from typing import Final

from sqlalchemy import Select, literal, select

from app.models.embedding import MovieEmbedding
from app.models.movie import Movie
from app.services.vector_index import embedding_matches

from .filters import SearchFilters
from .lexical import apply_filters

CANDIDATE_LIMIT: Final[int] = 100


def build_vector_statement(
    query_vector: list[float],
    filters: SearchFilters,
    *,
    model: str,
    model_digest: str,
    limit: int = CANDIDATE_LIMIT,
) -> Select[tuple[Movie, float]]:
    distance = MovieEmbedding.embedding.cosine_distance(query_vector)
    score = (literal(1.0) - distance).label("score")
    statement = (
        select(Movie, score)
        .join(MovieEmbedding, MovieEmbedding.movie_id == Movie.id)
        .where(*embedding_matches(model, model_digest, len(query_vector)))
    )
    statement = apply_filters(statement, filters)
    return statement.order_by(distance, Movie.id).limit(limit)
