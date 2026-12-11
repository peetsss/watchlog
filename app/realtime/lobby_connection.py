import logging
from dataclasses import dataclass
from uuid import UUID

from fastapi import WebSocket, WebSocketDisconnect

from app.schemas.lobby import LobbyState

logger = logging.getLogger(__name__)

CLOSE_UNAUTHORIZED = 4401
CLOSE_FORBIDDEN = 4403
CLOSE_NOT_FOUND = 4404
CLOSE_LEFT = 4000
CLOSE_RESTARTED = 4001
CLOSE_POLICY = 1008
CLOSE_INTERNAL_ERROR = 1011
MAX_INVALID_FRAMES = 20


@dataclass
class ConnectionState:
    last_version: int
    closing: bool = False
    restarted: bool = False


class FrameGuard:
    def __init__(self, max_invalid: int = MAX_INVALID_FRAMES) -> None:
        self._max_invalid = max_invalid
        self._invalid = 0

    def invalid(self) -> bool:
        self._invalid += 1
        return self._invalid > self._max_invalid

    def reset(self) -> None:
        self._invalid = 0


class LobbyConnection:
    def __init__(self, websocket: WebSocket, lobby_id: UUID, last_version: int = 0) -> None:
        self.websocket = websocket
        self.lobby_id = lobby_id
        self.state = ConnectionState(last_version=last_version)

    async def send(self, payload: dict[str, object]) -> None:
        try:
            await self.websocket.send_json(payload)
        except RuntimeError, WebSocketDisconnect:
            logger.debug("Websocket closed before a message could be sent")

    async def send_state(self, state: LobbyState, reason: str | None = None) -> None:
        payload: dict[str, object] = {
            "type": "lobby.state",
            "lobby": state.model_dump(mode="json"),
        }
        if reason is not None:
            payload["reason"] = reason
        await self.send(payload)

    async def send_error(self, code: str, message: str) -> None:
        await self.send({"type": "lobby.error", "code": code, "message": message})

    async def send_left(self) -> None:
        await self.send({"type": "lobby.left"})

    async def send_removed(self, reason: str) -> None:
        await self.send({"type": "lobby.removed", "reason": reason})

    async def send_restarted(self, previous_uuid: UUID, new_uuid: UUID) -> None:
        await self.send(
            {
                "type": "lobby.restarted",
                "previous_uuid": str(previous_uuid),
                "new_lobby_uuid": str(new_uuid),
            }
        )

    async def close(self, code: int) -> None:
        try:
            await self.websocket.close(code=code)
        except RuntimeError:
            logger.debug("Websocket was already closed")
