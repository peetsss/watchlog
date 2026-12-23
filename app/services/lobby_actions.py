from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.domain.lobby import actions as action_specs
from app.domain.lobby import engine, rules
from app.domain.lobby import taste as taste_rules
from app.domain.lobby.actions import (
    ADVANCE,
    END,
    FINALIZE,
    LEAVE,
    NEXT_ROUND,
    PICK,
    READY,
    RESTART,
    START,
    TASTE,
    UNREADY,
    VOTE,
    ActionEffect,
    LobbyActionSpec,
    resolve_action,
)
from app.domain.lobby.exceptions import (
    InvalidActionError,
    InvalidChoiceError,
    InvalidStateError,
    NotHostError,
)
from app.domain.lobby.taste import TasteSwitchError
from app.models.lobby import Lobby, LobbyParticipant
from app.services import lobby_pool, locks, personal_list
from app.services.identity import Viewer
from app.services.lobby_lock import LockedLobby
from app.services.lobby_pipeline import perform_game_action, perform_removal, require_host, require_status
from app.services.lobby_store import (
    SaveOutcome,
    changed_lobby_outcome,
    get_lobby,
    host_participant,
    load_game,
    participant_for_viewer,
    participants,
)
from app.services.recommendations import PoolConfig

Payload = Mapping[str, object]
ActionHandler = Callable[[AsyncSession, UUID, Viewer, Payload], Awaitable[SaveOutcome]]
SettingsActionHandler = Callable[[AsyncSession, UUID, Viewer, Payload, Settings], Awaitable[SaveOutcome]]

__all__ = [
    "LOBBY_COMMANDS",
    "ActionEffect",
    "command_for",
    "effect_for",
    "perform_action",
    "perform_command",
    "resolve_action",
    "should_prefetch",
]


def _movie_id(payload: Payload) -> int:
    raw = payload.get("movie_id")
    if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
        raise InvalidChoiceError("movie_id must be a positive integer")
    return raw


def _movie_ids(payload: Payload) -> list[int]:
    raw = payload.get("movie_ids")
    if not isinstance(raw, list) or not raw:
        raise InvalidChoiceError("movie_ids must be a non-empty list of positive integers")
    movie_ids: list[int] = []
    seen: set[int] = set()
    for value in raw:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise InvalidChoiceError("movie_ids must be a non-empty list of positive integers")
        if value not in seen:
            seen.add(value)
            movie_ids.append(value)
    if len(movie_ids) > rules.FINALIST_COUNT:
        raise InvalidChoiceError(f"movie_ids must contain at most {rules.FINALIST_COUNT} values")
    return movie_ids


def _choice(payload: Payload) -> str:
    raw = payload.get("choice")
    if not isinstance(raw, str):
        raise InvalidChoiceError("choice must be a string")
    return raw


def _taste_switches(lobby: Lobby, payload: Payload) -> tuple[bool, bool]:
    try:
        return taste_rules.parse_taste_action(
            lobby.type,
            lobby.use_group_taste,
            lobby.use_member_taste,
            payload,
        )
    except TasteSwitchError as exc:
        raise InvalidChoiceError(str(exc)) from exc


async def _require_prelock_authorization(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    spec: LobbyActionSpec,
    precondition: Callable[[Lobby, LobbyParticipant], None] | None = None,
) -> Lobby | None:
    lobby = await get_lobby(db, lobby_id)
    current = await participants(db, lobby_id)
    if lobby.status in spec.noop_statuses:
        return None
    participant = participant_for_viewer(current, viewer)
    if spec.require_host:
        require_host(current, lobby, viewer)
    require_status(lobby, *spec.statuses)
    if precondition is not None:
        precondition(lobby, participant)
    return lobby


async def mark_ready(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    payload: Payload,
) -> SaveOutcome:
    return await perform_game_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.READY,
        apply=lambda game, participant: engine.mark_ready(game, str(participant.id)),
        reason="ready",
    )


async def unready(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    payload: Payload,
) -> SaveOutcome:
    return await perform_game_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.UNREADY,
        apply=lambda game, participant: engine.unready(game, str(participant.id)),
        reason="unready",
    )


async def _prepare_start(
    db: AsyncSession,
    lobby: Lobby,
    current_participants: list[LobbyParticipant],
    pool_config: PoolConfig,
) -> list[LobbyParticipant]:
    host = host_participant(current_participants, lobby)
    if host is None:
        raise NotHostError("Only the host can do that.")
    before = await load_game(db, lobby, current_participants)
    participating = before.ready | {str(host.id)}
    participating_ids = {UUID(participant_id) for participant_id in participating}
    for participant in current_participants:
        if participant.id not in participating_ids:
            await db.delete(participant)
    await db.flush()
    remaining = await participants(db, lobby.id)
    selection = await lobby_pool.select_idea_pool(db, lobby, pool_config=pool_config)
    if selection is None and lobby.type == rules.OPEN_LOBBY:
        selection = await lobby_pool.select_lobby_pool(
            db,
            lobby,
            participants=remaining,
            pool_config=pool_config,
        )
    if selection is not None:
        lobby.pool = selection.movie_ids
        lobby.pool_strategy = selection.strategy
    return remaining


async def start_lobby(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    payload: Payload,
    settings: Settings,
) -> SaveOutcome:
    pool_config = PoolConfig.from_settings(settings)
    return await perform_game_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.START,
        prepare=lambda db, lobby, current: _prepare_start(db, lobby, current, pool_config),
        apply=lambda game, participant: engine.start(game, game.ready | {str(participant.id)}),
        reason="start",
        lock_group=True,
    )


async def taste_lobby(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    payload: Payload,
    settings: Settings,
) -> SaveOutcome:
    locked = await LockedLobby.open(db, lobby_id, viewer)
    lobby = locked.lobby
    require_host(locked.participants, lobby, viewer)
    require_status(lobby, *action_specs.TASTE.statuses)
    use_group_taste, use_member_taste = _taste_switches(lobby, payload)
    previous = (lobby.use_group_taste, lobby.use_member_taste, lobby.pool_strategy, list(lobby.pool))
    lobby.use_group_taste = use_group_taste
    lobby.use_member_taste = use_member_taste
    selection = await lobby_pool.select_lobby_pool(
        db,
        lobby,
        participants=locked.participants,
        pool_config=PoolConfig.from_settings(settings),
    )
    current = (use_group_taste, use_member_taste, selection.strategy, selection.movie_ids)
    if current == previous:
        return SaveOutcome(lobby=lobby, changed=False)
    lobby.pool = selection.movie_ids
    lobby.pool_strategy = selection.strategy
    await db.flush()
    return changed_lobby_outcome(lobby, "taste")


async def vote(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    payload: Payload,
) -> SaveOutcome:
    movie_id = _movie_id(payload)
    choice = _choice(payload)
    if choice not in rules.VOTE_CHOICES:
        raise InvalidChoiceError("That vote is not valid.")

    def precondition(lobby: Lobby, _: LobbyParticipant) -> None:
        if lobby.revealed:
            raise InvalidStateError("This movie has already been revealed.")

    snapshot = await _require_prelock_authorization(
        db,
        lobby_id,
        viewer,
        action_specs.VOTE,
        precondition=precondition,
    )
    if snapshot is not None:
        if choice == rules.WATCHED and viewer.user_id is not None:
            await locks.lock_user(db, viewer.user_id)
        await locks.lock_movies(db, [movie_id])
    accepted = False

    def apply(game: engine.Game, participant: LobbyParticipant) -> engine.Game | None:
        nonlocal accepted
        if game.current is None:
            return engine.reconcile(game)
        if movie_id != game.current:
            return None
        accepted = str(participant.id) in game.players
        return engine.vote(game, str(participant.id), movie_id, choice)

    outcome = await perform_game_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.VOTE,
        apply=apply,
        reason="vote",
        precondition=precondition,
        lock_group=True,
    )
    if accepted and choice == rules.WATCHED:
        if viewer.user_id is not None:
            await personal_list.ensure_seen_entry(db, viewer.user_id, movie_id)
        elif viewer.guest_id is not None:
            await personal_list.record_guest_seen_entry(db, viewer.guest_id, movie_id)
    return outcome


async def next_round(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    payload: Payload,
) -> SaveOutcome:
    return await perform_game_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.NEXT_ROUND,
        apply=lambda game, _: engine.next_round(game),
        reason="next_round",
    )


async def pick(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    payload: Payload,
) -> SaveOutcome:
    movie_ids = _movie_ids(payload)
    snapshot = await _require_prelock_authorization(db, lobby_id, viewer, action_specs.PICK)
    if snapshot is not None:
        await locks.lock_movies(db, movie_ids)

    def apply(game: engine.Game, participant: LobbyParticipant) -> engine.Game:
        if any(movie_id not in game.candidates for movie_id in movie_ids):
            raise InvalidChoiceError("That movie is not a finalist.")
        return engine.pick(game, str(participant.id), movie_ids)

    return await perform_game_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.PICK,
        apply=apply,
        reason="pick",
    )


async def advance(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    payload: Payload,
) -> SaveOutcome:
    def require_hidden(lobby: Lobby, _: LobbyParticipant) -> None:
        if lobby.revealed:
            raise InvalidStateError("This movie has already been revealed.")

    return await perform_game_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.ADVANCE,
        apply=lambda game, _: engine.reconcile(game) if game.current is None else engine.advance(game),
        reason="advance",
        precondition=require_hidden,
    )


async def finalize_lobby(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    payload: Payload,
) -> SaveOutcome:
    def require_host_before_reveal(lobby: Lobby, participant: LobbyParticipant) -> None:
        if not lobby.picks_revealed and participant.id != lobby.host_participant_id:
            raise NotHostError("Only the host can finalize before every pick is in.")

    snapshot = await _require_prelock_authorization(
        db,
        lobby_id,
        viewer,
        action_specs.FINALIZE,
        precondition=require_host_before_reveal,
    )
    if snapshot is not None:
        if snapshot.type == rules.GROUP_LOBBY:
            participant_user_ids = await db.scalars(
                select(LobbyParticipant.user_id).where(LobbyParticipant.lobby_id == snapshot.id)
            )
            await locks.lock_users(
                db,
                [int(user_id) for user_id in participant_user_ids if user_id is not None],
            )
        candidate_movie_ids = {int(movie_id) for movie_id in [*(snapshot.pool or []), *(snapshot.finalists or [])]}
        await locks.lock_movies(db, candidate_movie_ids)
    return await perform_game_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.FINALIZE,
        apply=lambda game, _: engine.finalize(game),
        reason="finalize",
        precondition=require_host_before_reveal,
        lock_group=True,
    )


async def leave_lobby(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    payload: Payload,
    settings: Settings,
) -> SaveOutcome:
    return await perform_removal(
        db,
        lobby_id,
        viewer,
        spec=action_specs.LEAVE,
        reason="leave",
        pool_config=PoolConfig.from_settings(settings),
    )


async def end_lobby(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    payload: Payload,
) -> SaveOutcome:
    return await perform_game_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.END,
        apply=lambda game, _: engine.end(game),
        reason="end",
    )


@dataclass(frozen=True)
class LobbyCommand:
    spec: LobbyActionSpec
    handler: ActionHandler | None = None
    settings_handler: SettingsActionHandler | None = None

    async def perform(
        self,
        db: AsyncSession,
        lobby_id: UUID,
        viewer: Viewer,
        payload: Payload,
        *,
        settings: Settings | None = None,
    ) -> SaveOutcome:
        if self.settings_handler is not None:
            if settings is None:
                raise RuntimeError(f"Lobby action {self.spec.name!r} requires settings")
            return await self.settings_handler(db, lobby_id, viewer, payload, settings)
        if self.handler is None:
            raise InvalidActionError(f"No handler for lobby action: {self.spec.name!r}")
        return await self.handler(db, lobby_id, viewer, payload)


LOBBY_COMMANDS: Final[tuple[LobbyCommand, ...]] = (
    LobbyCommand(READY, handler=mark_ready),
    LobbyCommand(UNREADY, handler=unready),
    LobbyCommand(START, settings_handler=start_lobby),
    LobbyCommand(TASTE, settings_handler=taste_lobby),
    LobbyCommand(VOTE, handler=vote),
    LobbyCommand(PICK, handler=pick),
    LobbyCommand(ADVANCE, handler=advance),
    LobbyCommand(NEXT_ROUND, handler=next_round),
    LobbyCommand(FINALIZE, handler=finalize_lobby),
    LobbyCommand(LEAVE, settings_handler=leave_lobby),
    LobbyCommand(END, handler=end_lobby),
    LobbyCommand(RESTART),
)

_COMMANDS_BY_NAME: Final[Mapping[str, LobbyCommand]] = MappingProxyType(
    {command.spec.name: command for command in LOBBY_COMMANDS}
)


def _command(action: str) -> LobbyCommand:
    command = _COMMANDS_BY_NAME.get(action)
    if command is None:
        raise InvalidActionError(f"Unknown lobby action: {action!r}")
    return command


def command_for(action: str) -> LobbyCommand:
    return _command(action)


def effect_for(action: str) -> ActionEffect:
    return _command(action).spec.effect


async def perform_command(
    command: LobbyCommand,
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    payload: Payload,
    *,
    settings: Settings | None = None,
) -> SaveOutcome:
    return await command.perform(db, lobby_id, viewer, payload, settings=settings)


async def perform_action(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    action: str,
    payload: Payload,
    *,
    settings: Settings | None = None,
) -> SaveOutcome:
    return await perform_command(command_for(action), db, lobby_id, viewer, payload, settings=settings)


def should_prefetch(lobby: Lobby, action_name: str) -> bool:
    command = _COMMANDS_BY_NAME.get(action_name)
    return bool(command and lobby.status in command.spec.prefetch_statuses)
