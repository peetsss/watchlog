from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import rules
from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyParticipant, LobbyVote
from app.models.movie import Movie
from app.models.personal import GuestSeenEntry, PersonalEntry
from app.models.user import User
from app.realtime.events import LobbyEvent
from app.services.identity import Viewer
from app.services.lobby_actions import perform_action
from app.services.lobby_unit import LobbyUnit


async def _noop_publish(_: LobbyEvent) -> None:
    return None


async def _open_playing_lobby(db_session: AsyncSession, *, guest: bool) -> tuple[UUID, int, User | Guest]:
    movie = Movie(tmdb_id=991001, title="Current", media_type="movie")
    if guest:
        actor: User | Guest = Guest(display_name="Riley", expires_at=datetime.now(UTC) + timedelta(hours=1))
        db_session.add_all([movie, actor])
        await db_session.flush()
        lobby = Lobby(type="open", status="playing", pool=[movie.id], pool_index=0, finalists=[], version=0)
        db_session.add(lobby)
        await db_session.flush()
        seat = LobbyParticipant(lobby_id=lobby.id, guest_id=actor.id, display_name=actor.display_name)
    else:
        actor = User(username="host", password_hash="unused")
        db_session.add_all([actor, movie])
        await db_session.flush()
        lobby = Lobby(type="open", status="playing", pool=[movie.id], pool_index=0, finalists=[], version=0)
        db_session.add(lobby)
        await db_session.flush()
        seat = LobbyParticipant(lobby_id=lobby.id, user_id=actor.id, display_name=actor.username)
    db_session.add(seat)
    await db_session.flush()
    lobby.host_participant_id = seat.id
    await db_session.commit()
    return lobby.id, movie.id, actor


async def test_member_seen_vote_rolls_back_when_seen_entry_fails(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lobby_id, movie_id, actor = await _open_playing_lobby(db_session, guest=False)
    assert isinstance(actor, User)

    async def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("seen entry failed")

    monkeypatch.setattr("app.services.personal_list.ensure_seen_entry_locked", fail)
    unit = LobbyUnit(db_session, _noop_publish)
    with pytest.raises(RuntimeError, match="seen entry failed"):
        async with unit.transaction():
            await perform_action(
                db_session,
                lobby_id,
                Viewer.for_user(actor),
                "vote",
                {"movie_id": movie_id, "choice": rules.WATCHED},
            )

    stored_lobby = await db_session.scalar(
        select(Lobby).where(Lobby.id == lobby_id).execution_options(populate_existing=True)
    )
    assert stored_lobby is not None
    assert stored_lobby.version == 0
    assert await db_session.scalar(select(func.count()).select_from(LobbyVote)) == 0
    assert await db_session.scalar(select(func.count()).select_from(PersonalEntry)) == 0


async def test_guest_seen_vote_rolls_back_when_seen_log_fails(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lobby_id, movie_id, actor = await _open_playing_lobby(db_session, guest=True)
    assert isinstance(actor, Guest)

    async def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("seen log failed")

    monkeypatch.setattr("app.services.personal_list.record_guest_seen_entry_locked", fail)
    unit = LobbyUnit(db_session, _noop_publish)
    with pytest.raises(RuntimeError, match="seen log failed"):
        async with unit.transaction():
            await perform_action(
                db_session,
                lobby_id,
                Viewer.for_guest(actor),
                "vote",
                {"movie_id": movie_id, "choice": rules.WATCHED},
            )

    stored_lobby = await db_session.scalar(
        select(Lobby).where(Lobby.id == lobby_id).execution_options(populate_existing=True)
    )
    assert stored_lobby is not None
    assert stored_lobby.version == 0
    assert await db_session.scalar(select(func.count()).select_from(LobbyVote)) == 0
    assert await db_session.scalar(select(func.count()).select_from(GuestSeenEntry)) == 0
