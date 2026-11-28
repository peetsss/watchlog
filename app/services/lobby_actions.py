from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import rules
from app.domain.lobby.exceptions import InvalidActionError, InvalidChoiceError
from app.models.lobby import Lobby
from app.services import lobby as lobby_service
from app.services.identity import Viewer

Payload = Mapping[str, object]
ActionHandler = Callable[[AsyncSession, UUID, Viewer, Payload], Awaitable[Lobby]]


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


@dataclass(frozen=True)
class LobbyAction:
    name: str
    aliases: tuple[str, ...]
    handler: ActionHandler


LOBBY_ACTIONS: Final[tuple[LobbyAction, ...]] = (
    LobbyAction(
        "ready", ("ready",), lambda db, lobby_id, viewer, payload: lobby_service.mark_ready(db, lobby_id, viewer)
    ),
    LobbyAction(
        "unready", ("unready",), lambda db, lobby_id, viewer, payload: lobby_service.unready(db, lobby_id, viewer)
    ),
    LobbyAction(
        "start", ("start",), lambda db, lobby_id, viewer, payload: lobby_service.start_lobby(db, lobby_id, viewer)
    ),
    LobbyAction(
        "vote",
        ("vote",),
        lambda db, lobby_id, viewer, payload: lobby_service.vote(
            db, lobby_id, viewer, _movie_id(payload), _choice(payload)
        ),
    ),
    LobbyAction(
        "pick",
        ("pick",),
        lambda db, lobby_id, viewer, payload: lobby_service.pick(db, lobby_id, viewer, _movie_id(payload)),
    ),
    LobbyAction(
        "advance", ("advance",), lambda db, lobby_id, viewer, payload: lobby_service.advance(db, lobby_id, viewer)
    ),
    LobbyAction(
        "next_round",
        ("next-round", "next_round"),
        lambda db, lobby_id, viewer, payload: lobby_service.next_round(db, lobby_id, viewer),
    ),
    LobbyAction(
        "finalize",
        ("finalize",),
        lambda db, lobby_id, viewer, payload: lobby_service.finalize_lobby(db, lobby_id, viewer),
    ),
    LobbyAction(
        "leave", ("leave",), lambda db, lobby_id, viewer, payload: lobby_service.leave_lobby(db, lobby_id, viewer)
    ),
    LobbyAction("end", ("end",), lambda db, lobby_id, viewer, payload: lobby_service.end_lobby(db, lobby_id, viewer)),
    LobbyAction(
        "restart", ("restart",), lambda db, lobby_id, viewer, payload: lobby_service.restart_lobby(db, lobby_id, viewer)
    ),
)

LOBBY_ACTION_ALIASES: Final[Mapping[str, str]] = MappingProxyType(
    {alias: action.name for action in LOBBY_ACTIONS for alias in action.aliases}
)
PREFETCH_ACTIONS: Final[frozenset[str]] = frozenset({"next_round", "advance", "finalize"})
_ACTIONS_BY_NAME: Final[Mapping[str, LobbyAction]] = MappingProxyType({action.name: action for action in LOBBY_ACTIONS})


def resolve_action(raw: str) -> str | None:
    return LOBBY_ACTION_ALIASES.get(raw)


async def perform_action(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    action: str,
    payload: Payload,
) -> Lobby:
    spec = _ACTIONS_BY_NAME.get(action)
    if spec is None:
        raise InvalidActionError(f"Unknown lobby action: {action!r}")
    return await spec.handler(db, lobby_id, viewer, payload)


def should_prefetch(lobby: Lobby, action_name: str) -> bool:
    return action_name in PREFETCH_ACTIONS and lobby.status in {rules.FINAL_ROUND, rules.FINISHED}
