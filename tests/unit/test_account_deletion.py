import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.group import Group, GroupComment, GroupMembership, GroupMovie
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.search_event import SearchEvent
from app.models.user import User
from app.services.account_deletion import AccountDeletion, AccountDeletionBlockedError


def _account_with_group(session: Session, *, with_member: bool) -> tuple[User, User | None, Lobby]:
    user = User(username="alice", password_hash="unused")
    group = Group(name="Friday Film Club")
    movie = Movie(tmdb_id=950001, title="Dune", media_type="movie")
    session.add_all([user, group, movie])
    session.flush()
    session.add(GroupMembership(group_id=group.id, user_id=user.id))
    group_movie = GroupMovie(group_id=group.id, movie_id=movie.id, status="watched")
    session.add(group_movie)
    session.flush()
    session.add(PersonalEntry(user_id=user.id, movie_id=movie.id, status="watched", score=8))
    session.add(GroupComment(group_movie_id=group_movie.id, user_id=user.id, comment="Loved it"))
    lobby = Lobby(type="group", group_id=group.id, status="ready", pool=[], finalists=[], version=0)
    session.add(lobby)
    session.flush()
    host_seat = LobbyParticipant(lobby_id=lobby.id, user_id=user.id, display_name=user.username)
    session.add(host_seat)
    other = None
    if with_member:
        other = User(username="bob", password_hash="unused")
        session.add(other)
        session.flush()
        session.add(GroupMembership(group_id=group.id, user_id=other.id))
        session.add(LobbyParticipant(lobby_id=lobby.id, user_id=other.id, display_name=other.username))
    session.flush()
    lobby.host_participant_id = host_seat.id
    session.commit()
    return user, other, lobby


def test_deletes_an_account_and_hands_the_host_seat_on(sync_session: Session) -> None:
    user, other, lobby = _account_with_group(sync_session, with_member=True)
    assert other is not None
    user_id, other_id, lobby_id = user.id, other.id, lobby.id
    film_id = sync_session.scalar(select(GroupMovie.id))
    assert film_id is not None
    sync_session.add_all(
        [
            SearchEvent(viewer_key=f"member:{user_id}", event_type="search", query="Dune"),
            SearchEvent(viewer_key=f"member:{other_id}", event_type="search", query="Dune"),
        ]
    )
    sync_session.commit()

    deletion = AccountDeletion.delete(sync_session, user)
    sync_session.commit()

    assert sync_session.get(User, user_id) is None
    assert sync_session.scalar(select(GroupMembership).where(GroupMembership.user_id == user_id)) is None
    assert sync_session.scalar(select(PersonalEntry).where(PersonalEntry.user_id == user_id)) is None
    assert sync_session.scalar(select(GroupComment).where(GroupComment.user_id == user_id)) is None
    stored_film = sync_session.get(GroupMovie, film_id)
    assert stored_film is not None and stored_film.status == "up_next"
    assert sync_session.scalar(select(SearchEvent).where(SearchEvent.viewer_key == f"member:{user_id}")) is None
    assert sync_session.scalar(select(SearchEvent).where(SearchEvent.viewer_key == f"member:{other_id}")) is not None
    assert sync_session.get(User, other_id) is not None

    stored = sync_session.get(Lobby, lobby_id)
    assert stored is not None
    seat = sync_session.get(LobbyParticipant, stored.host_participant_id)
    assert seat is not None and seat.user_id == other_id
    assert [event.reason for event in deletion.events] == ["account_deleted"]


def test_refuses_to_delete_the_last_member_of_a_group(sync_session: Session) -> None:
    user, _, _ = _account_with_group(sync_session, with_member=False)
    user_id = user.id

    with pytest.raises(AccountDeletionBlockedError, match="last member"):
        AccountDeletion.delete(sync_session, user)

    assert sync_session.get(User, user_id) is not None
