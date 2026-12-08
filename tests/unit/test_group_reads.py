from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import Group, GroupMembership, GroupMovie
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.user import User
from app.services.group_reads import GroupSnapshot
from app.services.groups import list_groups


async def test_list_groups_bulk_loads_summaries(db_session: AsyncSession) -> None:
    user = User(username="alice", password_hash="unused")
    inactive = User(username="inactive", password_hash="unused", is_active=False)
    db_session.add_all([user, inactive])
    await db_session.flush()
    for index in range(3):
        group = Group(name=f"Club {index}")
        db_session.add(group)
        await db_session.flush()
        db_session.add(GroupMembership(group_id=group.id, user_id=user.id, role="admin"))
        if index == 0:
            db_session.add(GroupMembership(group_id=group.id, user_id=inactive.id))
        movie = Movie(tmdb_id=100 + index, title=f"Film {index}", media_type="movie")
        db_session.add(movie)
        await db_session.flush()
        db_session.add(GroupMovie(group_id=group.id, movie_id=movie.id))
    await db_session.flush()
    first_group = await db_session.scalar(select(Group).where(Group.name == "Club 0"))
    assert first_group is not None
    lobby = Lobby(type="group", group_id=first_group.id, status="ready", pool=[], finalists=[], version=0)
    db_session.add(lobby)
    await db_session.flush()
    db_session.add(LobbyParticipant(lobby_id=lobby.id, user_id=user.id, display_name=user.username))
    await db_session.flush()

    statements: list[str] = []

    def before_execute(*args: object) -> None:
        statements.append(str(args[2]))

    engine = db_session.bind.sync_engine
    event.listen(engine, "before_cursor_execute", before_execute)
    try:
        result = await list_groups(db_session, user)
    finally:
        event.remove(engine, "before_cursor_execute", before_execute)

    assert len(result.groups) == 3
    assert all(group.film_count == 1 for group in result.groups)
    assert all("inactive" not in {member.username for member in group.members} for group in result.groups)
    assert result.groups[0].active_lobby is not None
    assert result.groups[0].active_lobby.player_count == 1
    assert len(statements) <= 9


async def test_group_snapshot_loads_detail_and_films(db_session: AsyncSession) -> None:
    user = User(username="alice", password_hash="unused")
    group = Group(name="Friday Film Club", description="Weekly picks")
    movie = Movie(tmdb_id=900100, title="Dune", media_type="movie")
    db_session.add_all([user, group, movie])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=user.id, role="admin"))
    db_session.add(GroupMovie(group_id=group.id, movie_id=movie.id))
    await db_session.flush()

    snapshot = await GroupSnapshot.load(db_session, group, user)
    films = await snapshot.films(db_session, user.id)

    detail = snapshot.detail()
    assert detail.id == group.id
    assert detail.member_count == 1
    assert detail.film_count == 1
    assert [film.movie.title for film in films] == ["Dune"]
