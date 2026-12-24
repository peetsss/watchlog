from datetime import UTC, datetime
from typing import Final, Literal

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.tmdb import BACKDROP_BASE_URL, POSTER_BASE_URL, AsyncMovieClient
from app.clients.tmdb_payload import as_date, as_dict, as_float, as_int, as_list, as_str, image_url, joined_names
from app.core.config import Settings
from app.core.errors import AppError
from app.models.movie import Movie
from app.schemas.movies import MovieDetail, MovieSearchResult
from app.services import locks
from app.services.get_or_create import get_or_create
from app.services.identity import Viewer
from app.services.viewer_session import viewer_region
from app.services.watch_providers import get_watch_availability


def credits_from_details(details: dict[str, object]) -> dict[str, str | None]:
    credits = as_dict(details.get("credits"))
    crew = as_list(credits.get("crew"))
    cast = as_list(credits.get("cast"))
    return {
        "director": joined_names([item for item in crew if isinstance(item, dict) and item.get("job") == "Director"]),
        "writers": joined_names(
            [item for item in crew if isinstance(item, dict) and item.get("job") in {"Writer", "Screenplay", "Story"}]
        ),
        "actors": joined_names(cast),
    }


def stamp_movie_signals(movie: Movie, refreshed_at: datetime) -> None:
    if movie.media_type == "movie":
        movie.signals_refreshed_at = refreshed_at


def needs_credit_refresh(movie: Movie) -> bool:
    return movie.director is None or movie.writers is None or movie.actors is None


def apply_credits_from_details(movie: Movie, details: dict[str, object]) -> bool:
    changed = False
    for field, value in credits_from_details(details).items():
        if value is not None and getattr(movie, field) is None:
            setattr(movie, field, value)
            changed = True
    return changed


MEDIA_TYPES: Final[frozenset[str]] = frozenset({"movie", "series"})


def create_movie_from_details(
    details: dict[str, object], media_type: str, refreshed_at: datetime | None = None
) -> Movie:
    if media_type not in MEDIA_TYPES:
        raise ValueError(f"Unsupported media type: {media_type}")

    tmdb_id = as_int(details.get("id"))
    if tmdb_id is None:
        raise ValueError("TMDB details are missing a numeric id")

    credits = credits_from_details(details)
    keywords_block = as_dict(details.get("keywords"))
    keywords = as_list(keywords_block.get("keywords")) or as_list(keywords_block.get("results"))
    external_ids = as_dict(details.get("external_ids"))
    imdb_id = as_str(external_ids.get("imdb_id"))
    runtimes = as_list(details.get("episode_run_time"))
    runtime = as_int(details.get("runtime"))
    if runtime is None and runtimes:
        runtime = as_int(runtimes[0])

    movie = Movie(
        tmdb_id=tmdb_id,
        imdb_id=imdb_id,
        title=as_str(details.get("title")) or as_str(details.get("name")) or "",
        original_title=as_str(details.get("original_title")) or as_str(details.get("original_name")),
        media_type=media_type,
        description=as_str(details.get("overview")),
        tagline=as_str(details.get("tagline")),
        status=as_str(details.get("status")),
        runtime=runtime,
        release_date=as_date(details.get("release_date") or details.get("first_air_date")),
        adult=details.get("adult") is True,
        genres=joined_names(details.get("genres")),
        keywords=joined_names(keywords),
        director=credits["director"],
        writers=credits["writers"],
        actors=credits["actors"],
        country=joined_names(details.get("production_countries")),
        original_language=as_str(details.get("original_language")),
        spoken_languages=joined_names(details.get("spoken_languages")),
        production_companies=joined_names(details.get("production_companies")),
        poster_path=image_url(POSTER_BASE_URL, details.get("poster_path")),
        backdrop_path=image_url(BACKDROP_BASE_URL, details.get("backdrop_path")),
        tmdb_score=as_float(details.get("vote_average")),
        vote_count=as_int(details.get("vote_count")),
        popularity=as_float(details.get("popularity")),
        revenue=as_int(details.get("revenue")),
        budget=as_int(details.get("budget")),
        imdb_url=f"https://www.imdb.com/title/{imdb_id}" if imdb_id else None,
        homepage=as_str(details.get("homepage")),
    )
    stamp_movie_signals(movie, refreshed_at or datetime.now(UTC))
    return movie


async def find_movie_by_tmdb(db: AsyncSession, tmdb_id: int, media_type: str) -> Movie | None:
    return await db.scalar(select(Movie).where(Movie.tmdb_id == tmdb_id, Movie.media_type == media_type))


async def fetch_movie_details(
    client: AsyncMovieClient,
    tmdb_id: int,
    media_type: str,
) -> dict[str, object]:
    details = await client.get_details(tmdb_id, media_type)
    if details is None:
        raise AppError("Failed to fetch movie details from TMDB.", code="tmdb_unavailable", status_code=502)
    return details


async def get_or_create_movie_from_details(
    db: AsyncSession,
    tmdb_id: int,
    media_type: str,
    details: dict[str, object],
) -> Movie:
    if media_type not in MEDIA_TYPES:
        raise ValueError(f"Unsupported media type: {media_type}")
    # User-directed additions deliberately bypass the catalogue discovery policy:
    # the member chose this title, so release-status and overview gating would surprise them.
    movie = await get_or_create(
        db,
        Movie,
        (Movie.tmdb_id == tmdb_id, Movie.media_type == media_type),
        lambda: create_movie_from_details(details, media_type),
    )
    await db.refresh(movie)
    return movie


async def import_and_lock_movie(
    db: AsyncSession,
    *,
    user_id: int,
    tmdb_id: int,
    media_type: str,
    client: AsyncMovieClient,
) -> Movie:
    if media_type not in MEDIA_TYPES:
        raise ValueError(f"Unsupported media type: {media_type}")
    existing = await find_movie_by_tmdb(db, tmdb_id, media_type)
    details = None if existing is not None else await fetch_movie_details(client, tmdb_id, media_type)
    await locks.lock_user(db, user_id)
    movie = existing
    if movie is None:
        assert details is not None
        movie = await get_or_create_movie_from_details(db, tmdb_id, media_type, details)
    locked_movie = await locks.lock_movie(db, movie.id)
    if locked_movie is None:
        raise AppError("Movie not found.", code="not_found", status_code=404)
    return locked_movie


async def attach_local_ids(db: AsyncSession, results: list[MovieSearchResult]) -> list[MovieSearchResult]:
    keys = {(result.tmdb_id, result.media_type) for result in results}
    if not keys:
        return results
    rows = await db.execute(
        select(Movie.tmdb_id, Movie.media_type, Movie.id).where(
            tuple_(Movie.tmdb_id, Movie.media_type).in_([(key[0], key[1]) for key in keys])
        )
    )
    mapping = {
        (int(tmdb_id), media_type): int(movie_id) for tmdb_id, media_type, movie_id in rows if tmdb_id is not None
    }
    return [
        result.model_copy(update={"movie_id": mapping.get((result.tmdb_id, result.media_type))}) for result in results
    ]


def movie_search_result(movie: Movie, *, source: Literal["local", "tmdb"]) -> MovieSearchResult | None:
    if movie.tmdb_id is None:
        return None
    return MovieSearchResult(
        tmdb_id=movie.tmdb_id,
        title=movie.title,
        year=str(movie.release_year) if movie.release_year is not None else None,
        poster_url=movie.poster_path,
        media_type=movie.media_type,
        movie_id=movie.id,
        overview=movie.description,
        tmdb_score=movie.tmdb_score,
        source=source,
    )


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
    if refresh and movie.tmdb_id is not None and needs_credit_refresh(movie):
        details = await client.get_details(movie.tmdb_id, movie.media_type)
        if details is not None and apply_credits_from_details(movie, details):
            await db.commit()
            await db.refresh(movie)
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
