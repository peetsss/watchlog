from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.domain.lobby import rules
from app.models.embedding import MovieEmbedding
from app.models.group import Group, GroupMembership, GroupMovie
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.user import User
from app.realtime.events import LobbyChanged
from app.services.embeddings import EMBED_DIMENSIONS
from scripts import admin
from tests.unit.lock_order import labels, record_sync_locks


def _vector(*values: float) -> list[float]:
    vector = [0.0] * EMBED_DIMENSIONS
    for index, value in enumerate(values):
        vector[index] = value
    return vector


def test_admin_disable_reassigns_the_lobby_host_and_publishes(
    sync_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host = User(username="host", password_hash="unused")
    member = User(username="member", password_hash="unused")
    group = Group(name="Friday Film Club")
    sync_session.add_all([host, member, group])
    sync_session.flush()
    sync_session.add_all(
        [
            GroupMembership(group_id=group.id, user_id=host.id),
            GroupMembership(group_id=group.id, user_id=member.id),
        ]
    )
    lobby = Lobby(type="open", status="ready", pool=[], pool_index=0, finalists=[], version=0)
    sync_session.add(lobby)
    sync_session.flush()
    host_participant = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    member_participant = LobbyParticipant(lobby_id=lobby.id, user_id=member.id, display_name=member.username)
    sync_session.add_all([host_participant, member_participant])
    sync_session.flush()
    lobby.host_participant_id = host_participant.id
    sync_session.commit()

    published: list[LobbyChanged] = []
    monkeypatch.setattr(admin, "_publish", lambda events: published.extend(events))
    epoch_before = host.session_epoch

    admin.cmd_user(sync_session, SimpleNamespace(action="disable", username="host"))

    assert host.is_active is False
    assert host.session_epoch == epoch_before + 1
    assert sync_session.get(LobbyParticipant, host_participant.id) is None
    assert lobby.host_participant_id == member_participant.id
    assert [event.reason for event in published] == ["member_disabled"]
    assert published[0].lobby_id == lobby.id
    assert published[0].version == 1


def test_admin_disable_and_enable_recompute_watched_statuses(
    sync_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reviewer = User(username="reviewer", password_hash="unused")
    other_reviewer = User(username="other", password_hash="unused")
    remaining = User(username="remaining", password_hash="unused")
    group = Group(name="Friday Film Club")
    movie = Movie(tmdb_id=999, title="Dune", media_type="movie")
    sync_session.add_all([reviewer, other_reviewer, remaining, group, movie])
    sync_session.flush()
    sync_session.add_all(
        [
            GroupMembership(group_id=group.id, user_id=reviewer.id),
            GroupMembership(group_id=group.id, user_id=other_reviewer.id),
            GroupMembership(group_id=group.id, user_id=remaining.id),
        ]
    )
    group_movie = GroupMovie(group_id=group.id, movie_id=movie.id, status="watched")
    sync_session.add(group_movie)
    sync_session.flush()
    sync_session.add_all(
        [
            PersonalEntry(user_id=reviewer.id, movie_id=movie.id, status="watched", score=8),
            PersonalEntry(user_id=other_reviewer.id, movie_id=movie.id, status="watched", score=9),
        ]
    )
    sync_session.commit()

    monkeypatch.setattr(admin, "_publish", lambda events: None)
    epoch_before = reviewer.session_epoch

    admin.cmd_user(sync_session, SimpleNamespace(action="disable", username="reviewer"))
    sync_session.refresh(group_movie)
    sync_session.refresh(reviewer)
    assert reviewer.session_epoch == epoch_before + 1
    assert group_movie.status == "up_next"

    admin.cmd_user(sync_session, SimpleNamespace(action="enable", username="reviewer"))
    sync_session.refresh(group_movie)
    sync_session.refresh(reviewer)
    assert reviewer.session_epoch == epoch_before + 1
    assert group_movie.status == "watched"


def test_admin_disable_rebuilds_ready_open_room_pool(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host = User(username="host", password_hash="unused")
    member = User(username="member", password_hash="unused")
    host_seen = Movie(tmdb_id=961001, title="Host seen", media_type="movie", popularity=100.0)
    member_seen = Movie(tmdb_id=961002, title="Member seen", media_type="movie", popularity=90.0)
    host_liked = Movie(tmdb_id=961003, title="Host liked", media_type="movie", popularity=80.0)
    member_liked = Movie(tmdb_id=961004, title="Member liked", media_type="movie", popularity=70.0)
    candidate_a = Movie(tmdb_id=961005, title="Candidate A", media_type="movie", popularity=1.0)
    candidate_b = Movie(tmdb_id=961006, title="Candidate B", media_type="movie", popularity=2.0)
    sync_session.add_all(
        [
            host,
            member,
            host_seen,
            member_seen,
            host_liked,
            member_liked,
            candidate_a,
            candidate_b,
        ]
    )
    sync_session.flush()
    sync_session.add_all(
        [
            PersonalEntry(user_id=host.id, movie_id=host_seen.id, status="seen"),
            PersonalEntry(user_id=host.id, movie_id=host_liked.id, status="watched", score=8),
            PersonalEntry(user_id=member.id, movie_id=member_seen.id, status="seen"),
            PersonalEntry(user_id=member.id, movie_id=member_liked.id, status="watched", score=8),
            MovieEmbedding(
                movie_id=host_liked.id,
                model=test_settings.embedding_model,
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(1.0, 0.0),
            ),
            MovieEmbedding(
                movie_id=member_liked.id,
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
        pool=[],
        pool_strategy=rules.POOL_POPULAR,
        finalists=[],
        version=0,
        use_group_taste=False,
        use_member_taste=True,
    )
    sync_session.add(lobby)
    sync_session.flush()
    host_seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    member_seat = LobbyParticipant(lobby_id=lobby.id, user_id=member.id, display_name=member.username)
    sync_session.add_all([host_seat, member_seat])
    sync_session.flush()
    lobby.host_participant_id = host_seat.id
    sync_session.commit()
    lobby_id, host_seat_id = lobby.id, host_seat.id
    monkeypatch.setattr(admin, "_publish", lambda events: None)

    admin.cmd_user(sync_session, SimpleNamespace(action="disable", username="host"), test_settings)
    sync_session.expire_all()

    stored = sync_session.get(Lobby, lobby_id)
    assert stored is not None
    assert stored.host_participant_id == member_seat.id
    assert sync_session.get(LobbyParticipant, host_seat_id) is None
    assert stored.pool_strategy == rules.POOL_TASTE
    assert stored.pool[0] == candidate_b.id
    assert host_seen.id in stored.pool
    assert host_liked.id in stored.pool
    assert candidate_a.id in stored.pool
    assert member_seen.id not in stored.pool
    assert member_liked.id not in stored.pool


class FakeRedis:
    def __init__(self, failing: bool = False) -> None:
        self.failing = failing
        self.deleted: list[str] = []

    def smembers(self, key: str) -> set[str]:
        if self.failing:
            raise RuntimeError("redis unavailable")
        return {"first", "second"}

    def delete(self, *keys: str) -> int:
        self.deleted.extend(keys)
        return len(keys)

    def close(self) -> None:
        return None


def test_admin_revoke_sessions_bumps_the_epoch_before_redis(
    sync_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = User(username="alice", password_hash="unused")
    sync_session.add(user)
    sync_session.commit()
    epoch_before = user.session_epoch
    fake = FakeRedis()

    monkeypatch.setattr(admin, "Settings", lambda: SimpleNamespace(redis_url="redis://unused"))
    monkeypatch.setattr(admin, "Redis", SimpleNamespace(from_url=lambda *args, **kwargs: fake))

    admin.cmd_user(sync_session, SimpleNamespace(action="revoke-sessions", username="alice"))

    sync_session.refresh(user)
    assert user.session_epoch == epoch_before + 1
    assert len(fake.deleted) == 3


def test_admin_revoke_sessions_persists_the_epoch_when_redis_fails(
    sync_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = User(username="alice", password_hash="unused")
    sync_session.add(user)
    sync_session.commit()
    epoch_before = user.session_epoch

    monkeypatch.setattr(admin, "Settings", lambda: SimpleNamespace(redis_url="redis://unused"))
    monkeypatch.setattr(admin, "Redis", SimpleNamespace(from_url=lambda *args, **kwargs: FakeRedis(failing=True)))

    with pytest.raises(RuntimeError, match="redis unavailable"):
        admin.cmd_user(sync_session, SimpleNamespace(action="revoke-sessions", username="alice"))

    sync_session.expire_all()
    refreshed = sync_session.get(User, user.id)
    assert refreshed is not None
    assert refreshed.session_epoch == epoch_before + 1


def test_admin_lobby_end_marks_finished_and_publishes(
    sync_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group = Group(name="Friday Film Club")
    sync_session.add(group)
    sync_session.flush()
    lobby = Lobby(type="group", group_id=group.id, status="ready", pool=[], pool_index=0, finalists=[], version=0)
    sync_session.add(lobby)
    sync_session.commit()

    published: list[LobbyChanged] = []
    monkeypatch.setattr(admin, "_publish", lambda events: published.extend(events))

    admin.cmd_lobby(sync_session, SimpleNamespace(action="end", lobby_id=str(lobby.id)))

    sync_session.refresh(lobby)
    assert lobby.status == "finished"
    assert lobby.finished_at is not None
    assert lobby.version == 1
    assert [event.reason for event in published] == ["end"]
    assert published[0].version == 1


def test_admin_lobby_delete_removes_and_publishes(
    sync_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group = Group(name="Friday Film Club")
    sync_session.add(group)
    sync_session.flush()
    lobby = Lobby(type="group", group_id=group.id, status="ready", pool=[], pool_index=0, finalists=[], version=3)
    sync_session.add(lobby)
    sync_session.commit()
    lobby_id = lobby.id

    published: list[LobbyChanged] = []
    monkeypatch.setattr(admin, "_publish", lambda events: published.extend(events))

    admin.cmd_lobby(sync_session, SimpleNamespace(action="delete", lobby_id=str(lobby_id)))

    assert sync_session.get(Lobby, lobby_id) is None
    assert [event.reason for event in published] == ["lobby_deleted"]
    assert published[0].version == 4


def test_admin_group_delete_publishes_active_lobbies(
    sync_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group = Group(name="Friday Film Club")
    sync_session.add(group)
    sync_session.flush()
    lobby = Lobby(type="group", group_id=group.id, status="ready", pool=[], pool_index=0, finalists=[], version=0)
    sync_session.add(lobby)
    sync_session.commit()
    group_id = group.id
    lobby_id = lobby.id

    published: list[LobbyChanged] = []
    monkeypatch.setattr(admin, "_publish", lambda events: published.extend(events))

    admin.cmd_group(sync_session, SimpleNamespace(action="delete", group_id=str(group_id)))

    assert sync_session.get(Group, group_id) is None
    assert sync_session.get(Lobby, lobby_id) is None
    assert [event.reason for event in published] == ["lobby_deleted"]
    assert published[0].lobby_id == lobby_id
    assert published[0].version == 1


def test_admin_disable_locks_sorted_groups_before_lobbies(
    sync_session: Session,
    test_settings: Settings,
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
            id=UUID("00000000-0000-0000-0000-000000000022"),
            type="open",
            status="ready",
            pool=[],
            finalists=[],
            version=0,
        ),
        Lobby(
            id=UUID("00000000-0000-0000-0000-000000000021"),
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
    monkeypatch.setattr(admin, "_publish", lambda events: None)
    records = record_sync_locks(sync_session, monkeypatch)

    admin.cmd_user(sync_session, SimpleNamespace(action="disable", username="alice"), test_settings)

    assert labels(records) == ["user", "group", "lobby"]
    assert "order by groups.id" in records[1].statement
    assert "for update of groups" in records[1].statement
    assert "order by lobbies.id" in records[2].statement
    assert len(records[1].params) == 2
    assert list(records[1].params) == sorted(records[1].params)
