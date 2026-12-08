from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby.exceptions import NotJoinableError
from app.models.lobby import Lobby, LobbyParticipant
from app.services import group_access
from app.services.identity import Viewer
from app.services.lobby_store import get_lobby
from app.services.lobby_store import participants as load_participants
from app.services.viewer_session import lock_active_guest


async def lock_guest(db: AsyncSession, viewer: Viewer) -> None:
    if viewer.guest_id is not None and await lock_active_guest(db, viewer.guest_id) is None:
        raise NotJoinableError("This guest session is no longer active.")


@dataclass(frozen=True)
class LockedLobby:
    lobby: Lobby
    participants: list[LobbyParticipant]

    @classmethod
    async def open(
        cls,
        db: AsyncSession,
        lobby_id: UUID,
        viewer: Viewer,
        *,
        lock_group: bool = True,
    ) -> LockedLobby:
        await lock_guest(db, viewer)
        if lock_group:
            group_id = await db.scalar(select(Lobby.group_id).where(Lobby.id == lobby_id))
            if group_id is not None:
                await group_access.lock(db, group_id)
        lobby = await get_lobby(db, lobby_id, lock=True)
        return cls(lobby=lobby, participants=await load_participants(db, lobby.id))
