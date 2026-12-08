from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import Group, GroupMovie
from app.models.movie import Movie
from app.models.user import User
from app.schemas.groups import GroupDetail, MovieSummary
from app.schemas.home import HomeCrews, HomeFeaturedGroup, HomeLogEntry, HomeResponse
from app.schemas.lobby import LobbySummary
from app.services import lobby_projection
from app.services.group_reads import GroupSnapshot, ReviewSummary, load_groups, review_summaries
from app.services.group_status import active_review_rows
from app.services.identity import Viewer
from app.services.scores import round_score


async def _log_entries(
    db: AsyncSession,
    group_ids: list[UUID],
    *,
    group_id: UUID | None = None,
    limit: int = 8,
) -> list[HomeLogEntry]:
    if not group_ids:
        return []

    active_reviews = active_review_rows(group_ids=group_ids).subquery()
    last_review = func.max(active_reviews.c.updated_at)
    statement = (
        select(GroupMovie, Group.name, Movie, last_review.label("last_review"))
        .join(Group, Group.id == GroupMovie.group_id)
        .join(Movie, Movie.id == GroupMovie.movie_id)
        .outerjoin(active_reviews, active_reviews.c.group_movie_id == GroupMovie.id)
        .where(GroupMovie.status == "watched")
        .where(GroupMovie.group_id.in_(group_ids))
        .group_by(GroupMovie.id, Group.name, Movie.id)
        .order_by(func.coalesce(last_review, GroupMovie.added_at).desc(), GroupMovie.id.desc())
        .limit(limit)
    )
    if group_id is not None:
        statement = statement.where(GroupMovie.group_id == group_id)

    rows = (await db.execute(statement)).all()
    stats = await review_summaries(db, [group_movie.id for group_movie, _, _, _ in rows])
    entries: list[HomeLogEntry] = []
    for group_movie, group_name, movie, last_review_at in rows:
        summary = stats.get(group_movie.id, ReviewSummary(average=None, count=0))
        entries.append(
            HomeLogEntry(
                film_id=group_movie.id,
                group_id=group_movie.group_id,
                group_name=group_name,
                movie=MovieSummary.model_validate(movie),
                watched_at=last_review_at or group_movie.added_at,
                club_score=round_score(summary.average),
                score_count=summary.count,
            )
        )
    return entries


@dataclass(frozen=True)
class HomeSnapshot:
    snapshots: list[GroupSnapshot]
    log: list[HomeLogEntry]
    featured_last_watched: HomeLogEntry | None
    active_lobby: LobbySummary | None

    @property
    def summaries(self) -> list[GroupDetail]:
        return [snapshot.detail() for snapshot in self.snapshots]

    @property
    def watched_count(self) -> int:
        return sum(
            1 for snapshot in self.snapshots for group_movie in snapshot.group_movies if group_movie.status == "watched"
        )

    @property
    def featured(self) -> HomeFeaturedGroup | None:
        if not self.snapshots:
            return None
        snapshot = self.snapshots[0]
        up_next = snapshot.up_next
        return HomeFeaturedGroup(
            **snapshot.detail().model_dump(),
            up_next_count=len(up_next),
            up_next=up_next[:4],
            last_watched=self.featured_last_watched,
        )

    @classmethod
    async def load(cls, db: AsyncSession, user: User) -> HomeSnapshot:
        groups = await load_groups(db, user)
        snapshots = await GroupSnapshot.load_many(db, groups, user)
        ordered = [snapshots[group.id] for group in groups]
        group_ids = [group.id for group in groups]
        log = await _log_entries(db, group_ids, limit=8)
        featured_last_watched = None
        if ordered:
            latest = await _log_entries(db, group_ids, group_id=groups[0].id, limit=1)
            featured_last_watched = latest[0] if latest else None
        active_lobby = await lobby_projection.get_active_lobby_for_viewer(db, Viewer.for_user(user))
        return cls(
            snapshots=ordered,
            log=log,
            featured_last_watched=featured_last_watched,
            active_lobby=active_lobby,
        )


async def get_home(db: AsyncSession, user: User) -> HomeResponse:
    snapshot = await HomeSnapshot.load(db, user)
    summaries = snapshot.summaries
    return HomeResponse(
        active_lobby=snapshot.active_lobby,
        crews=HomeCrews(
            count=len(summaries),
            film_count=sum(summary.film_count for summary in summaries),
            watched_count=snapshot.watched_count,
        ),
        featured_group=snapshot.featured,
        log=snapshot.log,
    )
