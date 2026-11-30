from types import SimpleNamespace

import pytest
from sqlalchemy.orm import Session

from app.models.group import Group, GroupMembership, GroupMovie, Review
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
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
            GroupMembership(group_id=group.id, user_id=host.id, role="admin"),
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

    admin.cmd_user(sync_session, SimpleNamespace(action="disable", username="host"))

    assert host.is_active is False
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
            Review(group_movie_id=group_movie.id, user_id=reviewer.id, score=8),
            Review(group_movie_id=group_movie.id, user_id=other_reviewer.id, score=9),
        ]
    )
    sync_session.commit()

    monkeypatch.setattr(admin, "_publish", lambda events: None)

    admin.cmd_user(sync_session, SimpleNamespace(action="disable", username="reviewer"))
    sync_session.refresh(group_movie)
    assert group_movie.status == "up_next"

    admin.cmd_user(sync_session, SimpleNamespace(action="enable", username="reviewer"))
    sync_session.refresh(group_movie)
    assert group_movie.status == "watched"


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
