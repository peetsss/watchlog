from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.tmdb import AsyncMovieClient
from app.core.errors import AppError
from app.models.group import Group, GroupMembership, GroupMovie, Review
from app.models.user import User
from app.schemas.groups import (
    GroupDetail,
    GroupFilm,
    GroupFilmList,
    GroupFilmScores,
    GroupList,
    GroupPreview,
    GroupStats,
    MemberScore,
    MemberScoreStats,
)
from app.services import group_access
from app.services import lobby as lobby_service
from app.services.group_reads import build_films, build_group_detail, build_group_details
from app.services.group_status import active_review_rows, promote, recompute_watched_statuses
from app.services.group_status import member_count as group_member_count
from app.services.lobby_events import queue_event
from app.services.lobby_unit import LobbyUnit
from app.services.movies import get_or_create_movie
from app.services.scores import round_score, score_decimal
from app.services.viewer import color_for, initials_for


async def _get_group_movie(db: AsyncSession, group_id: UUID, film_id: int, *, lock: bool = False) -> GroupMovie:
    statement = select(GroupMovie).where(GroupMovie.id == film_id, GroupMovie.group_id == group_id)
    if lock:
        statement = statement.with_for_update()
    group_movie = await db.scalar(statement)
    if group_movie is None:
        raise AppError("Movie not found.", code="not_found", status_code=404)
    return group_movie


async def _film_count(db: AsyncSession, group_id: UUID) -> int:
    return int(
        await db.scalar(select(func.count()).select_from(GroupMovie).where(GroupMovie.group_id == group_id)) or 0
    )


async def _member_score_count(db: AsyncSession, group_movie_id: int) -> int:
    active_reviews = active_review_rows(group_movie_ids=[group_movie_id]).subquery()
    return int(await db.scalar(select(func.count()).select_from(active_reviews)) or 0)


async def list_groups(db: AsyncSession, user: User) -> GroupList:
    groups = list(
        await db.scalars(
            select(Group)
            .join(GroupMembership, GroupMembership.group_id == Group.id)
            .where(GroupMembership.user_id == user.id)
            .order_by(Group.name)
        )
    )
    return GroupList(groups=await build_group_details(db, groups, user))


async def create_group(db: AsyncSession, user: User, name: str, description: str | None) -> GroupDetail:
    group = Group(name=name, description=description or None)
    db.add(group)
    await db.flush()
    db.add(GroupMembership(group_id=group.id, user_id=user.id, role="admin"))
    await db.commit()
    await db.refresh(group)
    return await build_group_detail(db, group, user)


async def get_group_detail(db: AsyncSession, group: Group, user: User) -> GroupDetail:
    return await build_group_detail(db, group, user)


async def get_group_preview(db: AsyncSession, user: User, group_id: UUID) -> GroupPreview:
    group = await group_access.get(db, group_id)
    return GroupPreview(
        id=group.id,
        name=group.name,
        description=group.description,
        member_count=await group_member_count(db, group.id),
        film_count=await _film_count(db, group.id),
        is_member=await group_access.is_member(db, group.id, user.id),
    )


async def join_group(
    db: AsyncSession,
    user: User,
    group_id: UUID,
    *,
    require_verified: bool,
) -> GroupDetail:
    group = await group_access.get(db, group_id)
    await group_access.lock(db, group.id)
    await group_access.try_join(db, group, user, require_verified=require_verified)
    await db.commit()
    return await build_group_detail(db, group, user)


async def leave_group(db: AsyncSession, group: Group, user: User) -> None:
    unit = LobbyUnit(db)
    try:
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
        await recompute_watched_statuses(db, group.id)
        deleted_events = await lobby_service.remove_group_member_from_lobbies(db, group.id, user.id)
        for event in deleted_events:
            queue_event(db, event)
        await unit.commit_and_publish()
    except Exception:
        await unit.rollback()
        raise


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
    movie = await get_or_create_movie(db, tmdb_id, media_type, client)
    group_movie = await db.scalar(
        select(GroupMovie).where(
            GroupMovie.group_id == group_id,
            GroupMovie.movie_id == movie.id,
        )
    )
    if group_movie is None:
        group_movie = GroupMovie(group_id=group_id, movie_id=movie.id, suggested_by_id=user_id)
        try:
            async with db.begin_nested():
                db.add(group_movie)
                await db.flush()
        except IntegrityError:
            group_movie = await db.scalar(
                select(GroupMovie).where(
                    GroupMovie.group_id == group_id,
                    GroupMovie.movie_id == movie.id,
                )
            )
            if group_movie is None:
                raise
    await db.commit()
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
    group_movies = list(
        await db.scalars(
            select(GroupMovie)
            .where(GroupMovie.group_id == group.id)
            .order_by(GroupMovie.added_at.desc(), GroupMovie.id.desc())
        )
    )
    return GroupFilmList(films=await build_films(db, group_movies, viewer.id))


async def set_score(db: AsyncSession, group: Group, user: User, film_id: int, score: float) -> GroupFilm:
    await group_access.lock(db, group.id)
    group_movie = await _get_group_movie(db, group.id, film_id, lock=True)
    review = await db.scalar(
        select(Review).where(
            Review.group_movie_id == group_movie.id,
            Review.user_id == user.id,
        )
    )
    score_value = score_decimal(score)
    if review is None:
        review = Review(group_movie_id=group_movie.id, user_id=user.id, score=score_value)
        db.add(review)
    else:
        review.score = score_value

    await db.flush()
    member_count = await group_member_count(db, group.id)
    score_count = await _member_score_count(db, group_movie.id)
    group_movie.status = promote(group_movie.status, score_count, member_count)
    film = await _build_film(db, group_movie, user.id)
    await db.commit()
    return film


async def set_film_status(db: AsyncSession, group: Group, user: User, film_id: int, status: str) -> GroupFilm:
    await group_access.lock(db, group.id)
    group_movie = await _get_group_movie(db, group.id, film_id, lock=True)
    group_movie.status = status
    film = await _build_film(db, group_movie, user.id)
    await db.commit()
    return film


async def get_film_scores(db: AsyncSession, group: Group, film_id: int) -> GroupFilmScores:
    group_movie = await _get_group_movie(db, group.id, film_id)
    active_reviews = active_review_rows(group_movie_ids=[group_movie.id]).subquery()
    rows = await db.execute(
        select(active_reviews.c.user_id, active_reviews.c.score, User.username)
        .join(User, User.id == active_reviews.c.user_id)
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


async def get_group_stats(db: AsyncSession, group: Group) -> GroupStats:
    film_count = await _film_count(db, group.id)
    watched_count = int(
        await db.scalar(
            select(func.count())
            .select_from(GroupMovie)
            .where(GroupMovie.group_id == group.id, GroupMovie.status == "watched")
        )
        or 0
    )
    member_count = await group_member_count(db, group.id)
    active_reviews = active_review_rows(group_id=group.id).subquery()
    average = await db.scalar(select(func.avg(active_reviews.c.score)))
    rows = await db.execute(
        select(User.id, User.username, func.count(active_reviews.c.id), func.avg(active_reviews.c.score))
        .join(active_reviews, active_reviews.c.user_id == User.id)
        .group_by(User.id, User.username)
        .order_by(User.username)
    )
    member_scores = [
        MemberScoreStats(
            user_id=user_id,
            username=username,
            score_count=int(score_count),
            average_score=round_score(average_score),
        )
        for user_id, username, score_count, average_score in rows
    ]
    return GroupStats(
        film_count=film_count,
        watched_count=watched_count,
        up_next_count=film_count - watched_count,
        member_count=member_count,
        average_score=round_score(average),
        member_scores=member_scores,
    )
