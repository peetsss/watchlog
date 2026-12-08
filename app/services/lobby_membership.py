from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import rules
from app.domain.lobby.exceptions import LobbyNotFoundError, NotJoinableError
from app.models.lobby import Lobby
from app.services import group_access
from app.services.identity import Viewer
from app.services.lobby_store import (
    SaveOutcome,
    add_participant,
    find_participant,
    get_lobby,
    participants,
)
from app.services.viewer_session import lock_active_guest


async def join_lobby(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> SaveOutcome:
    if viewer.guest_id is not None and await lock_active_guest(db, viewer.guest_id) is None:
        raise NotJoinableError("This guest session is no longer active.")
    row = (await db.execute(select(Lobby.type, Lobby.group_id).where(Lobby.id == lobby_id))).one_or_none()
    if row is None:
        raise LobbyNotFoundError("This room is no longer available.")
    lobby_type, group_id = row
    if lobby_type == rules.GROUP_LOBBY and group_id is not None:
        await group_access.lock(db, group_id)
    lobby = await get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    if find_participant(current_participants, viewer) is not None:
        return SaveOutcome(lobby=lobby, changed=False)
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
