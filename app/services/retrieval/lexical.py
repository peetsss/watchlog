from typing import Final

from sqlalchemy import ColumnElement, Select, case, func, or_, select

from app.models.movie import Movie

from .filters import SearchFilters

TS_RANK_WEIGHT: Final[float] = 4.0
TRIGRAM_WEIGHT: Final[float] = 2.0
EXACT_TITLE_WEIGHT: Final[float] = 3.0
PREFIX_WEIGHT: Final[float] = 1.5
POPULARITY_WEIGHT: Final[float] = 0.05


def normalize(text: str) -> str:
    return " ".join(text.split())


def escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def apply_filters(statement: Select, filters: SearchFilters) -> Select:
    statement = statement.where(Movie.adult.is_(False))
    if filters.media_type != "all":
        statement = statement.where(Movie.media_type == filters.media_type)
    if filters.genres:
        statement = statement.where(Movie.genres_arr.contains(list(filters.genres)))
    if filters.year_from is not None:
        statement = statement.where(Movie.release_year >= filters.year_from)
    if filters.year_to is not None:
        statement = statement.where(Movie.release_year <= filters.year_to)
    if filters.min_runtime is not None:
        statement = statement.where(Movie.runtime >= filters.min_runtime)
    if filters.max_runtime is not None:
        statement = statement.where(Movie.runtime <= filters.max_runtime)
    if filters.min_votes is not None:
        statement = statement.where(Movie.vote_count >= filters.min_votes)
    if filters.exclude_movie_ids:
        statement = statement.where(Movie.id.not_in(filters.exclude_movie_ids))
    return statement


def popularity_score() -> ColumnElement[float]:
    return func.ln(func.coalesce(Movie.vote_count, 0) + 1.0)


def build_browse_statement(filters: SearchFilters, limit: int) -> Select[tuple[Movie, float]]:
    score = popularity_score().label("score")
    statement = select(Movie, score)
    statement = apply_filters(statement, filters)
    return statement.order_by(
        score.desc(),
        Movie.popularity.desc().nullslast(),
        Movie.id,
    ).limit(limit)


def build_lexical_statement(text: str, filters: SearchFilters, limit: int) -> Select[tuple[Movie, float]]:
    query = normalize(text)
    if not query:
        return build_browse_statement(filters, limit)

    tsquery = func.websearch_to_tsquery("simple", func.unaccent(query))
    title_lower = func.lower(Movie.title)
    query_lower = func.lower(query)
    prefix_pattern = escape_like(query.lower()) + "%"
    score = (
        TS_RANK_WEIGHT * func.coalesce(func.ts_rank_cd(Movie.search_vector, tsquery), 0.0)
        + TRIGRAM_WEIGHT * func.similarity(Movie.title, query)
        + EXACT_TITLE_WEIGHT * case((title_lower == query_lower, 1.0), else_=0.0)
        + PREFIX_WEIGHT * case((title_lower.like(prefix_pattern, escape="\\"), 1.0), else_=0.0)
        + POPULARITY_WEIGHT * popularity_score()
    ).label("score")
    statement = select(Movie, score).where(
        or_(
            Movie.search_vector.op("@@")(tsquery),
            Movie.title.op("%")(query),
        )
    )
    statement = apply_filters(statement, filters)
    return statement.order_by(score.desc(), Movie.vote_count.desc().nullslast(), Movie.id).limit(limit)
