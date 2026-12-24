from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.domain.lobby import engine, rules
from app.models.group import GroupMovie
from app.models.lobby import Lobby, LobbyParticipant
from app.services.group_status import recompute_locked_groups_sync
from app.services.locks import lock_groups_sync, lock_movies_sync, lock_user_sync


@dataclass(frozen=True)
class LobbyFinished:
    lobby_id: UUID
    group_id: UUID
    winner_movie_ids: tuple[int, ...]


def finished_event(lobby: Lobby, game: engine.Game) -> LobbyFinished | None:
    if lobby.type != rules.GROUP_LOBBY or lobby.group_id is None:
        return None
    if game.status != rules.FINISHED or not game.winners:
        return None
    return LobbyFinished(lobby_id=lobby.id, group_id=lobby.group_id, winner_movie_ids=tuple(game.winners))


def winner_row(movie_id: int, group_id: UUID, host_user_id: int | None) -> GroupMovie:
    return GroupMovie(
        group_id=group_id,
        movie_id=movie_id,
        suggested_by_id=host_user_id,
        source="movie_night",
    )


async def record_group_winner(db: AsyncSession, event: LobbyFinished) -> None:
    await db.run_sync(lambda session: record_group_winner_sync(session, event))


def record_group_winner_sync(session: Session, event: LobbyFinished) -> None:
    if not event.winner_movie_ids:
        return
    lobby = session.get(Lobby, event.lobby_id)
    host = (
        session.get(LobbyParticipant, lobby.host_participant_id)
        if lobby is not None and lobby.host_participant_id is not None
        else None
    )
    host_user_id = host.user_id if host is not None else None
    if host_user_id is not None:
        lock_user_sync(session, host_user_id)
    lock_movies_sync(session, event.winner_movie_ids)
    lock_groups_sync(session, [event.group_id])
    inserted = False
    for movie_id in event.winner_movie_ids:
        existing = session.scalar(
            select(GroupMovie.id).where(
                GroupMovie.group_id == event.group_id,
                GroupMovie.movie_id == movie_id,
            )
        )
        if existing is not None:
            continue
        try:
            with session.begin_nested():
                session.add(winner_row(movie_id, event.group_id, host_user_id))
                session.flush()
        except IntegrityError:
            raced = session.scalar(
                select(GroupMovie.id).where(
                    GroupMovie.group_id == event.group_id,
                    GroupMovie.movie_id == movie_id,
                )
            )
            if raced is None:
                raise
            continue
        inserted = True
    if inserted:
        recompute_locked_groups_sync(session, [event.group_id])
        session.flush()
