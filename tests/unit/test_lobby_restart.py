import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.domain.lobby import rules
from app.domain.lobby.exceptions import InvalidStateError, NotHostError
from app.models.embedding import MovieEmbedding
from app.models.group import Group, GroupMembership, GroupMovie
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.user import User
from app.services import lobby_lifecycle
from app.services.embeddings import EMBED_DIMENSIONS
from app.services.identity import Viewer
from app.services.lobby_lifecycle import restart_lobby


def _vector(*values: float) -> list[float]:
    vector = [0.0] * EMBED_DIMENSIONS
    for index, value in enumerate(values):
        vector[index] = value
    return vector


async def _lobby_with_two_users(
    db: AsyncSession,
    *,
    status: str = "finished",
    group: Group | None = None,
    pool_strategy: str = "random",
) -> tuple[Lobby, User, User]:
    host = User(username="host", password_hash="unused")
    other = User(username="other", password_hash="unused")
    db.add_all([host, other])
    await db.flush()
    lobby = Lobby(
        type="group" if group is not None else "open",
        group_id=group.id if group is not None else None,
        status=status,
        pool_strategy=pool_strategy,
        pool=[],
        finalists=[],
        version=0,
    )
    db.add(lobby)
    await db.flush()
    host_seat = LobbyParticipant(lobby_id=lobby.id, user_id=host.id, display_name=host.username)
    other_seat = LobbyParticipant(lobby_id=lobby.id, user_id=other.id, display_name=other.username)
    db.add_all([host_seat, other_seat])
    await db.flush()
    lobby.host_participant_id = host_seat.id
    await db.commit()
    return lobby, host, other


async def _lobby_count(db: AsyncSession) -> int:
    return await db.scalar(select(func.count()).select_from(Lobby)) or 0


async def test_restart_keeps_popular_when_taste_has_no_signals(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    db_session.add(group)
    await db_session.flush()
    lobby, host, _ = await _lobby_with_two_users(db_session, group=group, pool_strategy=rules.POOL_POPULAR)
    db_session.add(GroupMembership(group_id=group.id, user_id=host.id))
    await db_session.commit()

    outcome = await restart_lobby(
        db_session,
        lobby.id,
        Viewer.for_user(host),
        embedding_model=test_settings.embedding_model,
        embedding_model_digest=test_settings.embedding_model_digest,
    )

    assert outcome.lobby.pool_strategy == rules.POOL_POPULAR


async def test_restart_reevaluates_popular_with_taste_signals(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    db_session.add(group)
    await db_session.flush()
    lobby, host, _ = await _lobby_with_two_users(db_session, group=group, pool_strategy=rules.POOL_POPULAR)
    db_session.add(GroupMembership(group_id=group.id, user_id=host.id))
    liked = Movie(tmdb_id=720, title="Liked", media_type="movie")
    candidate = Movie(tmdb_id=721, title="Candidate", media_type="movie")
    db_session.add_all([liked, candidate])
    await db_session.flush()
    group_movie = GroupMovie(group_id=group.id, movie_id=liked.id, status="watched")
    db_session.add(group_movie)
    await db_session.flush()
    db_session.add(PersonalEntry(user_id=host.id, movie_id=liked.id, status="watched", score=9))
    db_session.add_all(
        [
            MovieEmbedding(
                movie_id=liked.id,
                model=test_settings.embedding_model,
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(1.0, 0.0),
            ),
            MovieEmbedding(
                movie_id=candidate.id,
                model=test_settings.embedding_model,
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(0.9, 0.1),
            ),
        ]
    )
    await db_session.commit()

    outcome = await restart_lobby(
        db_session,
        lobby.id,
        Viewer.for_user(host),
        embedding_model=test_settings.embedding_model,
        embedding_model_digest=test_settings.embedding_model_digest,
    )

    assert outcome.lobby.pool_strategy == rules.POOL_TASTE
    assert candidate.id in outcome.lobby.pool


async def test_restart_uses_the_normal_group_pool(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    db_session.add(group)
    await db_session.flush()
    lobby, host, _ = await _lobby_with_two_users(db_session, group=group)
    db_session.add(GroupMembership(group_id=group.id, user_id=host.id))
    await db_session.commit()

    outcome = await restart_lobby(
        db_session,
        lobby.id,
        Viewer.for_user(host),
        embedding_model=test_settings.embedding_model,
        embedding_model_digest=test_settings.embedding_model_digest,
    )

    assert outcome.lobby.pool_strategy == rules.POOL_POPULAR


async def test_restart_rejects_a_non_host(db_session: AsyncSession) -> None:
    lobby, _, other = await _lobby_with_two_users(db_session)
    lobbies_before = await _lobby_count(db_session)

    with pytest.raises(NotHostError):
        await restart_lobby(db_session, lobby.id, Viewer.for_user(other))

    assert await _lobby_count(db_session) == lobbies_before


async def test_restart_rejects_a_lobby_that_is_not_finished(db_session: AsyncSession) -> None:
    lobby, host, _ = await _lobby_with_two_users(db_session, status="playing")
    lobbies_before = await _lobby_count(db_session)

    with pytest.raises(InvalidStateError):
        await restart_lobby(db_session, lobby.id, Viewer.for_user(host))

    assert await _lobby_count(db_session) == lobbies_before


async def test_restart_revalidates_after_taking_the_locks(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lobby, host, _ = await _lobby_with_two_users(db_session)
    lobbies_before = await _lobby_count(db_session)
    calls: list[str] = []
    original = lobby_lifecycle._require_restartable

    def spy(current_lobby: Lobby, participants: list[LobbyParticipant], viewer: Viewer) -> None:
        calls.append("checked")
        if len(calls) == 2:
            raise InvalidStateError("changed under the lock")
        original(current_lobby, participants, viewer)

    monkeypatch.setattr(lobby_lifecycle, "_require_restartable", spy)

    with pytest.raises(InvalidStateError, match="under the lock"):
        await restart_lobby(db_session, lobby.id, Viewer.for_user(host))

    assert calls == ["checked", "checked"]
    assert await _lobby_count(db_session) == lobbies_before


async def test_restart_rejects_before_taking_group_locks(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group = Group(name="Friday Film Club")
    db_session.add(group)
    await db_session.flush()
    lobby, _, other = await _lobby_with_two_users(db_session, group=group)
    db_session.add(GroupMembership(group_id=group.id, user_id=other.id))
    await db_session.commit()

    async def fail_lock(db: AsyncSession, group_id: object) -> None:
        raise AssertionError("group lock must not be taken before the pre-check")

    monkeypatch.setattr("app.services.lobby_lifecycle.group_access.lock", fail_lock)

    with pytest.raises(NotHostError):
        await restart_lobby(db_session, lobby.id, Viewer.for_user(other))
