import logging
import time
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Response, status

from app.api.deps import CurrentUser, LobbyViewer, QueryEmbeddingDep, SettingsDep, TMDBDep
from app.core.db import SessionDep
from app.core.errors import AppError
from app.core.rate_limit import rate_limit
from app.schemas.movies import MovieDetail, MovieSearchEnvelope, MovieSearchResult, SearchInteractionIn
from app.services.movies import attach_local_ids, get_movie_detail, movie_search_result
from app.services.retrieval import NoVectorCandidatesError, SearchFilters, search
from app.services.search_events import record_interaction, record_search

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/movies", tags=["movies"])
MediaFilter = Literal["all", "movie", "series"]


@router.get(
    "/search",
    response_model=MovieSearchEnvelope,
    dependencies=[Depends(rate_limit("movies.search", 60, 60, scope="viewer"))],
)
async def search_movies(
    q: Annotated[str, Query(min_length=1, max_length=200)],
    user: CurrentUser,
    db: SessionDep,
    settings: SettingsDep,
    tmdb: TMDBDep,
    embeddings: QueryEmbeddingDep,
    media_type: Annotated[MediaFilter, Query()] = "all",
    year: Annotated[int | None, Query(ge=1888, le=2100)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0, le=100)] = 0,
) -> MovieSearchEnvelope:
    query = " ".join(q.split())
    if not query:
        raise AppError("Search query must not be empty.", code="invalid_request", status_code=422)
    filters = SearchFilters(media_type=media_type, year_from=year, year_to=year)
    started = time.perf_counter()
    query_vector = await embeddings.get(query) if settings.embedding_query_enabled else None
    strategy = "hybrid" if query_vector is not None else "lexical"
    candidate_limit = max(limit + offset, 3)
    try:
        hits = await search(
            db,
            query,
            filters,
            query_vector=query_vector,
            strategy=strategy,
            model=settings.embedding_model,
            model_digest=settings.embedding_model_digest,
            limit=candidate_limit,
        )
    except NoVectorCandidatesError:
        logger.info("Dense retrieval has no active candidates; using lexical")
        strategy = "lexical"
        hits = await search(db, query, filters, strategy="lexical", limit=candidate_limit)

    page = hits[offset : offset + limit]
    results: list[MovieSearchResult] = [
        result for hit in page if (result := movie_search_result(hit.movie, source="local")) is not None
    ]
    if offset == 0 and len(hits) < 3:
        tmdb_results = await tmdb.search(query)
        if tmdb_results is not None:
            filtered = [
                item
                for item in tmdb_results
                if (media_type == "all" or item.media_type == media_type) and (year is None or item.year == str(year))
            ]
            seen = {(item.tmdb_id, item.media_type) for item in results}
            for item in await attach_local_ids(db, filtered):
                key = (item.tmdb_id, item.media_type)
                if key in seen:
                    continue
                results.append(item.model_copy(update={"source": "tmdb"}))
                seen.add(key)
    results = results[:limit]
    effective_strategy = strategy
    if hits:
        effective_strategy = "hybrid" if any("vector" in hit.sources for hit in hits) else "lexical"
    fallback = any(item.source == "tmdb" for item in results)
    latency_ms = int((time.perf_counter() - started) * 1000)
    await record_search(
        db,
        viewer_key=f"member:{user.id}",
        query=query,
        media_type=media_type,
        year=year,
        strategy=effective_strategy,
        result_movie_ids=[item.movie_id for item in results if item.movie_id is not None],
        result_count=len(results),
        used_tmdb_fallback=fallback,
        latency_ms=latency_ms,
    )
    return MovieSearchEnvelope(movies=results)


@router.post(
    "/search/events",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(rate_limit("movies.search_events", 120, 60, scope="viewer"))],
)
async def record_search_interaction(
    body: SearchInteractionIn,
    user: CurrentUser,
    db: SessionDep,
) -> Response:
    await record_interaction(
        db,
        viewer_key=f"member:{user.id}",
        event_type=body.event_type,
        query=body.query,
        movie_id=body.movie_id,
        tmdb_id=body.tmdb_id,
        media_type=body.media_type,
        position=body.position,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{movie_id}",
    response_model=MovieDetail,
    dependencies=[Depends(rate_limit("movies.detail", 60, 60, scope="viewer"))],
)
async def get_movie(
    movie_id: Annotated[int, Path(ge=1)],
    viewer: LobbyViewer,
    db: SessionDep,
    settings: SettingsDep,
    tmdb: TMDBDep,
) -> MovieDetail:
    return await get_movie_detail(db, movie_id, viewer, settings, tmdb)
