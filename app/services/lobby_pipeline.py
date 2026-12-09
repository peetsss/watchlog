from collections.abc import Awaitable, Callable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import actions as action_specs
from app.domain.lobby import engine
from app.domain.lobby.exceptions import (
    InvalidStateError,
    NotAMemberError,
    NotHostError,
    NotJoinableError,
)
from app.models.lobby import Lobby, LobbyParticipant
from app.services import group_access
from app.services.identity import Viewer
from app.services.lobby_store import (
    SaveOutcome,
    get_lobby,
    host_participant,
    load_game,
    participant_for_viewer,
    participants,
    remove_participants,
    save_game,
)
from app.services.viewer_session import lock_active_guest


async def lock_guest(db: AsyncSession, viewer: Viewer) -> None:
    if viewer.guest_id is not None and await lock_active_guest(db, viewer.guest_id) is None:
        raise NotJoinableError("This guest session is no longer active.")


def require_host(
    current_participants: list[LobbyParticipant],
    lobby: Lobby,
    viewer: Viewer,
) -> LobbyParticipant:
    host = host_participant(current_participants, lobby)
    participant = participant_for_viewer(current_participants, viewer)
    if host is None or host.id != participant.id:
        raise NotHostError("Only the host can do that.")
    return host


def require_status(lobby: Lobby, *statuses: str) -> None:
    if lobby.status not in statuses:
        raise InvalidStateError("That action is not available right now.")


async def perform_game_action(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    *,
    spec: action_specs.LobbyActionSpec,
    apply: Callable[[engine.Game, LobbyParticipant], engine.Game | None],
    reason: str,
    precondition: Callable[[Lobby, LobbyParticipant], None] | None = None,
    prepare: Callable[
        [AsyncSession, Lobby, list[LobbyParticipant]],
        Awaitable[list[LobbyParticipant]],
    ]
    | None = None,
    lock_group: bool = False,
) -> SaveOutcome:
    await lock_guest(db, viewer)
    if lock_group:
        group_id = await db.scalar(select(Lobby.group_id).where(Lobby.id == lobby_id))
        if group_id is not None:
            await group_access.lock(db, group_id)
    lobby = await get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    participant = participant_for_viewer(current_participants, viewer)
    if lobby.status in spec.noop_statuses:
        return SaveOutcome(lobby=lobby, changed=False)
    if spec.require_host:
        require_host(current_participants, lobby, viewer)
    require_status(lobby, *spec.statuses)
    if precondition is not None:
        precondition(lobby, participant)
    if prepare is not None:
        current_participants = await prepare(db, lobby, current_participants)
    before = await load_game(db, lobby, current_participants)
    after = apply(before, participant)
    if after is None:
        return SaveOutcome(lobby=lobby, changed=False)
    return await save_game(db, lobby, current_participants, before, after, reason=reason)


async def perform_removal(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    *,
    spec: action_specs.LobbyActionSpec,
    reason: str,
) -> SaveOutcome:
    await lock_guest(db, viewer)
    lobby = await get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    participant = participant_for_viewer(current_participants, viewer)
    if participant.id == lobby.host_participant_id:
        raise NotAMemberError("The host cannot leave the room.")
    require_status(lobby, *spec.statuses)
    return await remove_participants(db, lobby, {participant.id}, reason)
