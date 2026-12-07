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
from app.services.lobby_unit import LobbyUnit

Publisher = lobby_events.Publisher


@dataclass(frozen=True)
class StateOutcome:
    state: LobbyState
    changed: bool
    prefetch_lobby_id: UUID | None = None


@dataclass(frozen=True)
class LeftOutcome:
    pass


@dataclass(frozen=True)
class RestartedOutcome:
    previous_lobby_id: UUID
    new_lobby_id: UUID
    state: LobbyState
    prefetch_lobby_id: UUID | None = None


LobbyOutcome = StateOutcome | LeftOutcome | RestartedOutcome


async def create_lobby(
    db: AsyncSession,
    host: Viewer,
    settings: Settings,
    *,
    group: Group | None = None,
) -> LobbyState:
    unit = LobbyUnit(db)
    try:
        lobby = await lobby_service.create_lobby(db, host, group=group)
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
) -> LobbyOutcome:
    unit = LobbyUnit(db, publisher)
    try:
        result = await lobby_actions.perform_action(db, lobby_id, viewer, action, payload)
        prefetch_lobby_id = result.lobby.id if lobby_actions.should_prefetch(result.lobby, action) else None
        if result.effect is lobby_actions.ActionEffect.LEAVE:
            await unit.commit_and_publish()
            return LeftOutcome()
        await unit.flush_changes()
        state = await lobby_projection.get_state(db, result.lobby.id, viewer, settings)
        await unit.commit_and_publish()
        if result.effect is lobby_actions.ActionEffect.RESTART:
            return RestartedOutcome(
                previous_lobby_id=lobby_id,
                new_lobby_id=result.lobby.id,
                state=state,
                prefetch_lobby_id=prefetch_lobby_id,
            )
        return StateOutcome(state=state, changed=result.changed, prefetch_lobby_id=prefetch_lobby_id)
    except Exception:
        await unit.rollback()
        raise
