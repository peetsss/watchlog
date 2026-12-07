from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import rules
from app.domain.lobby.actions import (
    ACTIONS_BY_NAME as _SPECS_BY_NAME,
)
from app.domain.lobby.actions import (
    LOBBY_ACTION_ALIASES,
    ActionEffect,
    resolve_action,
)
from app.domain.lobby.actions import (
    LOBBY_ACTIONS as ACTION_SPECS,
)
from app.domain.lobby.exceptions import InvalidActionError, InvalidChoiceError
from app.models.lobby import Lobby
from app.services import lobby as lobby_service
from app.services.identity import Viewer

Payload = Mapping[str, object]
ActionHandler = Callable[[AsyncSession, UUID, Viewer, Payload], Awaitable[Lobby]]
PayloadValidator = Callable[[Payload], None]

__all__ = [
    "LOBBY_ACTIONS",
    "LOBBY_ACTION_ALIASES",
    "PREFETCH_ACTIONS",
    "ActionEffect",
    "ActionResult",
    "LobbyAction",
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


_HANDLERS: Final[Mapping[str, ActionHandler]] = MappingProxyType(
    {
        "ready": lambda db, lobby_id, viewer, payload: lobby_service.mark_ready(db, lobby_id, viewer),
        "unready": lambda db, lobby_id, viewer, payload: lobby_service.unready(db, lobby_id, viewer),
        "start": lambda db, lobby_id, viewer, payload: lobby_service.start_lobby(db, lobby_id, viewer),
        "vote": lambda db, lobby_id, viewer, payload: lobby_service.vote(
            db, lobby_id, viewer, _movie_id(payload), _choice(payload)
        ),
        "pick": lambda db, lobby_id, viewer, payload: lobby_service.pick(db, lobby_id, viewer, _movie_id(payload)),
        "advance": lambda db, lobby_id, viewer, payload: lobby_service.advance(db, lobby_id, viewer),
        "next_round": lambda db, lobby_id, viewer, payload: lobby_service.next_round(db, lobby_id, viewer),
        "finalize": lambda db, lobby_id, viewer, payload: lobby_service.finalize_lobby(db, lobby_id, viewer),
        "leave": lambda db, lobby_id, viewer, payload: lobby_service.leave_lobby(db, lobby_id, viewer),
        "end": lambda db, lobby_id, viewer, payload: lobby_service.end_lobby(db, lobby_id, viewer),
        "restart": lambda db, lobby_id, viewer, payload: lobby_service.restart_lobby(db, lobby_id, viewer),
    }
)

_VALIDATORS: Final[Mapping[str, PayloadValidator]] = MappingProxyType(
    {
        "vote": _validate_vote,
        "pick": _validate_pick,
    }
)


@dataclass(frozen=True)
class LobbyAction:
    name: str
    handler: ActionHandler
    validate: PayloadValidator = _no_payload


@dataclass(frozen=True)
class ActionResult:
    lobby: Lobby
    changed: bool
    effect: ActionEffect


LOBBY_ACTIONS: Final[tuple[LobbyAction, ...]] = tuple(
    LobbyAction(
        name=spec.name,
        handler=_HANDLERS[spec.name],
        validate=_VALIDATORS.get(spec.name, _no_payload),
    )
    for spec in ACTION_SPECS
)

PREFETCH_ACTIONS: Final[frozenset[str]] = frozenset(spec.name for spec in ACTION_SPECS if spec.prefetch)
_ACTIONS_BY_NAME: Final[Mapping[str, LobbyAction]] = MappingProxyType({action.name: action for action in LOBBY_ACTIONS})


def effect_for(action: str) -> ActionEffect:
    spec = _SPECS_BY_NAME.get(action)
    if spec is None:
        raise InvalidActionError(f"Unknown lobby action: {action!r}")
    return spec.effect


async def perform_action(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    action: str,
    payload: Payload,
) -> ActionResult:
    spec = _ACTIONS_BY_NAME.get(action)
    if spec is None:
        raise InvalidActionError(f"Unknown lobby action: {action!r}")
    spec.validate(payload)
    before_version = await db.scalar(select(Lobby.version).where(Lobby.id == lobby_id))
    lobby = await spec.handler(db, lobby_id, viewer, payload)
    return ActionResult(
        lobby=lobby,
        changed=before_version is None or lobby.version != before_version,
        effect=effect_for(action),
    )


def should_prefetch(lobby: Lobby, action_name: str) -> bool:
    spec = _SPECS_BY_NAME.get(action_name)
    return bool(spec and spec.prefetch and lobby.status in {rules.FINAL_ROUND, rules.FINISHED})
