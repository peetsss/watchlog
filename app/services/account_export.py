from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import Group, GroupComment, GroupMembership, GroupMovie
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.user import User
from app.schemas.auth import (
    AccountExport,
    AccountExportGroup,
    AccountExportGroupComment,
    AccountExportPersonalEntry,
    ExportProfile,
)


async def build_export(db: AsyncSession, user: User) -> AccountExport:
    memberships = list(
        await db.execute(
            select(Group, GroupMembership)
            .join(GroupMembership, GroupMembership.group_id == Group.id)
            .where(GroupMembership.user_id == user.id)
            .order_by(Group.name)
        )
    )
    entries = list(
        await db.execute(
            select(PersonalEntry, Movie)
            .join(Movie, Movie.id == PersonalEntry.movie_id)
            .where(PersonalEntry.user_id == user.id)
            .order_by(PersonalEntry.created_at, PersonalEntry.id)
        )
    )
    comments = list(
        await db.execute(
            select(GroupComment, GroupMovie, Group, Movie)
            .join(GroupMovie, GroupMovie.id == GroupComment.group_movie_id)
            .join(Group, Group.id == GroupMovie.group_id)
            .join(Movie, Movie.id == GroupMovie.movie_id)
            .where(GroupComment.user_id == user.id)
            .order_by(GroupComment.created_at, GroupComment.id)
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
                joined_at=membership.joined_at,
            )
            for group, membership in memberships
        ],
        personal_entries=[
            AccountExportPersonalEntry(
                movie_id=entry.movie_id,
                movie_title=movie.title,
                status=entry.status,
                score=float(entry.score) if entry.score is not None else None,
                created_at=entry.created_at,
                updated_at=entry.updated_at,
            )
            for entry, movie in entries
        ],
        group_comments=[
            AccountExportGroupComment(
                group_id=group.id,
                group_name=group.name,
                film_id=group_movie.id,
                movie_title=movie.title,
                comment=comment.comment,
                contains_spoilers=comment.contains_spoilers,
                created_at=comment.created_at,
                updated_at=comment.updated_at,
            )
            for comment, group_movie, group, movie in comments
        ],
    )
