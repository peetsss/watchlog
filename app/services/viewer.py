import re
import zlib

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import GroupMembership, GroupMovie, Review
from app.models.guest import Guest
from app.models.user import User
from app.schemas.auth import SessionEnvelope, SessionViewer, ViewerStats
from app.services.scores import round_score

VIEWER_TONES = ("#d09a83", "#9bb39a", "#8fa6bf", "#e7b45a", "#b79ac9")


def initials_for(name: str) -> str:
    parts = [part for part in re.split(r"[\s._-]+", name.strip()) if part]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return f"{parts[0][0]}{parts[1][0]}".upper()


def color_for(value: int | str) -> str:
    if isinstance(value, int):
        index = value % len(VIEWER_TONES)
    else:
        index = zlib.crc32(value.encode("utf-8")) % len(VIEWER_TONES)
    return VIEWER_TONES[index]


async def session_envelope(db: AsyncSession, user: User) -> SessionEnvelope:
    return SessionEnvelope(
        mode="member",
        viewer=session_viewer_for(user),
        stats=await viewer_stats(db, user.id),
        email=user.email,
    )


def anonymous_session_envelope() -> SessionEnvelope:
    return SessionEnvelope(mode="anonymous", viewer=None, stats=None, email=None)


def guest_session_envelope(guest: Guest) -> SessionEnvelope:
    return SessionEnvelope(
        mode="guest",
        viewer=session_viewer_for_guest(guest),
        stats=None,
        email=None,
    )


def session_viewer_for(user: User) -> SessionViewer:
    return SessionViewer(
        mode="member",
        id=str(user.id),
        name=user.username,
        initials=initials_for(user.username),
        color=color_for(user.id),
        is_guest=False,
        email_verified=user.email_verified_at is not None,
    )


def session_viewer_for_guest(guest: Guest) -> SessionViewer:
    return SessionViewer(
        mode="guest",
        id=str(guest.id),
        name=guest.display_name,
        initials=initials_for(guest.display_name),
        color=color_for(str(guest.id)),
        is_guest=True,
        email_verified=False,
    )


async def viewer_stats(db: AsyncSession, user_id: int) -> ViewerStats:
    watched_titles = (
        select(GroupMovie.movie_id)
        .join(GroupMembership, GroupMembership.group_id == GroupMovie.group_id)
        .where(
            GroupMembership.user_id == user_id,
            GroupMovie.status == "watched",
        )
        .distinct()
        .subquery()
    )
    per_title = (
        select(
            GroupMovie.movie_id,
            func.avg(Review.score).label("title_score"),
        )
        .join(Review, Review.group_movie_id == GroupMovie.id)
        .join(GroupMembership, GroupMembership.group_id == GroupMovie.group_id)
        .where(
            Review.user_id == user_id,
            GroupMembership.user_id == user_id,
            GroupMovie.status == "watched",
            GroupMovie.movie_id.in_(select(watched_titles.c.movie_id)),
        )
        .group_by(GroupMovie.movie_id)
        .subquery()
    )
    count = await db.scalar(select(func.count()).select_from(watched_titles))
    average = await db.scalar(select(func.avg(per_title.c.title_score)))
    return ViewerStats(
        titles_watched=int(count or 0),
        average_score=round_score(average),
    )
