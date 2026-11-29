from collections.abc import Mapping
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.group import Group
from app.schemas.lobby import LobbyState
from app.services import lobby as lobby_service
from app.services import lobby_actions, lobby_events, lobby_projection
from app.services.identity import Viewer
from app.services.lobby_actions import ActionResult

Publisher = lobby_events.Publisher


@dataclass(frozen=True)
class ActionIntent:
    result: ActionResult
    state: LobbyState | None


async def create_lobby(
    db: AsyncSession,
    host: Viewer,
    settings: Settings,
    *,
    group: Group | None = None,
) -> LobbyState:
    lobby = await lobby_service.create_lobby(db, host, group=group)
    return await lobby_projection.get_state(db, lobby.id, host, settings)


async def join_lobby(
    db: AsyncSession,
    publisher: Publisher,
    lobby_id: UUID,
    viewer: Viewer,
    settings: Settings,
) -> LobbyState:
    lobby_events.bind_publisher(db, publisher)
    lobby_events.defer_commits(db)
    lobby = await lobby_service.join_lobby(db, lobby_id, viewer)
    state_lobby_id = lobby.id
    await db.commit()
    state = await lobby_projection.get_state(db, state_lobby_id, viewer, settings)
    await lobby_events.flush_pending_events(db)
    return state


async def execute_action(
    db: AsyncSession,
    publisher: Publisher,
    lobby_id: UUID,
    viewer: Viewer,
    action: str,
    payload: Mapping[str, object],
    settings: Settings,
) -> ActionIntent:
    lobby_events.bind_publisher(db, publisher)
    lobby_events.defer_commits(db)
    result = await lobby_actions.perform_action(db, lobby_id, viewer, action, payload)
    state_lobby_id = result.lobby.id
    await db.commit()
    if result.effect is lobby_actions.ActionEffect.LEAVE:
        await lobby_events.flush_pending_events(db)
        return ActionIntent(result=result, state=None)
    await db.refresh(result.lobby)
    state = await lobby_projection.get_state(db, state_lobby_id, viewer, settings)
    await lobby_events.flush_pending_events(db)
    return ActionIntent(result=result, state=state)
