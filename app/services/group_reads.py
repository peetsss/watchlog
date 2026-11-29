from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import rules
from app.models.group import Group, GroupMembership, GroupMovie, Review
from app.models.lobby import Lobby
from app.models.movie import Movie
from app.models.user import User
from app.schemas.groups import GroupDetail, GroupFilm, GroupMember, GroupRef, MovieSummary
from app.services.identity import Viewer
from app.services.lobby_projection import get_join_previews
from app.services.scores import round_score
from app.services.viewer import color_for, initials_for


async def members_by_group(db: AsyncSession, group_ids: list[UUID]) -> dict[UUID, list[GroupMember]]:
    if not group_ids:
        return {}
    rows = await db.execute(
        select(GroupMembership.group_id, User, GroupMembership)
        .join(GroupMembership, GroupMembership.user_id == User.id)
        .where(GroupMembership.group_id.in_(group_ids), User.is_active.is_(True))
        .order_by(User.username)
    )
    grouped: dict[UUID, list[GroupMember]] = {}
    for group_id, user, membership in rows:
        grouped.setdefault(group_id, []).append(
            GroupMember(
                id=user.id,
                username=user.username,
                initials=initials_for(user.username),
                color=color_for(user.id),
                role=membership.role,
            )
        )
    return grouped


async def film_counts(db: AsyncSession, group_ids: list[UUID]) -> dict[UUID, int]:
    if not group_ids:
        return {}
    rows = await db.execute(
        select(GroupMovie.group_id, func.count(GroupMovie.id))
        .where(GroupMovie.group_id.in_(group_ids))
        .group_by(GroupMovie.group_id)
    )
    return {group_id: int(count) for group_id, count in rows}


async def active_lobbies_by_group(db: AsyncSession, group_ids: list[UUID]) -> dict[UUID, Lobby]:
    if not group_ids:
        return {}
    lobbies = list(
        await db.scalars(
            select(Lobby)
            .where(
                Lobby.group_id.in_(group_ids),
                Lobby.status.in_(list(rules.ACTIVE_STATUSES)),
            )
            .order_by(Lobby.created_at.desc(), Lobby.id.desc())
        )
    )
    active: dict[UUID, Lobby] = {}
    for lobby in lobbies:
        if lobby.group_id is not None:
            active.setdefault(lobby.group_id, lobby)
    return active


async def build_group_details(db: AsyncSession, groups: list[Group], user: User) -> list[GroupDetail]:
    if not groups:
        return []
    group_ids = [group.id for group in groups]
    members = await members_by_group(db, group_ids)
    counts = await film_counts(db, group_ids)
    active = await active_lobbies_by_group(db, group_ids)
    previews = await get_join_previews(db, list(active.values()), Viewer.for_user(user))
    details: list[GroupDetail] = []
    for group in groups:
        active_lobby = active.get(group.id)
        group_members = members.get(group.id, [])
        details.append(
            GroupDetail(
                id=group.id,
                name=group.name,
                description=group.description,
                member_count=len(group_members),
                film_count=counts.get(group.id, 0),
                members=group_members,
                active_lobby=previews.get(active_lobby.id) if active_lobby is not None else None,
                created_at=group.created_at,
            )
        )
    return details


async def build_group_detail(db: AsyncSession, group: Group, user: User) -> GroupDetail:
    details = await build_group_details(db, [group], user)
    return details[0]


async def review_stats(db: AsyncSession, group_movie_ids: list[int]) -> dict[int, tuple[float | None, int]]:
    if not group_movie_ids:
        return {}
    rows = await db.execute(
        select(Review.group_movie_id, func.avg(Review.score), func.count(Review.id))
        .join(GroupMovie, GroupMovie.id == Review.group_movie_id)
        .join(
            GroupMembership,
            and_(
                GroupMembership.user_id == Review.user_id,
                GroupMembership.group_id == GroupMovie.group_id,
            ),
        )
        .where(Review.group_movie_id.in_(group_movie_ids))
        .group_by(Review.group_movie_id)
    )
    return {int(movie_id): (average, int(count)) for movie_id, average, count in rows}


async def build_films(
    db: AsyncSession,
    group_movies: list[GroupMovie],
    viewer_id: int,
    groups_by_movie: dict[int, list[GroupRef]],
) -> list[GroupFilm]:
    if not group_movies:
        return []
    movie_ids = {group_movie.movie_id for group_movie in group_movies}
    group_movie_ids = [group_movie.id for group_movie in group_movies]
    movies = {movie.id: movie for movie in await db.scalars(select(Movie).where(Movie.id.in_(movie_ids)))}
    stats = await review_stats(db, group_movie_ids)
    your_scores = dict(
        (
            await db.execute(
                select(Review.group_movie_id, Review.score).where(
                    Review.group_movie_id.in_(group_movie_ids),
                    Review.user_id == viewer_id,
                )
            )
        ).all()
    )
    user_ids = {group_movie.suggested_by_id for group_movie in group_movies if group_movie.suggested_by_id is not None}
    usernames = (
        dict((await db.execute(select(User.id, User.username).where(User.id.in_(user_ids)))).all()) if user_ids else {}
    )

    films: list[GroupFilm] = []
    for group_movie in group_movies:
        movie = movies.get(group_movie.movie_id)
        if movie is None:
            continue
        average, count = stats.get(group_movie.id, (None, 0))
        your_score = your_scores.get(group_movie.id)
        films.append(
            GroupFilm(
                id=group_movie.id,
                movie=MovieSummary.model_validate(movie),
                status=group_movie.status,
                added_at=group_movie.added_at,
                added_by=usernames.get(group_movie.suggested_by_id) if group_movie.suggested_by_id else None,
                club_score=round_score(average),
                score_count=count,
                your_score=float(your_score) if your_score is not None else None,
                also_in_groups=groups_by_movie.get(group_movie.movie_id, []),
            )
        )
    return films
