from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

from app.models.group import Group, GroupMembership, GroupMovie
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.user import User
from app.realtime.events import LobbyChanged
from scripts import admin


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
