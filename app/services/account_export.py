from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import Group, GroupMembership, GroupMovie, Review
from app.models.movie import Movie
from app.models.user import User
from app.schemas.auth import AccountExport, AccountExportGroup, AccountExportScore, ExportProfile


async def build_export(db: AsyncSession, user: User) -> AccountExport:
    memberships = list(
        await db.execute(
            select(Group, GroupMembership)
            .join(GroupMembership, GroupMembership.group_id == Group.id)
            .where(GroupMembership.user_id == user.id)
            .order_by(Group.name)
        )
    )
    scores = list(
        await db.execute(
            select(Review, GroupMovie, Group, Movie)
            .join(GroupMovie, GroupMovie.id == Review.group_movie_id)
            .join(Group, Group.id == GroupMovie.group_id)
            .join(Movie, Movie.id == GroupMovie.movie_id)
            .where(Review.user_id == user.id)
            .order_by(Review.created_at)
        )
    )
    return AccountExport(
        exported_at=datetime.now(UTC),
        profile=ExportProfile(
            username=user.username,
            email=user.email,
            email_verified=user.email_verified_at is not None,
            pending_email=user.pending_email,
            region=user.region,
            created_at=user.created_at,
        ),
        groups=[
            AccountExportGroup(
                id=group.id,
                name=group.name,
                role=membership.role,
                joined_at=membership.joined_at,
            )
            for group, membership in memberships
        ],
        film_scores=[
            AccountExportScore(
                film_id=group_movie.id,
                group_id=group.id,
                group_name=group.name,
                movie_title=movie.title,
                score=float(review.score),
                comment=review.comment,
                contains_spoilers=review.contains_spoilers,
                created_at=review.created_at,
                updated_at=review.updated_at,
            )
            for review, group_movie, group, movie in scores
        ],
    )
