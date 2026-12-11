from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class LobbyChanged:
    lobby_id: UUID
    version: int
    reason: str

    @classmethod
    def changed(cls, lobby_id: UUID, version: int, reason: str) -> LobbyChanged:
        return cls(lobby_id, version, reason)

    @classmethod
    def deleted(cls, lobby_id: UUID, version: int) -> LobbyChanged:
        return cls(lobby_id, version + 1, "lobby_deleted")


@dataclass(frozen=True)
class LobbyRestarted:
    lobby_id: UUID
    new_lobby_id: UUID


LobbyEvent = LobbyChanged | LobbyRestarted
LobbyCallback = Callable[[LobbyEvent], Awaitable[None]]
