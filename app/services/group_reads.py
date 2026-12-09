from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import rules
from app.models.group import Group, GroupMembership, GroupMovie, Review
from app.models.lobby import Lobby
from app.models.movie import Movie
from app.models.user import User
from app.schemas.groups import (
    GroupCard,
    GroupDetail,
    GroupFilm,
    GroupMember,
    GroupRef,
    JoinPreview,
    MovieSummary,
    PersonRef,
)
from app.services.group_status import active_review_rows
from app.services.identity import Viewer
from app.services.lobby_projection import get_join_previews
from app.services.scores import round_score
from app.services.viewer import color_for, initials_for


@dataclass(frozen=True)
class ReviewSummary:
    average: float | None
    count: int


async def groups_with_movie(
    db: AsyncSession,
    viewer_id: int,
    movie_ids: list[int],
) -> dict[int, list[GroupRef]]:
    if not movie_ids:
        return {}
    rows = await db.execute(
        select(GroupMovie.movie_id, Group.id, Group.name, GroupMovie.status)
        .join(Group, Group.id == GroupMovie.group_id)
        .join(
            GroupMembership,
            and_(
                GroupMembership.group_id == GroupMovie.group_id,
                GroupMembership.user_id == viewer_id,
            ),
        )
        .where(GroupMovie.movie_id.in_(movie_ids))
        .order_by(Group.name)
    )
    grouped: dict[int, list[GroupRef]] = {}
    for movie_id, group_id, group_name, status in rows:
        grouped.setdefault(int(movie_id), []).append(GroupRef(id=group_id, name=group_name, status=status))
    return grouped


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
    snapshots = await GroupSnapshot.load_many(db, groups, user)
    return [snapshots[group.id].detail() for group in groups]


async def build_group_detail(db: AsyncSession, group: Group, user: User) -> GroupDetail:
    return (await GroupSnapshot.load(db, group, user)).detail()


async def build_group_cards(db: AsyncSession, groups: list[Group], user: User) -> list[GroupCard]:
    if not groups:
        return []
    snapshots = await GroupSnapshot.load_many(db, groups, user)
    group_ids = [group.id for group in groups]
    poster_rank = (
        select(
            GroupMovie.group_id,
            GroupMovie.id.label("group_movie_id"),
            func.row_number()
            .over(
                partition_by=GroupMovie.group_id,
                order_by=(GroupMovie.added_at.desc(), GroupMovie.id.desc()),
            )
            .label("rank"),
        )
        .where(GroupMovie.group_id.in_(group_ids))
        .subquery()
    )
    poster_rows = await db.execute(
        select(poster_rank.c.group_id, Movie)
        .join(GroupMovie, GroupMovie.id == poster_rank.c.group_movie_id)
        .join(Movie, Movie.id == GroupMovie.movie_id)
        .where(poster_rank.c.rank <= 3)
        .order_by(poster_rank.c.group_id, poster_rank.c.rank)
    )
    posters: dict[UUID, list[MovieSummary]] = {}
    for group_id, movie in poster_rows:
        posters.setdefault(group_id, []).append(MovieSummary.model_validate(movie))

    watched_rank = (
        select(
            GroupMovie.group_id,
            GroupMovie.id.label("group_movie_id"),
            func.row_number()
            .over(
                partition_by=GroupMovie.group_id,
                order_by=(GroupMovie.added_at.desc(), GroupMovie.id.desc()),
            )
            .label("rank"),
        )
        .where(GroupMovie.group_id.in_(group_ids), GroupMovie.status == "watched")
        .subquery()
    )
    watched_rows = await db.execute(
        select(watched_rank.c.group_id, Movie)
        .join(GroupMovie, GroupMovie.id == watched_rank.c.group_movie_id)
        .join(Movie, Movie.id == GroupMovie.movie_id)
        .where(watched_rank.c.rank == 1)
    )
    last_watched = {group_id: MovieSummary.model_validate(movie) for group_id, movie in watched_rows}
    return [
        GroupCard(
            **snapshots[group.id].detail().model_dump(),
            posters=posters.get(group.id, []),
            last_watched=last_watched.get(group.id),
        )
        for group in groups
    ]


async def load_groups(db: AsyncSession, user: User) -> list[Group]:
    return list(
        await db.scalars(
            select(Group)
            .join(GroupMembership, GroupMembership.group_id == Group.id)
            .where(GroupMembership.user_id == user.id)
            .order_by(Group.name)
        )
    )


@dataclass(frozen=True)
class GroupSnapshot:
    group: Group
    members: list[GroupMember]
    film_count: int
    active_lobby: JoinPreview | None

    def detail(self) -> GroupDetail:
        return GroupDetail(
            id=self.group.id,
            name=self.group.name,
            description=self.group.description,
            member_count=len(self.members),
            film_count=self.film_count,
            members=self.members,
            active_lobby=self.active_lobby,
            created_at=self.group.created_at,
        )

    async def films(self, db: AsyncSession, viewer_id: int) -> list[GroupFilm]:
        return await group_films(db, self.group.id, viewer_id)

    @classmethod
    async def load_many(
        cls,
        db: AsyncSession,
        groups: list[Group],
        user: User,
    ) -> dict[UUID, GroupSnapshot]:
        if not groups:
            return {}
        group_ids = [group.id for group in groups]
        members = await members_by_group(db, group_ids)
        counts = await film_counts(db, group_ids)
        active = await active_lobbies_by_group(db, group_ids)
        previews = await get_join_previews(db, list(active.values()), Viewer.for_user(user))
        return {
            group.id: cls(
                group=group,
                members=members.get(group.id, []),
                film_count=counts.get(group.id, 0),
                active_lobby=previews.get(active[group.id].id) if group.id in active else None,
            )
            for group in groups
        }

    @classmethod
    async def load(cls, db: AsyncSession, group: Group, user: User) -> GroupSnapshot:
        return (await cls.load_many(db, [group], user))[group.id]


async def review_summaries(db: AsyncSession, group_movie_ids: list[int]) -> dict[int, ReviewSummary]:
    if not group_movie_ids:
        return {}
    active_reviews = active_review_rows(group_movie_ids=group_movie_ids).subquery()
    rows = await db.execute(
        select(
            active_reviews.c.group_movie_id,
            func.avg(active_reviews.c.score),
            func.count(active_reviews.c.id),
        ).group_by(active_reviews.c.group_movie_id)
    )
    return {int(movie_id): ReviewSummary(average=average, count=int(count)) for movie_id, average, count in rows}


async def group_films(db: AsyncSession, group_id: UUID, viewer_id: int) -> list[GroupFilm]:
    group_movies = list(
        await db.scalars(
            select(GroupMovie)
            .where(GroupMovie.group_id == group_id)
            .order_by(GroupMovie.added_at.desc(), GroupMovie.id.desc())
        )
    )
    return await build_films(db, group_movies, viewer_id)


def person_ref(user: User | None) -> PersonRef | None:
    if user is None:
        return None
    return PersonRef(
        id=user.id,
        username=user.username,
        initials=initials_for(user.username),
        color=color_for(user.id),
    )


async def build_films(
    db: AsyncSession,
    group_movies: list[GroupMovie],
    viewer_id: int,
    groups_by_movie: dict[int, list[GroupRef]] | None = None,
) -> list[GroupFilm]:
    if not group_movies:
        return []
    movie_ids = {group_movie.movie_id for group_movie in group_movies}
    group_movie_ids = [group_movie.id for group_movie in group_movies]
    movies = {movie.id: movie for movie in await db.scalars(select(Movie).where(Movie.id.in_(movie_ids)))}
    stats = await review_summaries(db, group_movie_ids)
    groups_by_movie = groups_by_movie or await groups_with_movie(db, viewer_id, list(movie_ids))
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
    suggesters = (
        {user.id: user for user in await db.scalars(select(User).where(User.id.in_(user_ids)))} if user_ids else {}
    )

    films: list[GroupFilm] = []
    for group_movie in group_movies:
        movie = movies.get(group_movie.movie_id)
        if movie is None:
            continue
        summary = stats.get(group_movie.id, ReviewSummary(average=None, count=0))
        your_score = your_scores.get(group_movie.id)
        films.append(
            GroupFilm(
                id=group_movie.id,
                movie=MovieSummary.model_validate(movie),
                status=group_movie.status,
                added_at=group_movie.added_at,
                added_by=person_ref(suggesters.get(group_movie.suggested_by_id))
                if group_movie.suggested_by_id
                else None,
                club_score=round_score(summary.average),
                score_count=summary.count,
                your_score=float(your_score) if your_score is not None else None,
                also_in_groups=groups_by_movie.get(group_movie.movie_id, []),
            )
        )
    return films
