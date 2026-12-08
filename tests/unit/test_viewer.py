from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import Group, GroupMembership, GroupMovie, Review
from app.models.movie import Movie
from app.models.user import User
from app.services.viewer import color_for, initials_for, session_viewer_for, viewer_stats


def test_initials_for_usernames() -> None:
    assert initials_for("alice") == "AL"
    assert initials_for("Maya Chen") == "MC"
    assert initials_for("a.b") == "AB"
    assert initials_for("  ") == "?"
    assert initials_for("a") == "A"


def test_color_is_deterministic() -> None:
    assert color_for(1) == color_for(1)
    assert color_for(1) == color_for(6)
    assert color_for("Maya Chen") == color_for("Maya Chen")
    assert color_for("Maya Chen").startswith("#")


def test_session_viewer_for_user() -> None:
    user = User(id=1, username="alice", password_hash="unused", is_active=True)

    viewer = session_viewer_for(user)

    assert viewer.mode == "member"
    assert viewer.id == "1"
    assert viewer.name == "alice"
    assert viewer.initials == "AL"
    assert viewer.color.startswith("#")
    assert viewer.is_guest is False
    assert viewer.email_verified is False


async def test_viewer_stats_counts_only_watched_titles(db_session: AsyncSession) -> None:
    user = User(username="alice", password_hash="unused")
    group = Group(name="Friday Film Club")
    watched_movie = Movie(tmdb_id=1001, title="Watched", media_type="movie")
    up_next_movie = Movie(tmdb_id=1002, title="Up next", media_type="movie")
    db_session.add_all([user, group, watched_movie, up_next_movie])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=user.id, role="member"))
    watched = GroupMovie(group_id=group.id, movie_id=watched_movie.id, status="watched")
    up_next = GroupMovie(group_id=group.id, movie_id=up_next_movie.id, status="up_next")
    db_session.add_all([watched, up_next])
    await db_session.flush()
    db_session.add_all(
        [
            Review(group_movie_id=watched.id, user_id=user.id, score=8),
            Review(group_movie_id=up_next.id, user_id=user.id, score=6),
        ]
    )
    await db_session.commit()

    stats = await viewer_stats(db_session, user.id)

    assert stats.titles_watched == 1
    assert stats.average_score == 8.0


async def test_viewer_stats_averages_per_title_across_groups(db_session: AsyncSession) -> None:
    user = User(username="alice", password_hash="unused")
    first = Group(name="First Club")
    second = Group(name="Second Club")
    shared_movie = Movie(tmdb_id=2001, title="Shared", media_type="movie")
    other_movie = Movie(tmdb_id=2002, title="Other", media_type="movie")
    db_session.add_all([user, first, second, shared_movie, other_movie])
    await db_session.flush()
    db_session.add_all(
        [
            GroupMembership(group_id=first.id, user_id=user.id, role="member"),
            GroupMembership(group_id=second.id, user_id=user.id, role="member"),
        ]
    )
    first_shared = GroupMovie(group_id=first.id, movie_id=shared_movie.id, status="watched")
    second_shared = GroupMovie(group_id=second.id, movie_id=shared_movie.id, status="watched")
    first_other = GroupMovie(group_id=first.id, movie_id=other_movie.id, status="watched")
    db_session.add_all([first_shared, second_shared, first_other])
    await db_session.flush()
    db_session.add_all(
        [
            Review(group_movie_id=first_shared.id, user_id=user.id, score=8),
            Review(group_movie_id=second_shared.id, user_id=user.id, score=6),
            Review(group_movie_id=first_other.id, user_id=user.id, score=4),
        ]
    )
    await db_session.commit()

    stats = await viewer_stats(db_session, user.id)

    assert stats.titles_watched == 2
    assert stats.average_score == 5.5


async def test_viewer_stats_counts_a_watched_title_without_a_personal_score(
    db_session: AsyncSession,
) -> None:
    user = User(username="alice", password_hash="unused")
    group = Group(name="Friday Film Club")
    movie = Movie(tmdb_id=3001, title="Watched", media_type="movie")
    db_session.add_all([user, group, movie])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=user.id, role="member"))
    db_session.add(GroupMovie(group_id=group.id, movie_id=movie.id, status="watched"))
    await db_session.commit()

    stats = await viewer_stats(db_session, user.id)

    assert stats.titles_watched == 1
    assert stats.average_score is None


async def test_viewer_stats_ignores_watched_titles_in_groups_the_user_never_joined(
    db_session: AsyncSession,
) -> None:
    user = User(username="alice", password_hash="unused")
    group = Group(name="Former Club")
    movie = Movie(tmdb_id=4001, title="Watched", media_type="movie")
    db_session.add_all([user, group, movie])
    await db_session.flush()
    db_session.add(GroupMovie(group_id=group.id, movie_id=movie.id, status="watched"))
    await db_session.commit()

    stats = await viewer_stats(db_session, user.id)

    assert stats.titles_watched == 0
    assert stats.average_score is None


async def test_viewer_stats_ignores_a_left_group_score(db_session: AsyncSession) -> None:
    user = User(username="alice", password_hash="unused")
    current = Group(name="Current Club")
    old = Group(name="Old Club")
    movie = Movie(tmdb_id=5001, title="Shared", media_type="movie")
    db_session.add_all([user, current, old, movie])
    await db_session.flush()
    current_membership = GroupMembership(group_id=current.id, user_id=user.id, role="member")
    old_membership = GroupMembership(group_id=old.id, user_id=user.id, role="member")
    db_session.add_all([current_membership, old_membership])
    current_film = GroupMovie(group_id=current.id, movie_id=movie.id, status="watched")
    old_film = GroupMovie(group_id=old.id, movie_id=movie.id, status="watched")
    db_session.add_all([current_film, old_film])
    await db_session.flush()
    db_session.add_all(
        [
            Review(group_movie_id=current_film.id, user_id=user.id, score=8),
            Review(group_movie_id=old_film.id, user_id=user.id, score=4),
        ]
    )
    await db_session.commit()
    await db_session.delete(old_membership)
    await db_session.commit()

    stats = await viewer_stats(db_session, user.id)

    assert stats.titles_watched == 1
    assert stats.average_score == 8.0


async def test_viewer_stats_only_averages_the_viewers_scores(db_session: AsyncSession) -> None:
    alice = User(username="alice", password_hash="unused")
    bob = User(username="bob", password_hash="unused")
    group = Group(name="Friday Film Club")
    movie = Movie(tmdb_id=6001, title="Watched", media_type="movie")
    db_session.add_all([alice, bob, group, movie])
    await db_session.flush()
    db_session.add_all(
        [
            GroupMembership(group_id=group.id, user_id=alice.id, role="member"),
            GroupMembership(group_id=group.id, user_id=bob.id, role="member"),
        ]
    )
    film = GroupMovie(group_id=group.id, movie_id=movie.id, status="watched")
    db_session.add(film)
    await db_session.flush()
    db_session.add_all(
        [
            Review(group_movie_id=film.id, user_id=alice.id, score=8),
            Review(group_movie_id=film.id, user_id=bob.id, score=4),
        ]
    )
    await db_session.commit()

    stats = await viewer_stats(db_session, alice.id)

    assert stats.titles_watched == 1
    assert stats.average_score == 8.0


async def test_viewer_stats_excludes_up_next_scores_for_the_same_title(
    db_session: AsyncSession,
) -> None:
    user = User(username="alice", password_hash="unused")
    first = Group(name="First Club")
    second = Group(name="Second Club")
    movie = Movie(tmdb_id=7001, title="Shared", media_type="movie")
    db_session.add_all([user, first, second, movie])
    await db_session.flush()
    db_session.add_all(
        [
            GroupMembership(group_id=first.id, user_id=user.id, role="member"),
            GroupMembership(group_id=second.id, user_id=user.id, role="member"),
        ]
    )
    watched = GroupMovie(group_id=first.id, movie_id=movie.id, status="watched")
    up_next = GroupMovie(group_id=second.id, movie_id=movie.id, status="up_next")
    db_session.add_all([watched, up_next])
    await db_session.flush()
    db_session.add_all(
        [
            Review(group_movie_id=watched.id, user_id=user.id, score=8),
            Review(group_movie_id=up_next.id, user_id=user.id, score=4),
        ]
    )
    await db_session.commit()

    stats = await viewer_stats(db_session, user.id)

    assert stats.titles_watched == 1
    assert stats.average_score == 8.0
