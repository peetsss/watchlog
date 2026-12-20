from datetime import date

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import Group, GroupMembership, GroupMovie
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.user import User
from app.services.home import HomeSnapshot


async def test_home_snapshot_projects_without_querying(db_session: AsyncSession) -> None:
    user = User(username="alice", password_hash="unused")
    group = Group(name="Friday Film Club")
    movie = Movie(tmdb_id=940001, title="Dune", media_type="movie", release_date=date(2021, 10, 22))
    db_session.add_all([user, group, movie])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=user.id))
    group_movie = GroupMovie(group_id=group.id, movie_id=movie.id, status="watched")
    db_session.add(group_movie)
    await db_session.flush()
    db_session.add(PersonalEntry(user_id=user.id, movie_id=movie.id, status="watched", score=8))
    await db_session.commit()

    snapshot = await HomeSnapshot.load(db_session, user)

    statements: list[str] = []

    def before_execute(*args: object) -> None:
        statements.append(str(args[2]))

    engine = db_session.bind.sync_engine
    event.listen(engine, "before_cursor_execute", before_execute)
    try:
        assert snapshot.watched_count == 1
        assert snapshot.summaries[0].film_count == 1
        assert snapshot.featured is not None
        assert snapshot.featured.last_watched is not None
        assert snapshot.featured.last_watched.film_id == group_movie.id
    finally:
        event.remove(engine, "before_cursor_execute", before_execute)

    assert statements == []
