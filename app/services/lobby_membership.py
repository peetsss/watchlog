from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import rules
from app.domain.lobby.exceptions import NotJoinableError
from app.services import group_access
from app.services.identity import Viewer
from app.services.lobby_lock import LockedLobby
from app.services.lobby_store import SaveOutcome, add_participant, find_participant
from app.services.recommendations import PoolConfig, PoolOptions, coerce_pool_config


async def join_lobby(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    *,
    pool_config: PoolConfig | None = None,
    embedding_model: str | None = None,
    embedding_model_digest: str | None = None,
    pool_options: PoolOptions | None = None,
) -> SaveOutcome:
    locked = await LockedLobby.open(db, lobby_id, viewer)
    lobby = locked.lobby
    current_participants = locked.participants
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

    config = coerce_pool_config(
        pool_config,
        embedding_model=embedding_model,
        embedding_model_digest=embedding_model_digest,
        pool_options=pool_options,
    )
    return await add_participant(db, lobby, viewer, pool_config=config)
