from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select, text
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


def winner_row(event: LobbyFinished, host_user_id: int | None) -> GroupMovie:
    return GroupMovie(
        group_id=event.group_id,
        movie_id=event.winner_movie_id,
        suggested_by_id=host_user_id,
        source="movie_night",
    )


# Rows inserted by the winner recorder are created at the lobby's finished_at
# and credited to the host. A matching manual row by another member, or one
# created long before the finish, stays a member entry rather than guessing.
BACKFILL_MOVIE_NIGHT_SOURCES_SQL = """
UPDATE group_movies AS gm
SET source = 'movie_night'
WHERE gm.source = 'member'
  AND EXISTS (
    SELECT 1
    FROM lobbies AS l
    LEFT JOIN lobby_participants AS host ON host.id = l.host_participant_id
    WHERE l.group_id = gm.group_id
      AND l.winner_movie_id = gm.movie_id
      AND l.type = 'group'
      AND l.status = 'finished'
      AND l.finished_at IS NOT NULL
      AND gm.added_at >= l.finished_at - interval '10 seconds'
      AND gm.added_at <= l.finished_at + interval '1 minute'
      AND host.user_id IS NOT DISTINCT FROM gm.suggested_by_id
  )
"""


def backfill_movie_night_sources(session: Session) -> int:
    result = session.execute(text(BACKFILL_MOVIE_NIGHT_SOURCES_SQL))
    return int(result.rowcount or 0)


async def record_group_winner(db: AsyncSession, event: LobbyFinished) -> None:
    await db.run_sync(lambda session: record_group_winner_sync(session, event))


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
            session.add(winner_row(event, host.user_id if host is not None else None))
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
