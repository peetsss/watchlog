from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.domain.lobby import engine, rules
from app.domain.lobby.exceptions import LobbyNotFoundError, NotAMemberError
from app.models.group import GroupMovie
from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyParticipant, LobbyPick, LobbyVote
from app.models.user import User
from app.realtime.events import LobbyChanged
from app.services.identity import Viewer
from app.services.lobby_events import LobbyEventPolicy, effective_policy, has_publisher, publish, queue_event
from app.services.lobby_roster import plan_removal
from app.services.lobby_state import prepare_update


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

    picks_by_player: dict[str, int] = {}
    for pick in picks:
        participant_id = str(pick.participant_id)
        if participant_id in player_ids:
            picks_by_player[participant_id] = pick.movie_id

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
        winner=lobby.winner_movie_id,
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


async def _record_group_winner(db: AsyncSession, lobby: Lobby, game: engine.Game) -> None:
    if lobby.type != rules.GROUP_LOBBY or lobby.group_id is None:
        return
    if game.status != rules.FINISHED or game.winner is None:
        return
    existing = await db.scalar(
        select(GroupMovie).where(
            GroupMovie.group_id == lobby.group_id,
            GroupMovie.movie_id == game.winner,
        )
    )
    if existing is not None:
        return
    host = await db.scalar(select(LobbyParticipant).where(LobbyParticipant.id == lobby.host_participant_id))
    try:
        async with db.begin_nested():
            db.add(
                GroupMovie(
                    group_id=lobby.group_id,
                    movie_id=game.winner,
                    suggested_by_id=host.user_id if host is not None else None,
                )
            )
            await db.flush()
    except IntegrityError:
        raced = await db.scalar(
            select(GroupMovie).where(
                GroupMovie.group_id == lobby.group_id,
                GroupMovie.movie_id == game.winner,
            )
        )
        if raced is None:
            raise


def _record_group_winner_sync(session: Session, lobby: Lobby, game: engine.Game) -> None:
    if lobby.type != rules.GROUP_LOBBY or lobby.group_id is None:
        return
    if game.status != rules.FINISHED or game.winner is None:
        return
    existing = session.scalar(
        select(GroupMovie).where(
            GroupMovie.group_id == lobby.group_id,
            GroupMovie.movie_id == game.winner,
        )
    )
    if existing is not None:
        return
    host = session.get(LobbyParticipant, lobby.host_participant_id)
    try:
        with session.begin_nested():
            session.add(
                GroupMovie(
                    group_id=lobby.group_id,
                    movie_id=game.winner,
                    suggested_by_id=host.user_id if host is not None else None,
                )
            )
            session.flush()
    except IntegrityError:
        raced = session.scalar(
            select(GroupMovie).where(
                GroupMovie.group_id == lobby.group_id,
                GroupMovie.movie_id == game.winner,
            )
        )
        if raced is None:
            raise


def _apply_game_state(
    lobby: Lobby,
    participants: list[LobbyParticipant],
    after: engine.Game,
) -> None:
    lobby.status = after.status
    lobby.pool = list(after.pool)
    lobby.pool_index = after.pool_index
    lobby.finalists = list(after.candidates)
    lobby.winner_movie_id = after.winner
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
        for participant_id, movie_id in after.picks.items()
    ]


@dataclass(frozen=True)
class GameRows:
    votes: list[LobbyVote]
    picks: list[LobbyPick]


def build_game_rows(lobby_id: UUID, after: engine.Game) -> GameRows:
    return GameRows(votes=_vote_rows(lobby_id, after), picks=_pick_rows(lobby_id, after))


@dataclass(frozen=True)
class SavePlan:
    changed: bool
    finished: bool
    rows: GameRows
    event: LobbyChanged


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
        finished=update.finished,
        rows=build_game_rows(lobby.id, after),
        event=LobbyChanged.changed(lobby.id, lobby.version + 1, reason),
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
    policy: LobbyEventPolicy = LobbyEventPolicy.PUBLISH,
) -> Lobby:
    policy = effective_policy(db, policy)
    plan = prepare_save(lobby, before, after, reason, force=force)
    if not plan.changed:
        return lobby
    if policy is LobbyEventPolicy.PUBLISH and not has_publisher(db):
        raise RuntimeError("Lobby state cannot be committed without a publisher")
    if plan.finished:
        await _record_group_winner(db, lobby, after)

    _apply_game_state(lobby, participants, after)
    await db.execute(delete(LobbyVote).where(LobbyVote.lobby_id == lobby.id))
    await db.execute(delete(LobbyPick).where(LobbyPick.lobby_id == lobby.id))
    db.add_all(plan.rows.votes)
    db.add_all(plan.rows.picks)

    event = plan.event
    if policy is LobbyEventPolicy.PUBLISH:
        await db.commit()
        await publish(db, event)
    elif policy is LobbyEventPolicy.QUEUE:
        queue_event(db, event)
    return lobby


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
    if plan.finished:
        _record_group_winner_sync(session, lobby, after)
    _apply_game_state(lobby, participants, after)
    session.execute(delete(LobbyVote).where(LobbyVote.lobby_id == lobby.id))
    session.execute(delete(LobbyPick).where(LobbyPick.lobby_id == lobby.id))
    session.add_all(plan.rows.votes)
    session.add_all(plan.rows.picks)
    session.flush()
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

    source_pick = await db.scalar(select(LobbyPick).where(LobbyPick.participant_id == source.id))
    if source_pick is not None:
        existing_pick = await db.scalar(select(LobbyPick).where(LobbyPick.participant_id == target.id))
        if existing_pick is None:
            source_pick.participant_id = target.id

    await db.delete(source)


async def add_participant(
    db: AsyncSession,
    lobby: Lobby,
    viewer: Viewer,
    *,
    policy: LobbyEventPolicy = LobbyEventPolicy.PUBLISH,
) -> Lobby:
    policy = effective_policy(db, policy)
    if policy is LobbyEventPolicy.PUBLISH and not has_publisher(db):
        raise RuntimeError("Lobby state cannot be committed without a publisher")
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
    after = engine.reconcile(await load_game(db, lobby, after_participants))
    return await save_game(
        db,
        lobby,
        after_participants,
        before,
        after,
        "join",
        force=True,
        policy=policy,
    )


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
    policy: LobbyEventPolicy = LobbyEventPolicy.QUEUE,
) -> Lobby:
    policy = effective_policy(db, policy)
    if policy is LobbyEventPolicy.PUBLISH and not has_publisher(db):
        raise RuntimeError("Lobby state cannot be committed without a publisher")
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
    after = engine.reconcile(await load_game(db, lobby, after_participants))
    return await save_game(
        db,
        lobby,
        after_participants,
        before,
        after,
        reason,
        force=True,
        policy=policy,
    )


def remove_participants_sync(
    session: Session,
    lobby: Lobby,
    participant_ids: set[UUID],
    reason: str,
    *,
    host_replacement_id: UUID | None = None,
) -> LobbyChanged | None:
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
    after = engine.reconcile(load_game_sync(session, lobby, after_participants))
    return save_game_sync(session, lobby, after_participants, before, after, reason, force=True)


def _participant_is_active(session: Session, participant: LobbyParticipant, now: datetime) -> bool:
    if participant.user_id is not None:
        user = session.get(User, participant.user_id)
        return user is not None and user.is_active
    if participant.guest_id is not None:
        guest = session.get(Guest, participant.guest_id)
        return (
            guest is not None
            and guest.claimed_by_user_id is None
            and (guest.expires_at is None or guest.expires_at > now)
        )
    return False


def remove_user_from_lobbies_sync(
    session: Session,
    user_id: int,
    reason: str = "member_disabled",
) -> list[LobbyChanged]:
    lobby_ids = list(
        session.scalars(
            select(LobbyParticipant.lobby_id)
            .join(Lobby, Lobby.id == LobbyParticipant.lobby_id)
            .where(
                LobbyParticipant.user_id == user_id,
                Lobby.status.in_(list(rules.ACTIVE_STATUSES)),
            )
        )
    )
    if not lobby_ids:
        return []

    lobbies = list(
        session.scalars(
            select(Lobby)
            .where(Lobby.id.in_(lobby_ids))
            .order_by(Lobby.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    events: list[LobbyChanged] = []
    now = datetime.now(UTC)
    for lobby in lobbies:
        current_participants = participants_sync(session, lobby.id)
        participant = next((row for row in current_participants if row.user_id == user_id), None)
        if participant is None:
            continue

        plan = plan_removal(
            lobby,
            current_participants,
            {participant.id},
            lambda row: _participant_is_active(session, row, now),
        )
        if plan.delete_lobby:
            events.append(LobbyChanged.deleted(lobby.id, lobby.version))
            session.delete(lobby)
            continue

        event = remove_participants_sync(
            session,
            lobby,
            {participant.id},
            reason,
            host_replacement_id=plan.host_replacement_id,
        )
        if event is not None:
            events.append(event)
    return events
