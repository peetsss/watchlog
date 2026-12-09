from collections.abc import Callable, Mapping
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.group import Group
from app.schemas.lobby import LobbyState
from app.services import lobby_actions, lobby_events, lobby_membership, lobby_projection
from app.services.identity import Viewer
from app.services.lobby_lifecycle import create_lobby as create_lobby_service
from app.services.lobby_unit import LobbyUnit

Publisher = lobby_events.Publisher


@dataclass(frozen=True)
class StateOutcome:
    state: LobbyState
    changed: bool


@dataclass(frozen=True)
class LeftOutcome:
    pass


@dataclass(frozen=True)
class RestartedOutcome:
    previous_lobby_id: UUID
    new_lobby_id: UUID
    state: LobbyState


LobbyOutcome = StateOutcome | LeftOutcome | RestartedOutcome


async def create_lobby(
    db: AsyncSession,
    host: Viewer,
    settings: Settings,
    *,
    group: Group | None = None,
    publisher: Publisher,
) -> LobbyState:
    unit = LobbyUnit(db, publisher)
    async with unit.transaction():
        lobby = await create_lobby_service(db, host, group=group)
        await unit.flush_changes()
        return await lobby_projection.get_state(db, lobby.id, host, settings)


async def join_lobby(
    db: AsyncSession,
    publisher: Publisher,
    lobby_id: UUID,
    viewer: Viewer,
    settings: Settings,
) -> LobbyState:
    unit = LobbyUnit(db, publisher)
    async with unit.transaction():
        outcome = await lobby_membership.join_lobby(db, lobby_id, viewer)
        unit.record(outcome)
        await unit.flush_changes()
        return await lobby_projection.get_state(db, outcome.lobby.id, viewer, settings)


async def execute_action(
    db: AsyncSession,
    publisher: Publisher,
    lobby_id: UUID,
    viewer: Viewer,
    action: str,
    payload: Mapping[str, object],
    settings: Settings,
    prefetch: Callable[[UUID], None] | None = None,
) -> LobbyOutcome:
    command = lobby_actions.command_for(action)
    effect = command.spec.effect
    unit = LobbyUnit(db, publisher, prefetch=prefetch)
    async with unit.transaction():
        outcome = await lobby_actions.perform_command(command, db, lobby_id, viewer, payload)
        unit.record(outcome)
        if lobby_actions.should_prefetch(outcome.lobby, action):
            unit.record_prefetch(outcome.lobby.id)
        if effect is lobby_actions.ActionEffect.LEAVE:
            return LeftOutcome()
        await unit.flush_changes()
        state = await lobby_projection.get_state(db, outcome.lobby.id, viewer, settings)
        if effect is lobby_actions.ActionEffect.RESTART:
            return RestartedOutcome(
                previous_lobby_id=lobby_id,
                new_lobby_id=outcome.lobby.id,
                state=state,
            )
        return StateOutcome(state=state, changed=outcome.changed)
