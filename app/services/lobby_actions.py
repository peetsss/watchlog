from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import actions as action_specs
from app.domain.lobby import engine, rules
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
from app.models.lobby import Lobby, LobbyParticipant
from app.services.identity import Viewer
from app.services.lobby_events import clear_save_changed, take_save_changed
from app.services.lobby_pipeline import perform_game_action, perform_removal
from app.services.lobby_store import host_participant, load_game, participants

Payload = Mapping[str, object]
ActionHandler = Callable[[AsyncSession, UUID, Viewer, Payload], Awaitable[Lobby]]
PayloadValidator = Callable[[Payload], None]

__all__ = [
    "LOBBY_COMMANDS",
    "ActionEffect",
    "ActionResult",
    "effect_for",
    "perform_action",
    "resolve_action",
    "should_prefetch",
]


def _movie_id(payload: Payload) -> int:
    raw = payload.get("movie_id")
    if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
        raise InvalidChoiceError("movie_id must be a positive integer")
    return raw


def _choice(payload: Payload) -> str:
    raw = payload.get("choice")
    if not isinstance(raw, str):
        raise InvalidChoiceError("choice must be a string")
    return raw


def _validate_vote(payload: Payload) -> None:
    _movie_id(payload)
    _choice(payload)


def _validate_pick(payload: Payload) -> None:
    _movie_id(payload)


def _no_payload(_: Payload) -> None:
    return None


async def mark_ready(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    return await perform_game_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.READY,
        apply=lambda game, participant: engine.mark_ready(game, str(participant.id)),
        reason="ready",
    )


async def unready(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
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
    return await participants(db, lobby.id)


async def start_lobby(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    return await perform_game_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.START,
        prepare=_prepare_start,
        apply=lambda game, participant: engine.start(game, game.ready | {str(participant.id)}),
        reason="start",
    )


async def vote(db: AsyncSession, lobby_id: UUID, viewer: Viewer, movie_id: int, choice: str) -> Lobby:
    if choice not in rules.VOTE_CHOICES:
        raise InvalidChoiceError("That vote is not valid.")

    def precondition(lobby: Lobby, _: LobbyParticipant) -> None:
        if lobby.revealed:
            raise InvalidStateError("This movie has already been revealed.")

    def apply(game: engine.Game, participant: LobbyParticipant) -> engine.Game | None:
        if game.current is None:
            return engine.reconcile(game)
        if movie_id != game.current:
            return None
        return engine.vote(game, str(participant.id), movie_id, choice)

    return await perform_game_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.VOTE,
        apply=apply,
        reason="vote",
        precondition=precondition,
    )


async def next_round(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    def require_revealed(lobby: Lobby, _: LobbyParticipant) -> None:
        if not lobby.revealed:
            raise InvalidStateError("This movie has not been revealed yet.")

    return await perform_game_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.NEXT_ROUND,
        apply=lambda game, _: engine.next_round(game),
        reason="next_round",
        precondition=require_revealed,
    )


async def pick(db: AsyncSession, lobby_id: UUID, viewer: Viewer, movie_id: int) -> Lobby:
    def precondition(lobby: Lobby, _: LobbyParticipant) -> None:
        if lobby.picks_revealed:
            raise InvalidStateError("The final picks have already been revealed.")

    def apply(game: engine.Game, participant: LobbyParticipant) -> engine.Game:
        if movie_id not in game.candidates:
            raise InvalidChoiceError("That movie is not a finalist.")
        return engine.pick(game, str(participant.id), movie_id)

    return await perform_game_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.PICK,
        apply=apply,
        reason="pick",
        precondition=precondition,
    )


async def advance(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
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


async def finalize_lobby(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    def require_host_before_reveal(lobby: Lobby, participant: LobbyParticipant) -> None:
        if not lobby.picks_revealed and participant.id != lobby.host_participant_id:
            raise NotHostError("Only the host can finalize before every pick is in.")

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


async def leave_lobby(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    return await perform_removal(
        db,
        lobby_id,
        viewer,
        spec=action_specs.LEAVE,
        reason="leave",
    )


async def end_lobby(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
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
    handler: ActionHandler
    validate: PayloadValidator = _no_payload


async def _restart_lobby(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    payload: Payload,
) -> Lobby:
    from app.services import lobby as lobby_service

    return await lobby_service.restart_lobby(db, lobby_id, viewer)


LOBBY_COMMANDS: Final[tuple[LobbyCommand, ...]] = (
    LobbyCommand(
        READY,
        lambda db, lobby_id, viewer, payload: mark_ready(db, lobby_id, viewer),
    ),
    LobbyCommand(
        UNREADY,
        lambda db, lobby_id, viewer, payload: unready(db, lobby_id, viewer),
    ),
    LobbyCommand(
        START,
        lambda db, lobby_id, viewer, payload: start_lobby(db, lobby_id, viewer),
    ),
    LobbyCommand(
        VOTE,
        lambda db, lobby_id, viewer, payload: vote(db, lobby_id, viewer, _movie_id(payload), _choice(payload)),
        _validate_vote,
    ),
    LobbyCommand(
        PICK,
        lambda db, lobby_id, viewer, payload: pick(db, lobby_id, viewer, _movie_id(payload)),
        _validate_pick,
    ),
    LobbyCommand(
        ADVANCE,
        lambda db, lobby_id, viewer, payload: advance(db, lobby_id, viewer),
    ),
    LobbyCommand(
        NEXT_ROUND,
        lambda db, lobby_id, viewer, payload: next_round(db, lobby_id, viewer),
    ),
    LobbyCommand(
        FINALIZE,
        lambda db, lobby_id, viewer, payload: finalize_lobby(db, lobby_id, viewer),
    ),
    LobbyCommand(
        LEAVE,
        lambda db, lobby_id, viewer, payload: leave_lobby(db, lobby_id, viewer),
    ),
    LobbyCommand(
        END,
        lambda db, lobby_id, viewer, payload: end_lobby(db, lobby_id, viewer),
    ),
    LobbyCommand(
        RESTART,
        _restart_lobby,
    ),
)

_COMMANDS_BY_NAME: Final[Mapping[str, LobbyCommand]] = MappingProxyType(
    {command.spec.name: command for command in LOBBY_COMMANDS}
)


@dataclass(frozen=True)
class ActionResult:
    lobby: Lobby
    changed: bool
    effect: ActionEffect


def _command(action: str) -> LobbyCommand:
    command = _COMMANDS_BY_NAME.get(action)
    if command is None:
        raise InvalidActionError(f"Unknown lobby action: {action!r}")
    return command


def effect_for(action: str) -> ActionEffect:
    return _command(action).spec.effect


async def perform_action(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    action: str,
    payload: Payload,
) -> ActionResult:
    command = _command(action)
    command.validate(payload)
    clear_save_changed(db)
    lobby = await command.handler(db, lobby_id, viewer, payload)
    return ActionResult(
        lobby=lobby,
        changed=take_save_changed(db),
        effect=command.spec.effect,
    )


def should_prefetch(lobby: Lobby, action_name: str) -> bool:
    command = _COMMANDS_BY_NAME.get(action_name)
    return bool(command and lobby.status in command.spec.prefetch_statuses)
