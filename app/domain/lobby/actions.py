from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Final

from app.domain.lobby import rules


class ActionEffect(Enum):
    NONE = "none"
    LEAVE = "leave"
    RESTART = "restart"


@dataclass(frozen=True)
class LobbyActionSpec:
    name: str
    aliases: tuple[str, ...]
    statuses: tuple[str, ...]
    noop_statuses: tuple[str, ...] = ()
    require_host: bool = False
    effect: ActionEffect = ActionEffect.NONE
    prefetch_statuses: tuple[str, ...] = ()


READY: Final[LobbyActionSpec] = LobbyActionSpec("ready", ("ready",), (rules.READY,))
UNREADY: Final[LobbyActionSpec] = LobbyActionSpec("unready", ("unready",), (rules.READY,))
START: Final[LobbyActionSpec] = LobbyActionSpec("start", ("start",), (rules.READY,), require_host=True)
TASTE: Final[LobbyActionSpec] = LobbyActionSpec("taste", ("taste",), (rules.READY,), require_host=True)
VOTE: Final[LobbyActionSpec] = LobbyActionSpec("vote", ("vote",), (rules.PLAYING,))
PICK: Final[LobbyActionSpec] = LobbyActionSpec("pick", ("pick",), (rules.FINAL_ROUND,))
ADVANCE: Final[LobbyActionSpec] = LobbyActionSpec(
    "advance",
    ("advance",),
    (rules.PLAYING,),
    require_host=True,
    prefetch_statuses=(rules.FINAL_ROUND, rules.FINISHED),
)
NEXT_ROUND: Final[LobbyActionSpec] = LobbyActionSpec(
    "next_round",
    ("next-round", "next_round"),
    (rules.PLAYING,),
    noop_statuses=(rules.FINAL_ROUND, rules.FINISHED),
    prefetch_statuses=(rules.FINAL_ROUND, rules.FINISHED),
)
FINALIZE: Final[LobbyActionSpec] = LobbyActionSpec(
    "finalize",
    ("finalize",),
    (rules.FINAL_ROUND,),
    noop_statuses=(rules.FINISHED,),
    prefetch_statuses=(rules.FINAL_ROUND, rules.FINISHED),
)
LEAVE: Final[LobbyActionSpec] = LobbyActionSpec(
    "leave",
    ("leave",),
    tuple(sorted(rules.ACTIVE_STATUSES)),
    effect=ActionEffect.LEAVE,
)
END: Final[LobbyActionSpec] = LobbyActionSpec(
    "end",
    ("end",),
    tuple(sorted(rules.ACTIVE_STATUSES)),
    noop_statuses=(rules.FINISHED,),
    require_host=True,
)
RESTART: Final[LobbyActionSpec] = LobbyActionSpec(
    "restart",
    ("restart",),
    (rules.FINISHED,),
    require_host=True,
    effect=ActionEffect.RESTART,
)

LOBBY_ACTIONS: Final[tuple[LobbyActionSpec, ...]] = (
    READY,
    UNREADY,
    START,
    TASTE,
    VOTE,
    PICK,
    ADVANCE,
    NEXT_ROUND,
    FINALIZE,
    LEAVE,
    END,
    RESTART,
)

LOBBY_ACTION_ALIASES: Final[Mapping[str, str]] = MappingProxyType(
    {alias: spec.name for spec in LOBBY_ACTIONS for alias in spec.aliases}
)


def resolve_action(raw: str) -> str | None:
    return LOBBY_ACTION_ALIASES.get(raw)


def allows_status(spec: LobbyActionSpec, status: str, *, viewer_is_host: bool) -> bool:
    return status in spec.statuses and (not spec.require_host or viewer_is_host)
