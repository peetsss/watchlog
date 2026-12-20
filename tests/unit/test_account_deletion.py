from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.domain.lobby import rules
from app.models.embedding import MovieEmbedding
from app.models.group import Group, GroupComment, GroupMembership, GroupMovie
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.search_event import SearchEvent
from app.models.user import User
from app.services.account_deletion import AccountDeletion, AccountDeletionBlockedError
from app.services.embeddings import EMBED_DIMENSIONS
from app.services.recommendations import pool_options_from_settings
from tests.unit.lock_order import labels, record_sync_locks


def _vector(*values: float) -> list[float]:
    vector = [0.0] * EMBED_DIMENSIONS
    for index, value in enumerate(values):
        vector[index] = value
    return vector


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


def test_rebuilds_ready_open_room_pool_from_remaining_members(
    sync_session: Session,
    test_settings: Settings,
) -> None:
    alice = User(username="alice", password_hash="unused")
    bob = User(username="bob", password_hash="unused")
    departed_seen = Movie(tmdb_id=951001, title="Departed seen", media_type="movie", popularity=100.0)
    remaining_seen = Movie(tmdb_id=951002, title="Remaining seen", media_type="movie", popularity=90.0)
    liked_a = Movie(tmdb_id=951003, title="Liked A", media_type="movie", popularity=80.0)
    liked_b = Movie(tmdb_id=951004, title="Liked B", media_type="movie", popularity=70.0)
    candidate_a = Movie(tmdb_id=951005, title="Candidate A", media_type="movie", popularity=1.0)
    candidate_b = Movie(tmdb_id=951006, title="Candidate B", media_type="movie", popularity=2.0)
    sync_session.add_all([alice, bob, departed_seen, remaining_seen, liked_a, liked_b, candidate_a, candidate_b])
    sync_session.flush()
    sync_session.add_all(
        [
            PersonalEntry(user_id=alice.id, movie_id=departed_seen.id, status="seen"),
            PersonalEntry(user_id=alice.id, movie_id=liked_a.id, status="watched", score=8),
            PersonalEntry(user_id=bob.id, movie_id=remaining_seen.id, status="seen"),
            PersonalEntry(user_id=bob.id, movie_id=liked_b.id, status="watched", score=8),
            MovieEmbedding(
                movie_id=liked_a.id,
                model=test_settings.embedding_model,
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(1.0, 0.0),
            ),
            MovieEmbedding(
                movie_id=liked_b.id,
                model=test_settings.embedding_model,
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(0.0, 1.0),
            ),
            MovieEmbedding(
                movie_id=candidate_a.id,
                model=test_settings.embedding_model,
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(1.0, 0.0),
            ),
            MovieEmbedding(
                movie_id=candidate_b.id,
                model=test_settings.embedding_model,
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(0.0, 1.0),
            ),
        ]
    )
    lobby = Lobby(
        type="open",
        status="ready",
        pool=[remaining_seen.id],
        pool_strategy=rules.POOL_POPULAR,
        finalists=[],
        version=0,
        use_group_taste=False,
        use_member_taste=True,
    )
    sync_session.add(lobby)
    sync_session.flush()
    bob_seat = LobbyParticipant(lobby_id=lobby.id, user_id=bob.id, display_name=bob.username)
    alice_seat = LobbyParticipant(lobby_id=lobby.id, user_id=alice.id, display_name=alice.username)
    sync_session.add_all([bob_seat, alice_seat])
    sync_session.flush()
    lobby.host_participant_id = bob_seat.id
    sync_session.commit()
    alice_id, lobby_id = alice.id, lobby.id

    AccountDeletion.delete(
        sync_session,
        alice,
        embedding_model=test_settings.embedding_model,
        embedding_model_digest=test_settings.embedding_model_digest,
        pool_options=pool_options_from_settings(test_settings),
    )
    sync_session.commit()
    sync_session.expire_all()

    stored = sync_session.get(Lobby, lobby_id)
    assert stored is not None
    assert sync_session.get(User, alice_id) is None
    assert stored.pool_strategy == rules.POOL_TASTE
    assert stored.pool[0] == candidate_b.id
    assert departed_seen.id in stored.pool
    assert liked_a.id in stored.pool
    assert candidate_a.id in stored.pool
    assert remaining_seen.id not in stored.pool
    assert liked_b.id not in stored.pool


def test_account_deletion_locks_sorted_groups_then_lobbies(
    sync_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = User(username="alice", password_hash="unused")
    other = User(username="bob", password_hash="unused")
    groups = [
        Group(id=UUID("00000000-0000-0000-0000-000000000003"), name="Group 3"),
        Group(id=UUID("00000000-0000-0000-0000-000000000001"), name="Group 1"),
    ]
    sync_session.add_all([user, other, *groups])
    sync_session.flush()
    for group in groups:
        sync_session.add_all(
            [
                GroupMembership(group_id=group.id, user_id=user.id),
                GroupMembership(group_id=group.id, user_id=other.id),
            ]
        )
    lobbies = [
        Lobby(
            id=UUID("00000000-0000-0000-0000-000000000012"),
            type="open",
            status="ready",
            pool=[],
            finalists=[],
            version=0,
        ),
        Lobby(
            id=UUID("00000000-0000-0000-0000-000000000011"),
            type="open",
            status="ready",
            pool=[],
            finalists=[],
            version=0,
        ),
    ]
    sync_session.add_all(lobbies)
    sync_session.flush()
    for lobby in lobbies:
        other_seat = LobbyParticipant(lobby_id=lobby.id, user_id=other.id, display_name=other.username)
        seat = LobbyParticipant(lobby_id=lobby.id, user_id=user.id, display_name=user.username)
        sync_session.add_all([other_seat, seat])
        sync_session.flush()
        lobby.host_participant_id = other_seat.id
    sync_session.commit()
    records = record_sync_locks(sync_session, monkeypatch)

    AccountDeletion.delete(sync_session, user)

    assert labels(records) == ["user", "group", "lobby"]
    assert "order by groups.id" in records[1].statement
    assert "for update of groups" in records[1].statement
    assert "order by lobbies.id" in records[2].statement
    assert len(records[1].params) == 2
    assert list(records[1].params) == sorted(records[1].params)


def test_rebuilds_ready_open_room_pool_without_explicit_config(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alice = User(username="alice", password_hash="unused")
    bob = User(username="bob", password_hash="unused")
    liked = Movie(tmdb_id=952001, title="Liked", media_type="movie", popularity=1.0)
    close = Movie(tmdb_id=952002, title="Close", media_type="movie", popularity=2.0)
    far = Movie(tmdb_id=952003, title="Far", media_type="movie", popularity=100.0)
    sync_session.add_all([alice, bob, liked, close, far])
    sync_session.flush()
    sync_session.add_all(
        [
            PersonalEntry(user_id=bob.id, movie_id=liked.id, status="watched", score=8),
            MovieEmbedding(
                movie_id=liked.id,
                model=test_settings.embedding_model,
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(1.0, 0.0),
            ),
            MovieEmbedding(
                movie_id=close.id,
                model=test_settings.embedding_model,
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(0.9, 0.1),
            ),
            MovieEmbedding(
                movie_id=far.id,
                model=test_settings.embedding_model,
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(0.0, 1.0),
            ),
        ]
    )
    lobby = Lobby(
        type="open",
        status="ready",
        pool=[],
        pool_strategy=rules.POOL_POPULAR,
        finalists=[],
        version=0,
        use_group_taste=False,
        use_member_taste=True,
    )
    sync_session.add(lobby)
    sync_session.flush()
    bob_seat = LobbyParticipant(lobby_id=lobby.id, user_id=bob.id, display_name=bob.username)
    alice_seat = LobbyParticipant(lobby_id=lobby.id, user_id=alice.id, display_name=alice.username)
    sync_session.add_all([bob_seat, alice_seat])
    sync_session.flush()
    lobby.host_participant_id = bob_seat.id
    sync_session.commit()
    lobby_id = lobby.id
    monkeypatch.setattr("app.services.account_deletion.get_settings", lambda: test_settings)

    AccountDeletion.delete(sync_session, alice)
    sync_session.commit()
    sync_session.expire_all()

    stored = sync_session.get(Lobby, lobby_id)
    assert stored is not None
    assert stored.pool_strategy == rules.POOL_TASTE
    assert stored.pool == [close.id, far.id]
