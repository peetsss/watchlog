from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.tmdb import AsyncMovieClient
from app.core.config import Settings
from app.core.errors import AppError
from app.models.movie import Movie
from app.schemas.movies import MovieDetail
from app.services.identity import Viewer
from app.services.viewer_session import viewer_region
from app.services.watch_providers import get_watch_availability


async def get_movie_detail(
    db: AsyncSession,
    movie_id: int,
    viewer: Viewer,
    settings: Settings,
    client: AsyncMovieClient,
    *,
    refresh: bool = True,
) -> MovieDetail:
    movie = await db.get(Movie, movie_id)
    if movie is None:
        raise AppError("Movie not found.", code="not_found", status_code=404)
    region = viewer_region(viewer, settings)
    watch = await get_watch_availability(
        db,
        movie,
        region,
        settings.watch_provider_ttl_seconds,
        client,
        refresh=refresh,
    )
    return MovieDetail.model_validate(movie).model_copy(update={"watch": watch})
