from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import rules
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
from app.domain.lobby.exceptions import InvalidActionError, InvalidChoiceError
from app.models.lobby import Lobby
from app.services import lobby as lobby_service
from app.services.identity import Viewer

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


@dataclass(frozen=True)
class LobbyCommand:
    spec: LobbyActionSpec
    handler: ActionHandler
    validate: PayloadValidator = _no_payload


LOBBY_COMMANDS: Final[tuple[LobbyCommand, ...]] = (
    LobbyCommand(
        READY,
        lambda db, lobby_id, viewer, payload: lobby_service.mark_ready(db, lobby_id, viewer),
    ),
    LobbyCommand(
        UNREADY,
        lambda db, lobby_id, viewer, payload: lobby_service.unready(db, lobby_id, viewer),
    ),
    LobbyCommand(
        START,
        lambda db, lobby_id, viewer, payload: lobby_service.start_lobby(db, lobby_id, viewer),
    ),
    LobbyCommand(
        VOTE,
        lambda db, lobby_id, viewer, payload: lobby_service.vote(
            db, lobby_id, viewer, _movie_id(payload), _choice(payload)
        ),
        _validate_vote,
    ),
    LobbyCommand(
        PICK,
        lambda db, lobby_id, viewer, payload: lobby_service.pick(db, lobby_id, viewer, _movie_id(payload)),
        _validate_pick,
    ),
    LobbyCommand(
        ADVANCE,
        lambda db, lobby_id, viewer, payload: lobby_service.advance(db, lobby_id, viewer),
    ),
    LobbyCommand(
        NEXT_ROUND,
        lambda db, lobby_id, viewer, payload: lobby_service.next_round(db, lobby_id, viewer),
    ),
    LobbyCommand(
        FINALIZE,
        lambda db, lobby_id, viewer, payload: lobby_service.finalize_lobby(db, lobby_id, viewer),
    ),
    LobbyCommand(
        LEAVE,
        lambda db, lobby_id, viewer, payload: lobby_service.leave_lobby(db, lobby_id, viewer),
    ),
    LobbyCommand(
        END,
        lambda db, lobby_id, viewer, payload: lobby_service.end_lobby(db, lobby_id, viewer),
    ),
    LobbyCommand(
        RESTART,
        lambda db, lobby_id, viewer, payload: lobby_service.restart_lobby(db, lobby_id, viewer),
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
    before_version = await db.scalar(select(Lobby.version).where(Lobby.id == lobby_id))
    lobby = await command.handler(db, lobby_id, viewer, payload)
    return ActionResult(
        lobby=lobby,
        changed=before_version is None or lobby.version != before_version,
        effect=command.spec.effect,
    )


def should_prefetch(lobby: Lobby, action_name: str) -> bool:
    command = _COMMANDS_BY_NAME.get(action_name)
    return bool(command and command.spec.prefetch and lobby.status in {rules.FINAL_ROUND, rules.FINISHED})
