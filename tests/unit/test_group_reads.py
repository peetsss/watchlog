from datetime import UTC, datetime

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.group import Group, GroupMembership, GroupMovie
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.user import User
from app.services.group_reads import GroupSnapshot, build_group_cards, load_group_preview
from app.services.groups import list_groups
from app.services.home import get_home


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


async def test_group_preview_does_not_load_the_snapshot(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = User(username="alice", password_hash="unused")
    inactive = User(username="inactive", password_hash="unused", is_active=False)
    group = Group(name="Friday Film Club")
    movie = Movie(tmdb_id=910000, title="Dune", media_type="movie")
    db_session.add_all([user, inactive, group, movie])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=user.id, role="admin"))
    db_session.add(GroupMembership(group_id=group.id, user_id=inactive.id))
    db_session.add(GroupMovie(group_id=group.id, movie_id=movie.id))
    await db_session.flush()

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("the preview must not load the full snapshot")

    monkeypatch.setattr(GroupSnapshot, "load", classmethod(refuse))
    monkeypatch.setattr(GroupSnapshot, "load_many", classmethod(refuse))

    preview = await load_group_preview(db_session, group, user)

    assert preview.member_count == 1
    assert preview.film_count == 1
    assert preview.is_member is True


async def test_group_snapshot_loads_detail_and_scoped_ordered_films(db_session: AsyncSession) -> None:
    user = User(username="alice", password_hash="unused")
    group = Group(name="Friday Film Club", description="Weekly picks")
    other_group = Group(name="Saturday Club")
    older = Movie(tmdb_id=900100, title="Dune", media_type="movie")
    newer = Movie(tmdb_id=900101, title="Arrival", media_type="movie")
    foreign = Movie(tmdb_id=900102, title="Heat", media_type="movie")
    db_session.add_all([user, group, other_group, older, newer, foreign])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=user.id, role="admin"))
    db_session.add(GroupMembership(group_id=other_group.id, user_id=user.id, role="admin"))
    db_session.add_all(
        [
            GroupMovie(
                group_id=group.id,
                movie_id=older.id,
                added_at=datetime(2026, 1, 1, tzinfo=UTC),
            ),
            GroupMovie(
                group_id=group.id,
                movie_id=newer.id,
                added_at=datetime(2026, 1, 2, tzinfo=UTC),
            ),
            GroupMovie(group_id=other_group.id, movie_id=foreign.id),
        ]
    )
    await db_session.flush()

    snapshot = await GroupSnapshot.load(db_session, group, user)
    films = await snapshot.films(db_session, user.id)

    detail = snapshot.detail()
    assert detail.id == group.id
    assert detail.member_count == 1
    assert detail.film_count == 2
    assert [film.movie.title for film in films] == ["Arrival", "Dune"]
    assert [movie.title for movie in snapshot.up_next] == ["Arrival", "Dune"]
    assert [movie.title for movie in snapshot.posters] == ["Arrival", "Dune"]


async def test_home_does_not_fetch_the_group_row(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = User(username="alice", password_hash="unused")
    group = Group(name="Friday Film Club")
    db_session.add_all([user, group])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=user.id, role="admin"))
    await db_session.commit()
    fetched: list[type[object]] = []
    original = AsyncSession.get

    async def spy(self: AsyncSession, entity: type[object], ident: object, **kwargs: object) -> object:
        fetched.append(entity)
        return await original(self, entity, ident, **kwargs)

    monkeypatch.setattr(AsyncSession, "get", spy)

    await get_home(db_session, user)

    assert Group not in fetched


async def test_group_cards_include_posters_and_last_watched(db_session: AsyncSession) -> None:
    user = User(username="alice", password_hash="unused")
    group = Group(name="Friday Film Club")
    db_session.add_all([user, group])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=user.id, role="admin"))
    movies = [Movie(tmdb_id=920000 + index, title=f"Film {index}", media_type="movie") for index in range(4)]
    db_session.add_all(movies)
    await db_session.flush()
    for index, movie in enumerate(movies):
        db_session.add(
            GroupMovie(
                group_id=group.id,
                movie_id=movie.id,
                status="watched" if index == 2 else "up_next",
                added_at=datetime(2026, 1, index + 1, tzinfo=UTC),
            )
        )
    await db_session.flush()

    cards = await build_group_cards(db_session, [group], user)

    assert [movie.title for movie in cards[0].posters] == ["Film 3", "Film 2", "Film 1"]
    assert cards[0].last_watched is not None
    assert cards[0].last_watched.title == "Film 2"


async def test_group_snapshot_projections_do_not_query(db_session: AsyncSession) -> None:
    user = User(username="alice", password_hash="unused")
    group = Group(name="Friday Film Club")
    movie = Movie(tmdb_id=930000, title="Dune", media_type="movie")
    db_session.add_all([user, group, movie])
    await db_session.flush()
    db_session.add(GroupMembership(group_id=group.id, user_id=user.id, role="admin"))
    db_session.add(GroupMovie(group_id=group.id, movie_id=movie.id))
    await db_session.flush()
    snapshot = await GroupSnapshot.load(db_session, group, user)

    statements: list[str] = []

    def before_execute(*args: object) -> None:
        statements.append(str(args[2]))

    engine = db_session.bind.sync_engine
    event.listen(engine, "before_cursor_execute", before_execute)
    try:
        assert snapshot.film_count == 1
        assert snapshot.posters[0].title == "Dune"
        assert snapshot.last_watched is None
        assert len(snapshot.up_next) == 1
        snapshot.detail()
        snapshot.card()
    finally:
        event.remove(engine, "before_cursor_execute", before_execute)

    assert statements == []
