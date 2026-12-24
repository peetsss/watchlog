from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.lobby import Lobby, LobbyIdea, LobbyParticipant
from app.models.movie import Movie
from app.models.user import User
from app.realtime.events import LobbyChanged
from app.services import lobby_actions, lobby_intents, lobby_membership
from app.services.identity import Viewer
from app.services.lobby_lifecycle import create_lobby
from app.services.recommendations import PoolConfig


async def test_join_publishes_after_commit(db_session: AsyncSession, test_settings: Settings) -> None:
    host = User(username="host", email="host@example.com", password_hash="unused")
    newcomer = User(username="newcomer", email="newcomer@example.com", password_hash="unused")
    db_session.add_all([host, newcomer])
    await db_session.flush()
    lobby = await create_lobby(db_session, Viewer.for_user(host), pool_config=PoolConfig())
    published: list[LobbyChanged] = []

    async def publisher(event: LobbyChanged) -> None:
        published.append(event)

    await lobby_intents.join_lobby(
        db_session,
        publisher,
        lobby.id,
        Viewer.for_user(newcomer),
        test_settings,
    )

    assert [event.reason for event in published] == ["join"]
    assert published[0].lobby_id == lobby.id


async def test_leave_returns_a_left_outcome(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    host = User(username="host", email="host@example.com", password_hash="unused")
    other = User(username="other", email="other@example.com", password_hash="unused")
    db_session.add_all([host, other])
    await db_session.flush()
    lobby = await create_lobby(db_session, Viewer.for_user(host), pool_config=PoolConfig())
    await lobby_membership.join_lobby(db_session, lobby.id, Viewer.for_user(other), pool_config=PoolConfig())
    await db_session.commit()

    async def publisher(event: object) -> None:
        return None

    outcome = await lobby_intents.execute_action(
        db_session,
        publisher,
        lobby.id,
        Viewer.for_user(other),
        "leave",
        {},
        test_settings,
        prefetch=lambda _: None,
    )

    assert isinstance(outcome, lobby_intents.LeftOutcome)


async def test_commit_failure_rolls_back_and_discards_events(
    db_session: AsyncSession,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host = User(username="host", email="host@example.com", password_hash="unused")
    newcomer = User(username="newcomer", email="newcomer@example.com", password_hash="unused")
    db_session.add_all([host, newcomer])
    await db_session.flush()
    lobby = await create_lobby(db_session, Viewer.for_user(host), pool_config=PoolConfig())
    lobby_id = lobby.id
    await db_session.commit()

    async def fail() -> None:
        raise RuntimeError("commit failed")

    published: list[object] = []

    async def publisher(event: object) -> None:
        published.append(event)

    monkeypatch.setattr(db_session, "commit", fail)

    with pytest.raises(RuntimeError, match="commit failed"):
        await lobby_intents.join_lobby(
            db_session,
            publisher,
            lobby_id,
            Viewer.for_user(newcomer),
            test_settings,
        )

    assert published == []
    remaining = await db_session.scalar(
        select(func.count()).select_from(LobbyParticipant).where(LobbyParticipant.lobby_id == lobby_id)
    )
    assert remaining == 1


async def _publisher(event: object) -> None:
    return None


def _tier_movie(tmdb_id: int, *, tmdb_score: float, external_score: float | None) -> Movie:
    return Movie(
        tmdb_id=tmdb_id,
        title=f"Film {tmdb_id}",
        media_type="movie",
        status="Released",
        poster_path="/p.jpg",
        adult=False,
        vote_count=1000,
        tmdb_score=tmdb_score,
        popularity=10.0,
        genres="Drama",
        genres_arr=["Drama"],
        release_date=date(2000, 1, 1),
        release_year=2000,
        external_score=external_score,
    )


async def test_create_lobby_seam_passes_the_external_blend_weight(
    db_session: AsyncSession, test_settings: Settings
) -> None:
    host = User(username="host", email="host@example.com", password_hash="unused")
    evergreen_leader = _tier_movie(1101, tmdb_score=9.0, external_score=4.0)
    external_leader = _tier_movie(1102, tmdb_score=7.0, external_score=10.0)
    db_session.add_all([host, evergreen_leader, external_leader])
    await db_session.flush()
    evergreen_id = evergreen_leader.id
    external_id = external_leader.id
    unblended_settings = test_settings.model_copy(update={"deck_tier_enabled": True, "external_blend_weight": 0.0})
    weighted_settings = test_settings.model_copy(update={"deck_tier_enabled": True, "external_blend_weight": 1.0})

    unblended_state = await lobby_intents.create_lobby(
        db_session,
        Viewer.for_user(host),
        unblended_settings,
        publisher=_publisher,
    )
    weighted_state = await lobby_intents.create_lobby(
        db_session,
        Viewer.for_user(host),
        weighted_settings,
        publisher=_publisher,
    )

    unblended = await db_session.get(Lobby, unblended_state.uuid)
    weighted = await db_session.get(Lobby, weighted_state.uuid)
    assert unblended is not None
    assert weighted is not None
    assert unblended.pool == [evergreen_id, external_id]
    assert weighted.pool == [external_id, evergreen_id]


async def test_restart_seam_passes_the_external_blend_weight(db_session: AsyncSession, test_settings: Settings) -> None:
    host = User(username="host", email="host@example.com", password_hash="unused")
    evergreen_leader = _tier_movie(1201, tmdb_score=9.0, external_score=4.0)
    external_leader = _tier_movie(1202, tmdb_score=7.0, external_score=10.0)
    db_session.add_all([host, evergreen_leader, external_leader])
    await db_session.flush()
    evergreen_id = evergreen_leader.id
    external_id = external_leader.id
    old = Lobby(
        type="open",
        status="finished",
        pool_strategy="popular",
        pool=[evergreen_id],
        finalists=[],
        version=0,
    )
    db_session.add(old)
    await db_session.flush()
    seat = LobbyParticipant(lobby_id=old.id, user_id=host.id, display_name=host.username)
    db_session.add(seat)
    await db_session.flush()
    old.host_participant_id = seat.id
    await db_session.commit()
    settings = test_settings.model_copy(update={"deck_tier_enabled": True, "external_blend_weight": 1.0})

    outcome = await lobby_intents.execute_action(
        db_session,
        _publisher,
        old.id,
        Viewer.for_user(host),
        "restart",
        {},
        settings,
        prefetch=lambda _: None,
    )

    assert isinstance(outcome, lobby_intents.RestartedOutcome)
    new_lobby = await db_session.get(Lobby, outcome.new_lobby_id)
    assert new_lobby is not None
    assert new_lobby.pool == [external_id, evergreen_id]


async def test_start_seam_orders_idea_matches_by_external_blend_weight(
    db_session: AsyncSession, test_settings: Settings
) -> None:
    host = User(username="host", email="host@example.com", password_hash="unused")
    evergreen_leader = _tier_movie(1301, tmdb_score=9.0, external_score=4.0)
    external_leader = _tier_movie(1302, tmdb_score=7.0, external_score=10.0)
    db_session.add_all([host, evergreen_leader, external_leader])
    await db_session.flush()
    evergreen_id = evergreen_leader.id
    external_id = external_leader.id
    lobby = await create_lobby(db_session, Viewer.for_user(host), pool_config=PoolConfig())
    lobby_id = lobby.id
    host_seat = await db_session.scalar(
        select(LobbyParticipant).where(LobbyParticipant.lobby_id == lobby_id, LobbyParticipant.user_id == host.id)
    )
    assert host_seat is not None
    db_session.add(
        LobbyIdea(
            lobby_id=lobby_id,
            participant_id=host_seat.id,
            kind="genre",
            value="Drama",
            normalized_value="genre:drama",
            position=0,
        )
    )
    await db_session.commit()
    settings = test_settings.model_copy(update={"deck_tier_enabled": True, "external_blend_weight": 1.0})

    await lobby_actions.start_lobby(
        db_session,
        lobby_id,
        Viewer.for_user(host),
        {},
        settings=settings,
    )
    await db_session.commit()
    db_session.expire_all()

    started = await db_session.get(Lobby, lobby_id)
    assert started is not None
    assert started.pool == [external_id, evergreen_id]
