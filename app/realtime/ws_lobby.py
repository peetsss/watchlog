import json
import logging
from http.cookies import CookieError, SimpleCookie
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.core.config import Settings
from app.core.rate_limit import rate_limit_key
from app.domain.lobby.errors import error_details
from app.domain.lobby.exceptions import LobbyError, LobbyNotFoundError, NotAMemberError
from app.realtime.events import LobbyEvent, LobbyRestarted
from app.schemas.lobby import LobbyState
from app.services import lobby_actions, lobby_intents, lobby_projection
from app.services.identity import Viewer
from app.services.session_service import SessionRefresh, SessionService
from app.services.viewer_session import resolve_viewer

logger = logging.getLogger(__name__)

router = APIRouter()

CLOSE_UNAUTHORIZED = 4401
CLOSE_FORBIDDEN = 4403
CLOSE_NOT_FOUND = 4404
CLOSE_LEFT = 4000
CLOSE_RESTARTED = 4001
CLOSE_POLICY = 1008
CLOSE_INTERNAL_ERROR = 1011
MAX_INVALID_FRAMES = 20


def _cookie_value(websocket: WebSocket, name: str) -> str | None:
    header = websocket.headers.get("cookie")
    if not header:
        return None
    cookies = SimpleCookie()
    try:
        cookies.load(header)
    except CookieError:
        return None
    morsel = cookies.get(name)
    return morsel.value if morsel is not None else None


async def _authenticate(
    websocket: WebSocket,
    *,
    refresh: bool = True,
    touch: bool = True,
) -> Viewer | None:
    settings: Settings = websocket.app.state.settings
    service: SessionService = websocket.app.state.session_service
    session_id = _cookie_value(websocket, settings.session_cookie_name)
    if session_id is None:
        return None
    data = await service.load(session_id)
    if data is None:
        return None
    if refresh:
        try:
            result = await service.refresh(session_id, data)
        except Exception:
            logger.warning("Failed to refresh the websocket session", exc_info=True)
            result = SessionRefresh(data, False)
        if result is None:
            return None
        data = result.data
    async with websocket.app.state.sessionmaker() as session:
        return await resolve_viewer(session, data, settings, touch=touch)


async def _load_state(
    websocket: WebSocket,
    lobby_id: UUID,
    viewer: Viewer,
) -> tuple[LobbyState | None, str | None]:
    async with websocket.app.state.sessionmaker() as session:
        try:
            return await lobby_projection.get_state(session, lobby_id, viewer, websocket.app.state.settings), None
        except LobbyNotFoundError:
            return None, "not_found"
        except NotAMemberError:
            return None, "not_member"
        except LobbyError:
            logger.exception("Failed to load the websocket lobby state")
            return None, "error"


async def _safe_send(websocket: WebSocket, payload: dict[str, object]) -> None:
    try:
        await websocket.send_json(payload)
    except RuntimeError, WebSocketDisconnect:
        logger.debug("Websocket closed before a message could be sent")


async def _safe_close(websocket: WebSocket, code: int) -> None:
    try:
        await websocket.close(code=code)
    except RuntimeError:
        logger.debug("Websocket was already closed")


async def _send_error(websocket: WebSocket, code: str, message: str) -> None:
    await _safe_send(websocket, {"type": "lobby.error", "code": code, "message": message})


def _state_payload(state: LobbyState, reason: str | None = None) -> dict[str, object]:
    payload: dict[str, object] = {"type": "lobby.state", "lobby": state.model_dump(mode="json")}
    if reason is not None:
        payload["reason"] = reason
    return payload


def _viewer_identity(viewer: Viewer) -> str:
    return viewer.identity_key


async def _action_allowed(websocket: WebSocket, viewer: Viewer) -> bool:
    if not websocket.app.state.settings.rate_limit_enabled:
        return True
    result = await websocket.app.state.rate_limiter.hit(
        rate_limit_key("lobby.ws_action", _viewer_identity(viewer)),
        120,
        60,
    )
    return result.allowed


@router.websocket("/ws/lobby/{lobby_uuid}/")
async def lobby_socket(websocket: WebSocket, lobby_uuid: UUID) -> None:
    settings: Settings = websocket.app.state.settings
    origin = websocket.headers.get("origin")
    if origin is not None and origin not in settings.trusted_origins:
        await _safe_close(websocket, CLOSE_FORBIDDEN)
        return

    try:
        viewer = await _authenticate(websocket)
    except Exception:
        logger.exception("Failed to authenticate the websocket")
        await _safe_close(websocket, CLOSE_INTERNAL_ERROR)
        return
    if viewer is None:
        await _safe_close(websocket, CLOSE_UNAUTHORIZED)
        return

    state, error = await _load_state(websocket, lobby_uuid, viewer)
    if state is None:
        await _safe_close(websocket, CLOSE_NOT_FOUND if error == "not_found" else CLOSE_FORBIDDEN)
        return

    await websocket.accept()
    await _safe_send(websocket, _state_payload(state))
    holder: dict[str, object] = {"last_version": state.version, "closing": False, "restarted": False}
    hub = websocket.app.state.hub

    async def on_event(event: LobbyEvent) -> None:
        if holder["closing"]:
            return
        restarted = isinstance(event, LobbyRestarted)
        if restarted:
            if event.lobby_id != lobby_uuid:
                return
        elif event.version <= int(holder["last_version"]):
            return
        try:
            current_viewer = await _authenticate(websocket, refresh=False, touch=False)
        except Exception:
            logger.exception("Failed to revalidate the websocket viewer")
            holder["closing"] = True
            await _safe_close(websocket, CLOSE_INTERNAL_ERROR)
            return
        if current_viewer is None:
            holder["closing"] = True
            await _safe_close(websocket, CLOSE_UNAUTHORIZED)
            return
        if restarted:
            holder["closing"] = True
            holder["restarted"] = True
            await _safe_send(
                websocket,
                {
                    "type": "lobby.restarted",
                    "previous_uuid": str(event.lobby_id),
                    "new_lobby_uuid": str(event.new_lobby_id),
                },
            )
            await _safe_close(websocket, CLOSE_RESTARTED)
            return
        current, reason = await _load_state(websocket, lobby_uuid, current_viewer)
        if current is None:
            holder["closing"] = True
            await _safe_send(websocket, {"type": "lobby.removed", "reason": reason or "not_member"})
            await _safe_close(websocket, CLOSE_FORBIDDEN)
            return
        holder["last_version"] = current.version
        await _safe_send(websocket, _state_payload(current, event.reason))

    await hub.register(lobby_uuid, on_event)
    invalid_frames = 0
    try:
        while True:
            try:
                frame = await websocket.receive()
            except WebSocketDisconnect:
                break
            if frame["type"] == "websocket.disconnect":
                break
            text = frame.get("text")
            if text is None:
                invalid_frames += 1
                if invalid_frames > MAX_INVALID_FRAMES:
                    await _safe_close(websocket, CLOSE_POLICY)
                    break
                await _send_error(websocket, "invalid_action", "Message must be valid JSON")
                continue
            try:
                message = json.loads(text)
            except json.JSONDecodeError:
                invalid_frames += 1
                if invalid_frames > MAX_INVALID_FRAMES:
                    await _safe_close(websocket, CLOSE_POLICY)
                    break
                await _send_error(websocket, "invalid_action", "Message must be valid JSON")
                continue

            try:
                refreshed = await _authenticate(websocket)
            except Exception:
                logger.exception("Failed to revalidate the websocket viewer")
                await _safe_close(websocket, CLOSE_INTERNAL_ERROR)
                break
            if refreshed is None:
                await _safe_close(websocket, CLOSE_UNAUTHORIZED)
                break
            viewer = refreshed

            if not isinstance(message, dict):
                invalid_frames += 1
                if invalid_frames > MAX_INVALID_FRAMES:
                    await _safe_close(websocket, CLOSE_POLICY)
                    break
                await _send_error(websocket, "invalid_action", "Message must be a JSON object")
                continue
            action = message.get("action")
            if not isinstance(action, str):
                invalid_frames += 1
                if invalid_frames > MAX_INVALID_FRAMES:
                    await _safe_close(websocket, CLOSE_POLICY)
                    break
                await _send_error(websocket, "invalid_action", "action must be a string")
                continue

            action_name = lobby_actions.resolve_action(action)
            if action == "state.get" or action_name is not None:
                invalid_frames = 0
            if action != "leave" and not await _action_allowed(websocket, viewer):
                await _send_error(
                    websocket,
                    "rate_limited",
                    "Too many actions. Try again shortly.",
                )
                continue

            if action == "state.get":
                current, reason = await _load_state(websocket, lobby_uuid, viewer)
                if current is None:
                    await _send_error(websocket, reason or "not_found", "The room is no longer available.")
                    continue
                holder["last_version"] = current.version
                await _safe_send(websocket, _state_payload(current))
                continue

            if action_name is None:
                await _send_error(websocket, "invalid_action", f"Unknown lobby action: {action!r}")
                continue

            effect = lobby_actions.effect_for(action_name)
            if effect is lobby_actions.ActionEffect.LEAVE:
                holder["closing"] = True
            try:
                async with websocket.app.state.sessionmaker() as session:
                    intent = await lobby_intents.execute_action(
                        session,
                        hub.publish,
                        lobby_uuid,
                        viewer,
                        action_name,
                        message,
                        settings,
                    )
            except LobbyError as exc:
                if effect is lobby_actions.ActionEffect.LEAVE:
                    holder["closing"] = False
                _, code = error_details(exc)
                await _send_error(websocket, code, str(exc))
                continue
            except Exception:
                if effect is lobby_actions.ActionEffect.LEAVE:
                    holder["closing"] = False
                logger.exception("Unexpected lobby websocket action failure")
                await _send_error(websocket, "server_error", "The action could not be completed.")
                continue

            result = intent.result
            if lobby_actions.should_prefetch(result.lobby, action_name):
                websocket.app.state.prefetch_finalists(result.lobby.id)

            if result.effect is lobby_actions.ActionEffect.LEAVE:
                holder["closing"] = True
                await _safe_send(websocket, {"type": "lobby.left"})
                await _safe_close(websocket, CLOSE_LEFT)
                break

            if result.effect is lobby_actions.ActionEffect.RESTART:
                if not holder["restarted"]:
                    holder["closing"] = True
                    holder["restarted"] = True
                    await _safe_send(
                        websocket,
                        {
                            "type": "lobby.restarted",
                            "previous_uuid": str(lobby_uuid),
                            "new_lobby_uuid": str(result.lobby.id),
                        },
                    )
                    await _safe_close(websocket, CLOSE_RESTARTED)
                break

            current = intent.state
            if current is None:
                holder["closing"] = True
                await _safe_send(websocket, {"type": "lobby.removed", "reason": "not_member"})
                await _safe_close(websocket, CLOSE_FORBIDDEN)
                break
            if not result.changed or current.version > int(holder["last_version"]):
                holder["last_version"] = max(int(holder["last_version"]), current.version)
                await _safe_send(websocket, _state_payload(current))
    finally:
        await hub.unregister(lobby_uuid, on_event)
