from collections.abc import Awaitable, Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import actions as action_specs
from app.domain.lobby import engine
from app.domain.lobby.exceptions import InvalidStateError, NotAMemberError, NotHostError
from app.models.lobby import Lobby, LobbyParticipant
from app.services.identity import Viewer
from app.services.lobby_lock import LockedLobby
from app.services.lobby_store import (
    SaveOutcome,
    host_participant,
    load_game,
    participant_for_viewer,
    remove_participants,
    save_game,
)
from app.services.recommendations import PoolConfig, PoolOptions, coerce_pool_config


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
    locked = await LockedLobby.open(db, lobby_id, viewer, lock_group=lock_group)
    lobby = locked.lobby
    current_participants = locked.participants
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
    pool_config: PoolConfig | None = None,
    embedding_model: str | None = None,
    embedding_model_digest: str | None = None,
    pool_options: PoolOptions | None = None,
) -> SaveOutcome:
    locked = await LockedLobby.open(db, lobby_id, viewer)
    lobby = locked.lobby
    current_participants = locked.participants
    participant = participant_for_viewer(current_participants, viewer)
    if participant.id == lobby.host_participant_id:
        raise NotAMemberError("The host cannot leave the room.")
    require_status(lobby, *spec.statuses)
    config = coerce_pool_config(
        pool_config,
        embedding_model=embedding_model,
        embedding_model_digest=embedding_model_digest,
        pool_options=pool_options,
    )
    return await remove_participants(db, lobby, {participant.id}, reason, pool_config=config)
