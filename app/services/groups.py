from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.tmdb import AsyncMovieClient
from app.core.errors import AppError
from app.models.group import Group, GroupMembership, GroupMovie
from app.models.user import User
from app.realtime.events import LobbyChanged
from app.schemas.groups import (
    GroupDetail,
    GroupFilm,
    GroupFilmList,
    GroupFilmScores,
    GroupList,
    GroupPreview,
    MemberScore,
)
from app.services import group_access, lobby_eviction, locks, personal_list
from app.services.get_or_create import get_or_create
from app.services.group_reads import (
    GroupSnapshot,
    build_films,
    build_group_cards,
    build_group_detail,
    load_group_preview,
    load_groups,
)
from app.services.group_status import active_score_rows, recompute_watched_statuses
from app.services.movies import (
    fetch_movie_details,
    find_movie_by_tmdb,
    get_or_create_movie_from_details,
)
from app.services.recommendations import PoolConfig
from app.services.scores import round_score
from app.services.viewer import color_for, initials_for


async def _get_group_movie(db: AsyncSession, group_id: UUID, film_id: int, *, lock: bool = False) -> GroupMovie:
    statement = select(GroupMovie).where(GroupMovie.id == film_id, GroupMovie.group_id == group_id)
    if lock:
        statement = statement.with_for_update()
    group_movie = await db.scalar(statement)
    if group_movie is None:
        raise AppError("Movie not found.", code="not_found", status_code=404)
    return group_movie


async def list_groups(db: AsyncSession, user: User) -> GroupList:
    return GroupList(groups=await build_group_cards(db, await load_groups(db, user), user))


async def create_group(db: AsyncSession, user: User, name: str, description: str | None) -> GroupDetail:
    group = Group(name=name, description=description or None)
    db.add(group)
    await db.flush()
    db.add(GroupMembership(group_id=group.id, user_id=user.id))
    await db.flush()
    return await build_group_detail(db, group, user)


async def get_group_detail(db: AsyncSession, group: Group, user: User) -> GroupDetail:
    return await build_group_detail(db, group, user)


async def get_group_preview(db: AsyncSession, user: User, group_id: UUID) -> GroupPreview:
    group = await group_access.get(db, group_id)
    return await load_group_preview(db, group, user)


async def join_group(
    db: AsyncSession,
    user: User,
    group_id: UUID,
    *,
    require_verified: bool,
) -> GroupDetail:
    group = await group_access.get(db, group_id)
    await locks.lock_user(db, user.id)
    await group_access.lock(db, group.id)
    await group_access.try_join_locked(db, group, user, require_verified=require_verified)
    await db.flush()
    return await build_group_detail(db, group, user)


async def leave_group(
    db: AsyncSession,
    group: Group,
    user: User,
    *,
    pool_config: PoolConfig,
) -> list[LobbyChanged]:
    await group_access.lock(db, group.id)
    membership = await db.scalar(
        select(GroupMembership).where(
            GroupMembership.group_id == group.id,
            GroupMembership.user_id == user.id,
        )
    )
    if membership is None:
        raise AppError("You are not a member of this group.", code="not_a_member", status_code=403)
    await db.delete(membership)
    await db.flush()
    await recompute_watched_statuses(db, group.id, lock_group=False)
    await db.flush()
    return await lobby_eviction.remove_group_member_from_lobbies(
        db,
        group.id,
        user.id,
        pool_config=pool_config,
    )


async def add_film(
    db: AsyncSession,
    user: User,
    group: Group,
    tmdb_id: int,
    media_type: str,
    client: AsyncMovieClient,
) -> GroupFilm:
    group_id = group.id
    user_id = user.id
    if media_type not in {"movie", "series"}:
        raise ValueError(f"Unsupported media type: {media_type}")
    existing_movie = await find_movie_by_tmdb(db, tmdb_id, media_type)
    details = None if existing_movie is not None else await fetch_movie_details(client, tmdb_id, media_type)
    await locks.lock_user(db, user_id)
    movie = existing_movie
    if movie is None:
        assert details is not None
        movie = await get_or_create_movie_from_details(db, tmdb_id, media_type, details)
    await locks.lock_movie(db, movie.id)
    await group_access.lock(db, group_id)
    existing = await db.scalar(
        select(GroupMovie.id).where(GroupMovie.group_id == group_id, GroupMovie.movie_id == movie.id)
    )
    group_movie = await get_or_create(
        db,
        GroupMovie,
        (GroupMovie.group_id == group_id, GroupMovie.movie_id == movie.id),
        lambda: GroupMovie(group_id=group_id, movie_id=movie.id, suggested_by_id=user_id, source="member"),
    )
    await db.flush()
    await personal_list.ensure_want_to_watch_locked(db, user, movie.id)
    if existing is None:
        await recompute_watched_statuses(db, group_id, lock_group=False)
        await db.flush()
    return await _build_film(db, group_movie, user_id)


async def _build_film(
    db: AsyncSession,
    group_movie: GroupMovie,
    viewer_id: int,
) -> GroupFilm:
    films = await build_films(db, [group_movie], viewer_id)
    if not films:
        raise AppError("Movie not found.", code="not_found", status_code=404)
    return films[0]


async def get_watchlist(db: AsyncSession, group: Group, viewer: User) -> GroupFilmList:
    snapshot = await GroupSnapshot.load(db, group, viewer)
    active_scores = active_score_rows(group_id=group.id).subquery()
    average = await db.scalar(select(func.avg(active_scores.c.score)))
    return GroupFilmList(
        films=await snapshot.films(db, viewer.id),
        average_score=round_score(average),
    )


async def set_score(db: AsyncSession, group: Group, user: User, film_id: int, score: float) -> GroupFilm:
    group_movie = await _get_group_movie(db, group.id, film_id)
    await personal_list.upsert_watched_score(db, user, group_movie.movie_id, score)
    film = await _build_film(db, group_movie, user.id)
    await db.flush()
    return film


async def set_film_status(db: AsyncSession, group: Group, user: User, film_id: int, status: str) -> GroupFilm:
    await group_access.lock(db, group.id)
    group_movie = await _get_group_movie(db, group.id, film_id, lock=True)
    group_movie.status = status
    film = await _build_film(db, group_movie, user.id)
    await db.flush()
    return film


async def get_film_scores(db: AsyncSession, group: Group, film_id: int) -> GroupFilmScores:
    group_movie = await _get_group_movie(db, group.id, film_id)
    active_scores = active_score_rows(group_movie_ids=[group_movie.id]).subquery()
    rows = await db.execute(
        select(active_scores.c.user_id, active_scores.c.score, User.username)
        .join(User, User.id == active_scores.c.user_id)
        .order_by(User.username)
    )
    scores = [
        MemberScore(
            user_id=user_id,
            username=username,
            initials=initials_for(username),
            color=color_for(user_id),
            score=float(score),
        )
        for user_id, score, username in rows
    ]
    return GroupFilmScores(film_id=group_movie.id, scores=scores)
