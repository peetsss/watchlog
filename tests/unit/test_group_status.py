from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.models.group import Group, GroupMembership, GroupMovie, Review
from app.models.movie import Movie
from app.models.user import User
from app.services.group_status import (
    is_watched,
    member_count,
    promote,
    recompute_watched_statuses,
    recompute_watched_statuses_sync,
    status_for,
    watched_threshold,
)


def test_threshold_is_strictly_more_than_half() -> None:
    assert watched_threshold(1) == 1
    assert watched_threshold(2) == 2
    assert watched_threshold(3) == 2
    assert watched_threshold(4) == 3


def test_status_rules() -> None:
    assert is_watched(2, 3) is True
    assert is_watched(1, 3) is False
    assert is_watched(0, 0) is False
    assert status_for(2, 3) == "watched"
    assert status_for(1, 3) == "up_next"
    assert promote("watched", 0, 3) == "watched"
    assert promote("up_next", 2, 3) == "watched"


async def test_recompute_ignores_inactive_members(db_session: AsyncSession) -> None:
    group = Group(name="Friday Film Club")
    db_session.add(group)
    await db_session.flush()
    active = [User(username=f"active{index}", password_hash="unused") for index in range(2)]
    inactive = User(username="inactive", password_hash="unused", is_active=False)
    db_session.add_all([*active, inactive])
    await db_session.flush()
    for user in [*active, inactive]:
        db_session.add(GroupMembership(group_id=group.id, user_id=user.id))
    movie = Movie(tmdb_id=2, title="Dune", media_type="movie")
    db_session.add(movie)
    await db_session.flush()
    group_movie = GroupMovie(group_id=group.id, movie_id=movie.id, status="watched")
    db_session.add(group_movie)
    await db_session.flush()
    db_session.add_all(
        [
            Review(group_movie_id=group_movie.id, user_id=active[0].id, score=8),
            Review(group_movie_id=group_movie.id, user_id=inactive.id, score=9),
        ]
    )
    await db_session.flush()

    assert await member_count(db_session, group.id) == 2

    await recompute_watched_statuses(db_session, group.id)
    await db_session.flush()
    await db_session.refresh(group_movie)

    assert group_movie.status == "up_next"


def test_recompute_sync_ignores_inactive_members(sync_session: Session) -> None:
    group = Group(name="Friday Film Club")
    sync_session.add(group)
    sync_session.flush()
    active = [User(username=f"active{index}", password_hash="unused") for index in range(2)]
    inactive = User(username="inactive", password_hash="unused", is_active=False)
    sync_session.add_all([*active, inactive])
    sync_session.flush()
    for user in [*active, inactive]:
        sync_session.add(GroupMembership(group_id=group.id, user_id=user.id))
    movie = Movie(tmdb_id=2, title="Dune", media_type="movie")
    sync_session.add(movie)
    sync_session.flush()
    group_movie = GroupMovie(group_id=group.id, movie_id=movie.id, status="watched")
    sync_session.add(group_movie)
    sync_session.flush()
    sync_session.add_all(
        [
            Review(group_movie_id=group_movie.id, user_id=active[0].id, score=8),
            Review(group_movie_id=group_movie.id, user_id=inactive.id, score=9),
        ]
    )
    sync_session.flush()

    recompute_watched_statuses_sync(sync_session, group.id)
    sync_session.flush()
    sync_session.refresh(group_movie)

    assert group_movie.status == "up_next"


async def test_recompute_promotes_and_demotes_with_membership(db_session: AsyncSession) -> None:
    group = Group(name="Friday Film Club")
    db_session.add(group)
    await db_session.flush()
    users = [User(username=f"member{index}", password_hash="unused") for index in range(3)]
    db_session.add_all(users)
    await db_session.flush()
    for user in users:
        db_session.add(GroupMembership(group_id=group.id, user_id=user.id))
    movie = Movie(tmdb_id=1, title="Dune", media_type="movie")
    db_session.add(movie)
    await db_session.flush()
    group_movie = GroupMovie(group_id=group.id, movie_id=movie.id)
    db_session.add(group_movie)
    await db_session.flush()
    db_session.add_all(
        [
            Review(group_movie_id=group_movie.id, user_id=users[0].id, score=8),
            Review(group_movie_id=group_movie.id, user_id=users[1].id, score=9),
        ]
    )
    await db_session.flush()

    await recompute_watched_statuses(db_session, group.id)
    await db_session.flush()
    await db_session.refresh(group_movie)
    assert group_movie.status == "watched"

    fourth = User(username="member3", password_hash="unused")
    db_session.add(fourth)
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=fourth.id))
    await db_session.flush()
    await recompute_watched_statuses(db_session, group.id)
    await db_session.flush()
    await db_session.refresh(group_movie)
    assert group_movie.status == "up_next"
