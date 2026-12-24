from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import Group, GroupMembership, GroupMovie
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.user import User
from app.services.group_reads import ScoreSummary, score_summaries
from app.services.groups import get_film_scores, get_watchlist, set_score


def _score(user: User, movie: Movie, score: float) -> PersonalEntry:
    return PersonalEntry(user_id=user.id, movie_id=movie.id, status="watched", score=score)


async def _group_fixture(
    db_session: AsyncSession,
    *,
    active_score: bool,
) -> tuple[Group, list[User], User, GroupMovie, Movie]:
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

    db_session.add(_score(inactive, movie, 10))
    if active_score:
        db_session.add(_score(active[0], movie, 8))
    await db_session.flush()

    return group, active, inactive, group_movie, movie


async def test_set_score_does_not_let_inactive_scores_promote(db_session: AsyncSession) -> None:
    group, active, _inactive, group_movie, _movie = await _group_fixture(db_session, active_score=False)

    await set_score(db_session, group, active[0], group_movie.id, 8)
    await db_session.refresh(group_movie)

    assert group_movie.status == "up_next"


async def test_group_reads_ignore_inactive_scores(db_session: AsyncSession) -> None:
    group, active, _inactive, group_movie, _movie = await _group_fixture(db_session, active_score=True)

    scores = await get_film_scores(db_session, group, group_movie.id)
    watchlist = await get_watchlist(db_session, group, active[0])

    assert watchlist.average_score == 8.0
    assert [row.username for row in scores.scores] == ["active0"]
    assert watchlist.films[0].club_score == 8.0
    assert watchlist.films[0].score_count == 1
    assert watchlist.films[0].your_score == 8.0


async def test_score_summaries_require_membership_in_each_group(db_session: AsyncSession) -> None:
    _group, active, _inactive, group_movie, _movie = await _group_fixture(db_session, active_score=True)
    other_group = Group(name="Other Club")
    db_session.add(other_group)
    await db_session.flush()
    other_movie = Movie(tmdb_id=1000, title="Other", media_type="movie")
    db_session.add(other_movie)
    await db_session.flush()
    other_group_movie = GroupMovie(group_id=other_group.id, movie_id=other_movie.id)
    db_session.add(other_group_movie)
    await db_session.flush()
    db_session.add(_score(active[0], other_movie, 10))
    await db_session.flush()

    stats = await score_summaries(db_session, [group_movie.id, other_group_movie.id])

    assert stats == {group_movie.id: ScoreSummary(average=8.0, count=1)}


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


async def test_set_score_writes_the_canonical_personal_entry(db_session: AsyncSession) -> None:
    group = Group(name="Friday Film Club")
    user = User(username="scorer", password_hash="unused")
    db_session.add_all([group, user])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=user.id))
    movie = Movie(tmdb_id=1002, title="Solo", media_type="movie")
    db_session.add(movie)
    await db_session.flush()
    group_movie = GroupMovie(group_id=group.id, movie_id=movie.id)
    db_session.add(group_movie)
    await db_session.flush()

    await set_score(db_session, group, user, group_movie.id, 8.5)

    entry = await db_session.scalar(
        select(PersonalEntry).where(PersonalEntry.user_id == user.id, PersonalEntry.movie_id == movie.id)
    )
    assert entry is not None
    assert entry.status == "watched"
    assert float(entry.score) == 8.5
