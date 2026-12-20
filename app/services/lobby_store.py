from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domain.lobby import engine, rules
from app.domain.lobby import ideas as idea_rules
from app.domain.lobby.exceptions import LobbyNotFoundError, NotAMemberError
from app.models.lobby import Lobby, LobbyIdea, LobbyParticipant, LobbyPick, LobbyVote
from app.models.user import User
from app.realtime.events import LobbyChanged, LobbyEvent
from app.services import lobby_pool
from app.services.identity import Viewer
from app.services.lobby_finished import LobbyFinished, finished_event, record_group_winner_sync
from app.services.lobby_state import prepare_update
from app.services.recommendations import PoolConfig, PoolOptions, coerce_pool_config, sync_pool_config


def now() -> datetime:
    return datetime.now(UTC)


async def get_lobby(db: AsyncSession, lobby_id: UUID, *, lock: bool = False) -> Lobby:
    statement = select(Lobby).where(Lobby.id == lobby_id)
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    lobby = await db.scalar(statement)
    if lobby is None:
        raise LobbyNotFoundError("This room is no longer available.")
    return lobby


async def participants(db: AsyncSession, lobby_id: UUID) -> list[LobbyParticipant]:
    return list(
        await db.scalars(
            select(LobbyParticipant)
            .where(LobbyParticipant.lobby_id == lobby_id)
            .order_by(LobbyParticipant.joined_at, LobbyParticipant.id)
        )
    )


def participants_sync(session: Session, lobby_id: UUID) -> list[LobbyParticipant]:
    return list(
        session.scalars(
            select(LobbyParticipant)
            .where(LobbyParticipant.lobby_id == lobby_id)
            .order_by(LobbyParticipant.joined_at, LobbyParticipant.id)
        )
    )


def find_participant(participants: list[LobbyParticipant], viewer: Viewer) -> LobbyParticipant | None:
    for participant in participants:
        if viewer.user_id is not None and participant.user_id == viewer.user_id:
            return participant
        if viewer.guest_id is not None and participant.guest_id == viewer.guest_id:
            return participant
    return None


def participant_for_viewer(participants: list[LobbyParticipant], viewer: Viewer) -> LobbyParticipant:
    participant = find_participant(participants, viewer)
    if participant is None:
        raise NotAMemberError("You are not a participant in this room.")
    return participant


def host_participant(participants: list[LobbyParticipant], lobby: Lobby) -> LobbyParticipant | None:
    for participant in participants:
        if participant.id == lobby.host_participant_id:
            return participant
    return None


def current_movie_id(lobby: Lobby) -> int | None:
    if lobby.status != rules.PLAYING:
        return None
    pool = lobby.pool or []
    if 0 <= lobby.pool_index < len(pool):
        return int(pool[lobby.pool_index])
    return None


def pick_sets_by_participant(
    participant_ids: Iterable[UUID],
    picks: Iterable[LobbyPick],
) -> dict[str, frozenset[int]]:
    allowed = set(participant_ids)
    picked_movies: dict[str, set[int]] = {}
    for pick in picks:
        if pick.participant_id in allowed:
            picked_movies.setdefault(str(pick.participant_id), set()).add(pick.movie_id)
    return {participant_id: frozenset(movie_ids) for participant_id, movie_ids in picked_movies.items()}


def _game_from_rows(
    lobby: Lobby,
    participants: list[LobbyParticipant],
    votes: Iterable[LobbyVote],
    picks: Iterable[LobbyPick],
) -> engine.Game:
    player_ids = {str(participant.id) for participant in participants}
    ready = frozenset(str(participant.id) for participant in participants if participant.is_ready)

    votes_by_movie: dict[int, dict[str, str]] = {}
    for vote in votes:
        participant_id = str(vote.participant_id)
        if participant_id in player_ids:
            votes_by_movie.setdefault(vote.movie_id, {})[participant_id] = vote.choice

    picks_by_player = pick_sets_by_participant({participant.id for participant in participants}, picks)

    return engine.Game(
        status=lobby.status,
        players=frozenset(player_ids),
        ready=ready,
        pool=tuple(int(movie_id) for movie_id in (lobby.pool or [])),
        pool_index=lobby.pool_index,
        current=current_movie_id(lobby),
        votes=votes_by_movie,
        picks=picks_by_player,
        candidates=tuple(int(movie_id) for movie_id in (lobby.finalists or [])),
        winners=tuple(int(movie_id) for movie_id in (lobby.winner_movie_ids or [])),
        revealed=lobby.revealed,
        picks_revealed=lobby.picks_revealed,
    )


async def load_game(
    db: AsyncSession,
    lobby: Lobby,
    participants: list[LobbyParticipant],
) -> engine.Game:
    votes = await db.scalars(select(LobbyVote).where(LobbyVote.lobby_id == lobby.id))
    picks = await db.scalars(select(LobbyPick).where(LobbyPick.lobby_id == lobby.id))
    return _game_from_rows(lobby, participants, votes, picks)


def load_game_sync(
    session: Session,
    lobby: Lobby,
    participants: list[LobbyParticipant],
) -> engine.Game:
    votes = session.scalars(select(LobbyVote).where(LobbyVote.lobby_id == lobby.id))
    picks = session.scalars(select(LobbyPick).where(LobbyPick.lobby_id == lobby.id))
    return _game_from_rows(lobby, participants, votes, picks)


def _apply_game_state(
    lobby: Lobby,
    participants: list[LobbyParticipant],
    after: engine.Game,
) -> None:
    lobby.status = after.status
    lobby.pool = list(after.pool)
    lobby.pool_index = after.pool_index
    lobby.finalists = list(after.candidates)
    lobby.winner_movie_ids = list(after.winners)
    lobby.revealed = after.revealed
    lobby.picks_revealed = after.picks_revealed
    lobby.version += 1
    timestamp = now()
    if after.status == rules.PLAYING and lobby.started_at is None:
        lobby.started_at = timestamp
    if after.status == rules.FINISHED and lobby.finished_at is None:
        lobby.finished_at = timestamp

    ready_ids = {str(participant_id) for participant_id in after.ready}
    for participant in participants:
        participant.is_ready = str(participant.id) in ready_ids


def _vote_rows(lobby_id: UUID, after: engine.Game) -> list[LobbyVote]:
    return [
        LobbyVote(
            lobby_id=lobby_id,
            movie_id=movie_id,
            participant_id=UUID(participant_id),
            choice=choice,
        )
        for movie_id, user_votes in after.votes.items()
        for participant_id, choice in user_votes.items()
    ]


def _pick_rows(lobby_id: UUID, after: engine.Game) -> list[LobbyPick]:
    return [
        LobbyPick(
            lobby_id=lobby_id,
            participant_id=UUID(participant_id),
            movie_id=movie_id,
        )
        for participant_id, movie_ids in after.picks.items()
        for movie_id in sorted(movie_ids)
    ]


@dataclass(frozen=True)
class GameRows:
    votes: list[LobbyVote]
    picks: list[LobbyPick]


def build_game_rows(lobby_id: UUID, after: engine.Game) -> GameRows:
    return GameRows(votes=_vote_rows(lobby_id, after), picks=_pick_rows(lobby_id, after))


@dataclass(frozen=True)
class SaveOutcome:
    lobby: Lobby
    changed: bool
    event: LobbyEvent | None = None
    finished: LobbyFinished | None = None


@dataclass(frozen=True)
class SavePlan:
    changed: bool
    finished: LobbyFinished | None
    rows: GameRows
    event: LobbyChanged
    after: engine.Game

    def apply(
        self,
        session: Session,
        lobby: Lobby,
        participants: list[LobbyParticipant],
    ) -> None:
        if not self.changed:
            return
        _apply_game_state(lobby, participants, self.after)
        session.execute(delete(LobbyVote).where(LobbyVote.lobby_id == lobby.id))
        session.execute(delete(LobbyPick).where(LobbyPick.lobby_id == lobby.id))
        session.add_all(self.rows.votes)
        session.add_all(self.rows.picks)
        session.flush()


def prepare_save(
    lobby: Lobby,
    before: engine.Game,
    after: engine.Game,
    reason: str,
    *,
    force: bool,
) -> SavePlan:
    update = prepare_update(before, after, force=force)
    return SavePlan(
        changed=update.changed,
        finished=finished_event(lobby, after) if update.finished else None,
        rows=build_game_rows(lobby.id, after),
        event=LobbyChanged.changed(lobby.id, lobby.version + 1, reason),
        after=after,
    )


async def save_game(
    db: AsyncSession,
    lobby: Lobby,
    participants: list[LobbyParticipant],
    before: engine.Game,
    after: engine.Game,
    reason: str = "change",
    *,
    force: bool = False,
) -> SaveOutcome:
    plan = prepare_save(lobby, before, after, reason, force=force)
    if not plan.changed:
        return SaveOutcome(lobby=lobby, changed=False)

    await db.run_sync(lambda session: plan.apply(session, lobby, participants))
    return SaveOutcome(lobby=lobby, changed=True, event=plan.event, finished=plan.finished)


def save_game_sync(
    session: Session,
    lobby: Lobby,
    participants: list[LobbyParticipant],
    before: engine.Game,
    after: engine.Game,
    reason: str = "change",
    *,
    force: bool = False,
) -> LobbyChanged | None:
    plan = prepare_save(lobby, before, after, reason, force=force)
    if not plan.changed:
        return None
    plan.apply(session, lobby, participants)
    if plan.finished is not None:
        record_group_winner_sync(session, plan.finished)
    return plan.event


def convert_guest_participant(participant: LobbyParticipant, user: User) -> None:
    participant.user_id = user.id
    participant.guest_id = None
    participant.display_name = user.username


async def merge_participant(db: AsyncSession, lobby: Lobby, source: LobbyParticipant, target: LobbyParticipant) -> None:
    if source.id == target.id:
        return
    target.is_ready = target.is_ready or source.is_ready
    if lobby.host_participant_id == source.id:
        lobby.host_participant_id = target.id

    source_votes = list(await db.scalars(select(LobbyVote).where(LobbyVote.participant_id == source.id)))
    for vote in source_votes:
        existing_vote = await db.scalar(
            select(LobbyVote).where(
                LobbyVote.lobby_id == vote.lobby_id,
                LobbyVote.movie_id == vote.movie_id,
                LobbyVote.participant_id == target.id,
            )
        )
        if existing_vote is None:
            vote.participant_id = target.id

    source_picks = list(await db.scalars(select(LobbyPick).where(LobbyPick.participant_id == source.id)))
    target_movie_ids = set(await db.scalars(select(LobbyPick.movie_id).where(LobbyPick.participant_id == target.id)))
    for source_pick in source_picks:
        if source_pick.movie_id not in target_movie_ids:
            source_pick.participant_id = target.id
            target_movie_ids.add(source_pick.movie_id)

    source_ideas = list(
        await db.scalars(
            select(LobbyIdea)
            .where(LobbyIdea.participant_id == source.id)
            .order_by(LobbyIdea.position, LobbyIdea.created_at, LobbyIdea.id)
        )
    )
    target_ideas = list(
        await db.scalars(
            select(LobbyIdea)
            .where(LobbyIdea.participant_id == target.id)
            .order_by(LobbyIdea.position, LobbyIdea.created_at, LobbyIdea.id)
        )
    )
    taken = {(idea.kind, idea.normalized_value) for idea in target_ideas}
    next_position = max((idea.position for idea in target_ideas), default=-1) + 1
    for idea in source_ideas:
        if len(target_ideas) >= idea_rules.MAX_IDEAS:
            break
        key = (idea.kind, idea.normalized_value)
        if key in taken:
            continue
        idea.participant_id = target.id
        idea.position = next_position
        next_position += 1
        taken.add(key)
        target_ideas.append(idea)

    await db.delete(source)


async def add_participant(
    db: AsyncSession,
    lobby: Lobby,
    viewer: Viewer,
    *,
    pool_config: PoolConfig | None = None,
    embedding_model: str | None = None,
    embedding_model_digest: str | None = None,
    pool_options: PoolOptions | None = None,
) -> SaveOutcome:
    config = coerce_pool_config(
        pool_config,
        embedding_model=embedding_model,
        embedding_model_digest=embedding_model_digest,
        pool_options=pool_options,
    )
    before_participants = await participants(db, lobby.id)
    before = await load_game(db, lobby, before_participants)
    db.add(
        LobbyParticipant(
            lobby_id=lobby.id,
            user_id=viewer.user_id,
            guest_id=viewer.guest_id,
            display_name=viewer.display_name,
        )
    )
    await db.flush()
    after_participants = await participants(db, lobby.id)
    await lobby_pool.rebuild_open_lobby_pool(
        db,
        lobby,
        after_participants,
        pool_config=config,
    )
    after = engine.reconcile(await load_game(db, lobby, after_participants))
    outcome = await save_game(
        db,
        lobby,
        after_participants,
        before,
        after,
        "join",
        force=True,
    )
    return outcome


def _validate_host_removal(
    lobby: Lobby,
    participants: list[LobbyParticipant],
    participant_ids: set[UUID],
    host_replacement_id: UUID | None,
) -> None:
    if lobby.host_participant_id not in participant_ids:
        if host_replacement_id is not None:
            raise ValueError("A host replacement is only valid when the host is removed")
        return
    if host_replacement_id is None or host_replacement_id in participant_ids:
        raise ValueError("Removing the host requires a remaining replacement")
    if not any(participant.id == host_replacement_id for participant in participants):
        raise ValueError("The host replacement must be a current participant")


async def remove_participants(
    db: AsyncSession,
    lobby: Lobby,
    participant_ids: set[UUID],
    reason: str,
    *,
    host_replacement_id: UUID | None = None,
    pool_config: PoolConfig | None = None,
    embedding_model: str | None = None,
    embedding_model_digest: str | None = None,
    pool_options: PoolOptions | None = None,
) -> SaveOutcome:
    config = coerce_pool_config(
        pool_config,
        embedding_model=embedding_model,
        embedding_model_digest=embedding_model_digest,
        pool_options=pool_options,
    )
    before_participants = await participants(db, lobby.id)
    _validate_host_removal(lobby, before_participants, participant_ids, host_replacement_id)
    before = await load_game(db, lobby, before_participants)
    if host_replacement_id is not None:
        lobby.host_participant_id = host_replacement_id
    for participant in before_participants:
        if participant.id in participant_ids:
            await db.delete(participant)
    await db.flush()
    after_participants = await participants(db, lobby.id)
    await lobby_pool.rebuild_open_lobby_pool(
        db,
        lobby,
        after_participants,
        pool_config=config,
    )
    after = engine.reconcile(await load_game(db, lobby, after_participants))
    return await save_game(
        db,
        lobby,
        after_participants,
        before,
        after,
        reason,
        force=True,
    )


def remove_participants_sync(
    session: Session,
    lobby: Lobby,
    participant_ids: set[UUID],
    reason: str,
    *,
    host_replacement_id: UUID | None = None,
    pool_config: PoolConfig | None = None,
    embedding_model: str | None = None,
    embedding_model_digest: str | None = None,
    pool_options: PoolOptions | None = None,
) -> LobbyChanged | None:
    config = sync_pool_config(
        pool_config,
        settings=get_settings,
        embedding_model=embedding_model,
        embedding_model_digest=embedding_model_digest,
        pool_options=pool_options,
    )
    before_participants = participants_sync(session, lobby.id)
    _validate_host_removal(lobby, before_participants, participant_ids, host_replacement_id)
    before = load_game_sync(session, lobby, before_participants)
    if host_replacement_id is not None:
        lobby.host_participant_id = host_replacement_id
    for participant in before_participants:
        if participant.id in participant_ids:
            session.delete(participant)
    session.flush()
    after_participants = participants_sync(session, lobby.id)
    lobby_pool.rebuild_open_lobby_pool_sync(
        session,
        lobby,
        after_participants,
        pool_config=config,
    )
    after = engine.reconcile(load_game_sync(session, lobby, after_participants))
    return save_game_sync(session, lobby, after_participants, before, after, reason, force=True)
