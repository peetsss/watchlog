from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import rules
from app.domain.lobby.exceptions import (
    LobbyNotFoundError,
    NotJoinableError,
)
from app.models.lobby import Lobby, LobbyParticipant
from app.realtime.events import LobbyChanged
from app.schemas.lobby import LobbySummary
from app.services import group_access
from app.services.identity import Viewer
from app.services.lobby_actions import (  # noqa: F401 - public action re-exports
    advance,
    end_lobby,
    finalize_lobby,
    leave_lobby,
    mark_ready,
    next_round,
    pick,
    start_lobby,
    unready,
    vote,
)
from app.services.lobby_events import queue_event
from app.services.lobby_lifecycle import (  # noqa: F401 - public lifecycle re-exports
    create_lobby,
    restart_lobby,
)
from app.services.lobby_projection import get_summary
from app.services.lobby_roster import plan_removal
from app.services.lobby_store import (
    add_participant,
    find_participant,
    get_lobby,
    participants,
    remove_participants,
)
from app.services.viewer_session import lock_active_guest


async def _get_lobby(db: AsyncSession, lobby_id: UUID, *, lock: bool = False) -> Lobby:
    return await get_lobby(db, lobby_id, lock=lock)


async def join_lobby(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    if viewer.guest_id is not None and await lock_active_guest(db, viewer.guest_id) is None:
        raise NotJoinableError("This guest session is no longer active.")
    row = (await db.execute(select(Lobby.type, Lobby.group_id).where(Lobby.id == lobby_id))).one_or_none()
    if row is None:
        raise LobbyNotFoundError("This room is no longer available.")
    lobby_type, group_id = row
    if lobby_type == rules.GROUP_LOBBY and group_id is not None:
        await group_access.lock(db, group_id)
    lobby = await _get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    if find_participant(current_participants, viewer) is not None:
        return lobby
    if lobby.status != rules.READY:
        raise NotJoinableError("The night has already started")
    if lobby.type == rules.GROUP_LOBBY:
        if viewer.user_id is None or lobby.group_id is None:
            raise NotJoinableError("Only group members can join this room")
        if not await group_access.is_member(db, lobby.group_id, viewer.user_id):
            raise NotJoinableError("This room is private to its group")
    if any(
        participant.display_name.casefold() == viewer.display_name.casefold() for participant in current_participants
    ):
        raise NotJoinableError("That display name is taken in this room")

    return await add_participant(db, lobby, viewer)


async def remove_group_member_from_lobbies(db: AsyncSession, group_id: UUID, user_id: int) -> None:
    lobbies = list(
        await db.scalars(
            select(Lobby)
            .where(
                Lobby.group_id == group_id,
                Lobby.status.in_(list(rules.ACTIVE_STATUSES)),
            )
            .order_by(Lobby.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    active_user_ids = await group_access.active_member_ids(db, group_id)
    for lobby in lobbies:
        current_participants = await participants(db, lobby.id)
        participant = next((row for row in current_participants if row.user_id == user_id), None)
        if participant is None:
            continue
        plan = plan_removal(
            lobby,
            current_participants,
            {participant.id},
            lambda row: row.user_id in active_user_ids,
        )
        if plan.delete_lobby:
            queue_event(db, LobbyChanged.deleted(lobby.id, lobby.version))
            await db.delete(lobby)
            continue
        await remove_participants(
            db,
            lobby,
            {participant.id},
            "member_left",
            host_replacement_id=plan.host_replacement_id,
        )


async def get_active_lobby_for_viewer(db: AsyncSession, viewer: Viewer) -> LobbySummary | None:
    participant_identity = (
        LobbyParticipant.user_id == viewer.user_id
        if viewer.user_id is not None
        else LobbyParticipant.guest_id == viewer.guest_id
    )
    lobby = await db.scalar(
        select(Lobby)
        .join(LobbyParticipant, LobbyParticipant.lobby_id == Lobby.id)
        .where(
            participant_identity,
            Lobby.status.in_(list(rules.ACTIVE_STATUSES)),
        )
        .order_by(Lobby.created_at.desc(), Lobby.id.desc())
        .limit(1)
    )
    if lobby is None:
        return None
    return await get_summary(db, lobby)
