from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from uuid import UUID

from sqlalchemy import and_, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import rules
from app.models.group import Group, GroupMembership, GroupMovie
from app.models.lobby import Lobby
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.user import User
from app.schemas.groups import (
    GroupCard,
    GroupDetail,
    GroupFilm,
    GroupMember,
    GroupPreview,
    GroupRef,
    JoinPreview,
    MovieSummary,
    PersonRef,
)
from app.services.group_status import WATCHED, active_score_rows
from app.services.identity import Viewer
from app.services.lobby_projection import get_join_previews
from app.services.scores import round_score
from app.services.viewer import color_for, initials_for


@dataclass(frozen=True)
class ScoreSummary:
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
    for group_id, user, _membership in rows:
        grouped.setdefault(group_id, []).append(
            GroupMember(
                id=user.id,
                username=user.username,
                initials=initials_for(user.username),
                color=color_for(user.id),
            )
        )
    return grouped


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
    return [snapshots[group.id].card() for group in groups]


async def load_group_preview(db: AsyncSession, group: Group, user: User) -> GroupPreview:
    member_count = (
        select(func.count())
        .select_from(GroupMembership)
        .join(User, User.id == GroupMembership.user_id)
        .where(GroupMembership.group_id == group.id, User.is_active.is_(True))
        .scalar_subquery()
    )
    film_count = select(func.count()).select_from(GroupMovie).where(GroupMovie.group_id == group.id).scalar_subquery()
    is_member = exists(
        select(GroupMembership.user_id).where(
            GroupMembership.group_id == group.id,
            GroupMembership.user_id == user.id,
        )
    )
    members, films, member = (await db.execute(select(member_count, film_count, is_member))).one()
    return GroupPreview(
        id=group.id,
        name=group.name,
        description=group.description,
        member_count=int(members),
        film_count=int(films),
        is_member=bool(member),
    )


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
    group_movies: list[GroupMovie]
    movies: Mapping[int, Movie]
    active_lobby: JoinPreview | None

    @property
    def film_count(self) -> int:
        return len(self.group_movies)

    @property
    def posters(self) -> list[MovieSummary]:
        return [MovieSummary.model_validate(self.movies[row.movie_id]) for row in self.group_movies[:3]]

    @property
    def last_watched(self) -> MovieSummary | None:
        watched = next((row for row in self.group_movies if row.status == "watched"), None)
        return MovieSummary.model_validate(self.movies[watched.movie_id]) if watched is not None else None

    @property
    def up_next(self) -> list[MovieSummary]:
        return [
            MovieSummary.model_validate(self.movies[row.movie_id])
            for row in self.group_movies
            if row.status == "up_next"
        ]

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

    def card(self) -> GroupCard:
        return GroupCard(
            **self.detail().model_dump(),
            posters=self.posters,
            last_watched=self.last_watched,
        )

    async def films(self, db: AsyncSession, viewer_id: int) -> list[GroupFilm]:
        return await build_films(db, self.group_movies, viewer_id, movies=self.movies)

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
        rows = await db.execute(
            select(GroupMovie, Movie)
            .join(Movie, Movie.id == GroupMovie.movie_id)
            .where(GroupMovie.group_id.in_(group_ids))
            .order_by(GroupMovie.group_id, GroupMovie.added_at.desc(), GroupMovie.id.desc())
        )
        movies_by_group: dict[UUID, list[GroupMovie]] = {}
        movie_map: dict[int, Movie] = {}
        for group_movie, movie in rows:
            movies_by_group.setdefault(group_movie.group_id, []).append(group_movie)
            movie_map[movie.id] = movie
        frozen_movies = MappingProxyType(movie_map)
        active = await active_lobbies_by_group(db, group_ids)
        previews = await get_join_previews(db, list(active.values()), Viewer.for_user(user))
        return {
            group.id: cls(
                group=group,
                members=members.get(group.id, []),
                group_movies=movies_by_group.get(group.id, []),
                movies=frozen_movies,
                active_lobby=previews.get(active[group.id].id) if group.id in active else None,
            )
            for group in groups
        }

    @classmethod
    async def load(cls, db: AsyncSession, group: Group, user: User) -> GroupSnapshot:
        return (await cls.load_many(db, [group], user))[group.id]


async def score_summaries(db: AsyncSession, group_movie_ids: list[int]) -> dict[int, ScoreSummary]:
    if not group_movie_ids:
        return {}
    active_scores = active_score_rows(group_movie_ids=group_movie_ids).subquery()
    rows = await db.execute(
        select(
            active_scores.c.group_movie_id,
            func.avg(active_scores.c.score),
            func.count(active_scores.c.personal_entry_id),
        ).group_by(active_scores.c.group_movie_id)
    )
    return {int(movie_id): ScoreSummary(average=average, count=int(count)) for movie_id, average, count in rows}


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
    movies: Mapping[int, Movie] | None = None,
) -> list[GroupFilm]:
    if not group_movies:
        return []
    movie_ids = {group_movie.movie_id for group_movie in group_movies}
    group_movie_ids = [group_movie.id for group_movie in group_movies]
    if movies is None:
        movies = {movie.id: movie for movie in await db.scalars(select(Movie).where(Movie.id.in_(movie_ids)))}
    stats = await score_summaries(db, group_movie_ids)
    groups_by_movie = groups_by_movie or await groups_with_movie(db, viewer_id, list(movie_ids))
    your_scores = dict(
        (
            await db.execute(
                select(PersonalEntry.movie_id, PersonalEntry.score).where(
                    PersonalEntry.movie_id.in_(movie_ids),
                    PersonalEntry.user_id == viewer_id,
                    PersonalEntry.status == WATCHED,
                    PersonalEntry.score.is_not(None),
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
        summary = stats.get(group_movie.id, ScoreSummary(average=None, count=0))
        your_score = your_scores.get(group_movie.movie_id)
        films.append(
            GroupFilm(
                id=group_movie.id,
                movie=MovieSummary.model_validate(movie),
                status=group_movie.status,
                source=group_movie.source,
                added_at=group_movie.added_at,
                added_by=person_ref(suggesters.get(group_movie.suggested_by_id))
                if group_movie.suggested_by_id and group_movie.source == "member"
                else None,
                club_score=round_score(summary.average),
                score_count=summary.count,
                your_score=float(your_score) if your_score is not None else None,
                also_in_groups=groups_by_movie.get(group_movie.movie_id, []),
            )
        )
    return films
