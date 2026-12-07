from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.domain.lobby import engine, rules
from app.models.group import GroupMovie
from app.models.lobby import Lobby, LobbyParticipant


@dataclass(frozen=True)
class LobbyFinished:
    lobby_id: UUID
    group_id: UUID
    winner_movie_id: int


def finished_event(lobby: Lobby, game: engine.Game) -> LobbyFinished | None:
    if lobby.type != rules.GROUP_LOBBY or lobby.group_id is None:
        return None
    if game.status != rules.FINISHED or game.winner is None:
        return None
    return LobbyFinished(lobby_id=lobby.id, group_id=lobby.group_id, winner_movie_id=game.winner)


async def record_group_winner(db: AsyncSession, event: LobbyFinished) -> None:
    existing = await db.scalar(
        select(GroupMovie).where(
            GroupMovie.group_id == event.group_id,
            GroupMovie.movie_id == event.winner_movie_id,
        )
    )
    if existing is not None:
        return
    lobby = await db.get(Lobby, event.lobby_id)
    host = (
        await db.get(LobbyParticipant, lobby.host_participant_id)
        if lobby is not None and lobby.host_participant_id is not None
        else None
    )
    try:
        async with db.begin_nested():
            db.add(
                GroupMovie(
                    group_id=event.group_id,
                    movie_id=event.winner_movie_id,
                    suggested_by_id=host.user_id if host is not None else None,
                )
            )
            await db.flush()
    except IntegrityError:
        raced = await db.scalar(
            select(GroupMovie).where(
                GroupMovie.group_id == event.group_id,
                GroupMovie.movie_id == event.winner_movie_id,
            )
        )
        if raced is None:
            raise


def record_group_winner_sync(session: Session, event: LobbyFinished) -> None:
    existing = session.scalar(
        select(GroupMovie).where(
            GroupMovie.group_id == event.group_id,
            GroupMovie.movie_id == event.winner_movie_id,
        )
    )
    if existing is not None:
        return
    lobby = session.get(Lobby, event.lobby_id)
    host = (
        session.get(LobbyParticipant, lobby.host_participant_id)
        if lobby is not None and lobby.host_participant_id is not None
        else None
    )
    try:
        with session.begin_nested():
            session.add(
                GroupMovie(
                    group_id=event.group_id,
                    movie_id=event.winner_movie_id,
                    suggested_by_id=host.user_id if host is not None else None,
                )
            )
            session.flush()
    except IntegrityError:
        raced = session.scalar(
            select(GroupMovie).where(
                GroupMovie.group_id == event.group_id,
                GroupMovie.movie_id == event.winner_movie_id,
            )
        )
        if raced is None:
            raise
