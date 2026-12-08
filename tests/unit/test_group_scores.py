from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import Group, GroupMembership, GroupMovie, Review
from app.models.movie import Movie
from app.models.user import User
from app.services.group_reads import ReviewSummary, review_summaries
from app.services.groups import get_film_scores, get_group_stats, get_watchlist, set_score


async def _group_fixture(
    db_session: AsyncSession,
    *,
    active_review: bool,
) -> tuple[Group, list[User], User, GroupMovie]:
    group = Group(name="Friday Film Club")
    db_session.add(group)
    await db_session.flush()

    active = [User(username=f"active{index}", password_hash="unused") for index in range(2)]
    inactive = User(username="inactive", password_hash="unused", is_active=False)
    db_session.add_all([*active, inactive])
    await db_session.flush()

    for user in [*active, inactive]:
        db_session.add(GroupMembership(group_id=group.id, user_id=user.id))

    movie = Movie(tmdb_id=999, title="Probe", media_type="movie")
    db_session.add(movie)
    await db_session.flush()

    group_movie = GroupMovie(group_id=group.id, movie_id=movie.id)
    db_session.add(group_movie)
    await db_session.flush()

    db_session.add(Review(group_movie_id=group_movie.id, user_id=inactive.id, score=10))
    if active_review:
        db_session.add(Review(group_movie_id=group_movie.id, user_id=active[0].id, score=8))
    await db_session.flush()

    return group, active, inactive, group_movie


async def test_set_score_does_not_let_inactive_scores_promote(db_session: AsyncSession) -> None:
    group, active, _inactive, group_movie = await _group_fixture(db_session, active_review=False)

    await set_score(db_session, group, active[0], group_movie.id, 8)
    await db_session.refresh(group_movie)

    assert group_movie.status == "up_next"


async def test_group_reads_ignore_inactive_scores(db_session: AsyncSession) -> None:
    group, active, _inactive, group_movie = await _group_fixture(db_session, active_review=True)

    stats = await get_group_stats(db_session, group, active[0])
    scores = await get_film_scores(db_session, group, group_movie.id)
    watchlist = await get_watchlist(db_session, group, active[0])

    assert stats.average_score == 8.0
    assert [row.username for row in stats.member_scores] == ["active0"]
    assert [row.username for row in scores.scores] == ["active0"]
    assert watchlist.films[0].club_score == 8.0
    assert watchlist.films[0].score_count == 1


async def test_bulk_review_stats_requires_membership_in_each_group(db_session: AsyncSession) -> None:
    _group, active, _inactive, group_movie = await _group_fixture(db_session, active_review=True)
    other_group = Group(name="Other Club")
    db_session.add(other_group)
    await db_session.flush()
    other_movie = Movie(tmdb_id=1000, title="Other", media_type="movie")
    db_session.add(other_movie)
    await db_session.flush()
    other_group_movie = GroupMovie(group_id=other_group.id, movie_id=other_movie.id)
    db_session.add(other_group_movie)
    await db_session.flush()
    db_session.add(Review(group_movie_id=other_group_movie.id, user_id=active[0].id, score=10))
    await db_session.flush()

    stats = await review_summaries(db_session, [group_movie.id, other_group_movie.id])

    assert stats == {group_movie.id: ReviewSummary(average=8.0, count=1)}


async def test_only_active_scorer_promotes_the_movie(db_session: AsyncSession) -> None:
    group = Group(name="Friday Film Club")
    scorer = User(username="scorer", password_hash="unused")
    inactive = User(username="inactive2", password_hash="unused", is_active=False)
    db_session.add_all([group, scorer, inactive])
    await db_session.flush()
    db_session.add_all(
        [
            GroupMembership(group_id=group.id, user_id=scorer.id),
            GroupMembership(group_id=group.id, user_id=inactive.id),
        ]
    )
    movie = Movie(tmdb_id=1001, title="Solo", media_type="movie")
    db_session.add(movie)
    await db_session.flush()
    group_movie = GroupMovie(group_id=group.id, movie_id=movie.id)
    db_session.add(group_movie)
    await db_session.flush()

    await set_score(db_session, group, scorer, group_movie.id, 8)
    await db_session.refresh(group_movie)

    assert group_movie.status == "watched"
