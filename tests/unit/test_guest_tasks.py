from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.domain.lobby import rules
from app.models.embedding import MovieEmbedding
from app.models.group import Group
from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.personal import GuestSeenEntry, PersonalEntry
from app.models.user import User
from app.services.embeddings import EMBED_DIMENSIONS
from app.tasks.guests import cleanup_abandoned_lobbies, cleanup_expired_guests
from app.workers.runtime import dispose_worker_runtime, init_worker_runtime


def _vector(*values: float) -> list[float]:
    vector = [0.0] * EMBED_DIMENSIONS
    for index, value in enumerate(values):
        vector[index] = value
    return vector


@pytest.fixture(autouse=True)
def stub_publish(monkeypatch: pytest.MonkeyPatch) -> list:
    published: list = []
    monkeypatch.setattr("app.tasks.guests._publish", lambda events: published.extend(events))
    return published


def _guest(session: Session) -> Guest:
    guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) - timedelta(minutes=1))
    session.add(guest)
    session.flush()
    return guest


def _member(session: Session, username: str) -> User:
    user = User(username=username, password_hash="unused")
    session.add(user)
    session.flush()
    return user


def _lobby_with_participants(
    session: Session,
    guest: Guest,
    replacement: User | None = None,
) -> tuple[Lobby, LobbyParticipant]:
    lobby = Lobby(type="open", status="ready", pool=[], finalists=[], version=0)
    session.add(lobby)
    session.flush()
    guest_participant = LobbyParticipant(
        lobby_id=lobby.id,
        guest_id=guest.id,
        display_name=guest.display_name,
    )
    session.add(guest_participant)
    session.flush()
    lobby.host_participant_id = guest_participant.id
    if replacement is not None:
        session.add(
            LobbyParticipant(
                lobby_id=lobby.id,
                user_id=replacement.id,
                display_name=replacement.username,
            )
        )
    session.commit()
    return lobby, guest_participant


def test_expired_guest_host_transfers_the_room(
    sync_session: Session,
    test_settings: Settings,
    stub_publish: list,
) -> None:
    guest = _guest(sync_session)
    member = _member(sync_session, "alice")
    lobby, _ = _lobby_with_participants(sync_session, guest, member)
    lobby_id = lobby.id
    guest_id = guest.id
    init_worker_runtime(test_settings)

    try:
        deleted = cleanup_expired_guests.apply().get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    assert deleted == 1
    assert sync_session.get(Guest, guest_id) is None
    stored = sync_session.get(Lobby, lobby_id)
    assert stored is not None
    host = sync_session.get(LobbyParticipant, stored.host_participant_id)
    assert host is not None
    assert host.user_id == member.id
    assert len(stub_publish) == 1
    assert stub_publish[0].lobby_id == lobby_id
    assert stub_publish[0].reason == "guest_cleanup"
    assert stub_publish[0].version == stored.version


def test_expired_guest_host_with_no_replacement_deletes_the_room(
    sync_session: Session,
    test_settings: Settings,
    stub_publish: list,
) -> None:
    guest = _guest(sync_session)
    lobby, _ = _lobby_with_participants(sync_session, guest)
    lobby_id = lobby.id
    guest_id = guest.id
    init_worker_runtime(test_settings)

    try:
        cleanup_expired_guests.apply().get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    assert sync_session.get(Guest, guest_id) is None
    assert sync_session.get(Lobby, lobby_id) is None
    assert len(stub_publish) == 1
    assert stub_publish[0].lobby_id == lobby_id
    assert stub_publish[0].reason == "lobby_deleted"
    assert stub_publish[0].version == 1


def test_expired_guest_host_does_not_transfer_to_another_expired_guest(
    sync_session: Session,
    test_settings: Settings,
) -> None:
    host = _guest(sync_session)
    other = _guest(sync_session)
    lobby, _ = _lobby_with_participants(sync_session, host)
    lobby_id = lobby.id
    sync_session.add(
        LobbyParticipant(
            lobby_id=lobby.id,
            guest_id=other.id,
            display_name=other.display_name,
        )
    )
    sync_session.commit()
    init_worker_runtime(test_settings)

    try:
        deleted = cleanup_expired_guests.apply().get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    assert deleted == 2
    assert sync_session.get(Lobby, lobby_id) is None


def test_expired_guest_host_skips_an_inactive_replacement(
    sync_session: Session,
    test_settings: Settings,
) -> None:
    guest = _guest(sync_session)
    inactive = _member(sync_session, "inactive")
    inactive.is_active = False
    active = _member(sync_session, "active")
    lobby, _ = _lobby_with_participants(sync_session, guest)
    sync_session.add_all(
        [
            LobbyParticipant(lobby_id=lobby.id, user_id=inactive.id, display_name=inactive.username),
            LobbyParticipant(lobby_id=lobby.id, user_id=active.id, display_name=active.username),
        ]
    )
    sync_session.commit()
    lobby_id = lobby.id
    init_worker_runtime(test_settings)

    try:
        cleanup_expired_guests.apply().get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(Lobby, lobby_id)
    assert stored is not None
    host = sync_session.get(LobbyParticipant, stored.host_participant_id)
    assert host is not None
    assert host.user_id == active.id


def test_cleanup_removes_a_non_host_guest_and_bumps_the_version(
    sync_session: Session,
    test_settings: Settings,
    stub_publish: list,
) -> None:
    host = _member(sync_session, "alice")
    guest = _guest(sync_session)
    lobby = Lobby(type="open", status="ready", pool=[], finalists=[], version=0)
    sync_session.add(lobby)
    sync_session.flush()
    host_participant = LobbyParticipant(
        lobby_id=lobby.id,
        user_id=host.id,
        display_name=host.username,
    )
    guest_participant = LobbyParticipant(
        lobby_id=lobby.id,
        guest_id=guest.id,
        display_name=guest.display_name,
    )
    sync_session.add_all([host_participant, guest_participant])
    sync_session.flush()
    lobby.host_participant_id = host_participant.id
    sync_session.commit()
    lobby_id = lobby.id
    guest_id = guest.id
    guest_participant_id = guest_participant.id
    init_worker_runtime(test_settings)

    try:
        deleted = cleanup_expired_guests.apply().get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(Lobby, lobby_id)
    assert deleted == 1
    assert sync_session.get(Guest, guest_id) is None
    assert stored is not None
    assert stored.version == 1
    assert stored.host_participant_id == host_participant.id
    assert sync_session.get(LobbyParticipant, guest_participant_id) is None
    assert len(stub_publish) == 1
    assert stub_publish[0].reason == "guest_cleanup"
    assert stub_publish[0].version == 1


def test_cleanup_deletes_expired_guest_seen_entries_with_the_guest(
    sync_session: Session,
    test_settings: Settings,
) -> None:
    expired = _guest(sync_session)
    active = Guest(display_name="Active", expires_at=datetime.now(UTC) + timedelta(hours=1))
    movie = Movie(tmdb_id=99001, title="Seen Film")
    sync_session.add_all([active, movie])
    sync_session.flush()
    sync_session.add_all(
        [
            GuestSeenEntry(guest_id=expired.id, movie_id=movie.id),
            GuestSeenEntry(guest_id=active.id, movie_id=movie.id),
        ]
    )
    sync_session.commit()
    expired_id = expired.id
    active_id = active.id
    movie_id = movie.id
    init_worker_runtime(test_settings)

    try:
        deleted = cleanup_expired_guests.apply().get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    assert deleted == 1
    assert sync_session.get(Guest, expired_id) is None
    remaining = list(sync_session.scalars(select(GuestSeenEntry)))
    assert [(row.guest_id, row.movie_id) for row in remaining] == [(active_id, movie_id)]


def test_cleanup_skips_a_claimed_guest(
    sync_session: Session,
    test_settings: Settings,
) -> None:
    user = _member(sync_session, "alice")
    guest = _guest(sync_session)
    guest.claimed_by_user_id = user.id
    sync_session.commit()
    guest_id = guest.id
    init_worker_runtime(test_settings)

    try:
        deleted = cleanup_expired_guests.apply().get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    assert deleted == 0
    assert sync_session.get(Guest, guest_id) is not None


def test_cleanup_keeps_unexpired_and_no_expiry_guests(
    sync_session: Session,
    test_settings: Settings,
    stub_publish: list,
) -> None:
    future = Guest(display_name="Future", expires_at=datetime.now(UTC) + timedelta(hours=1))
    forever = Guest(display_name="Forever", expires_at=None)
    sync_session.add_all([future, forever])
    sync_session.commit()
    future_id = future.id
    forever_id = forever.id
    init_worker_runtime(test_settings)

    try:
        deleted = cleanup_expired_guests.apply().get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    assert deleted == 0
    assert sync_session.get(Guest, future_id) is not None
    assert sync_session.get(Guest, forever_id) is not None
    assert stub_publish == []


def test_cleanup_removes_a_guest_from_every_lobby(
    sync_session: Session,
    test_settings: Settings,
    stub_publish: list,
) -> None:
    guest = _guest(sync_session)
    hosts = [_member(sync_session, f"host{index}") for index in range(2)]
    lobbies = []
    for host in hosts:
        lobby = Lobby(type="open", status="ready", pool=[], finalists=[], version=0)
        sync_session.add(lobby)
        sync_session.flush()
        host_seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
        guest_seat = LobbyParticipant(
            lobby_id=lobby.id,
            guest_id=guest.id,
            display_name=guest.display_name,
        )
        sync_session.add_all([host_seat, guest_seat])
        sync_session.flush()
        lobby.host_participant_id = host_seat.id
        lobbies.append(lobby)
    sync_session.commit()
    guest_id = guest.id
    lobby_ids = {lobby.id for lobby in lobbies}
    init_worker_runtime(test_settings)

    try:
        deleted = cleanup_expired_guests.apply().get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    assert deleted == 1
    assert sync_session.get(Guest, guest_id) is None
    assert {event.lobby_id for event in stub_publish} == lobby_ids
    assert all(event.reason == "guest_cleanup" for event in stub_publish)


def test_cleanup_rebuilds_ready_open_room_pool(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host = _member(sync_session, "alice")
    guest = _guest(sync_session)
    seen = Movie(tmdb_id=971001, title="Seen", media_type="movie", popularity=100.0)
    liked = Movie(tmdb_id=971002, title="Liked", media_type="movie", popularity=70.0)
    candidate = Movie(tmdb_id=971003, title="Candidate", media_type="movie", popularity=1.0)
    sync_session.add_all([seen, liked, candidate])
    sync_session.flush()
    sync_session.add_all(
        [
            PersonalEntry(user_id=host.id, movie_id=seen.id, status="seen"),
            PersonalEntry(user_id=host.id, movie_id=liked.id, status="watched", score=8),
            MovieEmbedding(
                movie_id=liked.id,
                model=test_settings.embedding_model,
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(0.0, 1.0),
            ),
            MovieEmbedding(
                movie_id=candidate.id,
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
        pool=[seen.id],
        pool_strategy=rules.POOL_POPULAR,
        finalists=[],
        version=0,
        use_group_taste=False,
        use_member_taste=True,
    )
    sync_session.add(lobby)
    sync_session.flush()
    host_seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    guest_seat = LobbyParticipant(lobby_id=lobby.id, guest_id=guest.id, display_name=guest.display_name)
    sync_session.add_all([host_seat, guest_seat])
    sync_session.flush()
    lobby.host_participant_id = host_seat.id
    sync_session.commit()
    lobby_id = lobby.id
    monkeypatch.setattr("app.tasks.guests.get_settings", lambda: test_settings)
    init_worker_runtime(test_settings)

    try:
        deleted = cleanup_expired_guests.apply().get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    stored = sync_session.get(Lobby, lobby_id)
    assert deleted == 1
    assert stored is not None
    assert stored.pool_strategy == rules.POOL_TASTE
    assert stored.pool == [candidate.id]
    assert stored.version == 1


def test_cleanup_abandoned_lobbies_only_deletes_stale_active_open_rooms(
    sync_session: Session,
    test_settings: Settings,
    stub_publish: list,
) -> None:
    stale = Lobby(
        type="open",
        status="ready",
        pool=[],
        finalists=[],
        version=0,
        updated_at=datetime.now(UTC) - timedelta(hours=25),
    )
    stale_playing = Lobby(
        type="open",
        status="playing",
        pool=[],
        finalists=[],
        version=3,
        updated_at=datetime.now(UTC) - timedelta(hours=25),
    )
    finished = Lobby(
        type="open",
        status="finished",
        pool=[],
        finalists=[],
        version=0,
        updated_at=datetime.now(UTC) - timedelta(hours=25),
    )
    fresh = Lobby(type="open", status="ready", pool=[], finalists=[], version=0)
    group = Group(name="Friday Film Club")
    sync_session.add_all([stale, stale_playing, finished, fresh, group])
    sync_session.flush()
    stale_group = Lobby(
        type="group",
        group_id=group.id,
        status="ready",
        pool=[],
        finalists=[],
        version=0,
        updated_at=datetime.now(UTC) - timedelta(hours=25),
    )
    sync_session.add(stale_group)
    sync_session.commit()
    stale_id = stale.id
    stale_playing_id = stale_playing.id
    finished_id = finished.id
    fresh_id = fresh.id
    stale_group_id = stale_group.id
    init_worker_runtime(test_settings)

    try:
        deleted = cleanup_abandoned_lobbies.apply().get()
    finally:
        dispose_worker_runtime()

    sync_session.expire_all()
    assert deleted == 2
    assert sync_session.get(Lobby, stale_id) is None
    assert sync_session.get(Lobby, stale_playing_id) is None
    assert sync_session.get(Lobby, finished_id) is not None
    assert sync_session.get(Lobby, fresh_id) is not None
    assert sync_session.get(Lobby, stale_group_id) is not None
    assert {event.lobby_id for event in stub_publish} == {stale_id, stale_playing_id}
    assert {event.lobby_id: event.version for event in stub_publish} == {
        stale_id: 1,
        stale_playing_id: 4,
    }
    assert all(event.reason == "lobby_deleted" for event in stub_publish)
