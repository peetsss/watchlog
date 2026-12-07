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
from app.services.lobby_unit import LobbyUnit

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
    unit = LobbyUnit(db)
    try:
        lobby = await lobby_service.create_lobby(db, host, group=group, commit=False)
        await unit.flush_changes()
        state = await lobby_projection.get_state(db, lobby.id, host, settings)
        await unit.commit_and_publish()
        return state
    except Exception:
        await unit.rollback()
        raise


async def join_lobby(
    db: AsyncSession,
    publisher: Publisher,
    lobby_id: UUID,
    viewer: Viewer,
    settings: Settings,
) -> LobbyState:
    unit = LobbyUnit(db, publisher)
    try:
        lobby = await lobby_service.join_lobby(db, lobby_id, viewer)
        await unit.flush_changes()
        state = await lobby_projection.get_state(db, lobby.id, viewer, settings)
        await unit.commit_and_publish()
        return state
    except Exception:
        await unit.rollback()
        raise


async def execute_action(
    db: AsyncSession,
    publisher: Publisher,
    lobby_id: UUID,
    viewer: Viewer,
    action: str,
    payload: Mapping[str, object],
    settings: Settings,
) -> ActionIntent:
    unit = LobbyUnit(db, publisher)
    try:
        result = await lobby_actions.perform_action(db, lobby_id, viewer, action, payload)
        if result.effect is lobby_actions.ActionEffect.LEAVE:
            await unit.commit_and_publish()
            return ActionIntent(result=result, state=None)
        await unit.flush_changes()
        state = await lobby_projection.get_state(db, result.lobby.id, viewer, settings)
        await unit.commit_and_publish()
        return ActionIntent(result=result, state=state)
    except Exception:
        await unit.rollback()
        raise
