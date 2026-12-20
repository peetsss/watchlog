from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.domain.lobby import actions as action_specs
from app.domain.lobby import rules
from app.domain.lobby import taste as taste_rules
from app.domain.lobby.exceptions import (
    AlreadyActiveLobbyError,
    LobbyNotFoundError,
    NotAMemberError,
    NotJoinableError,
)
from app.domain.lobby.taste import TasteSwitchError
from app.models.group import Group, GroupMembership
from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyParticipant
from app.models.user import User
from app.realtime.events import LobbyRestarted
from app.services import group_access
from app.services.identity import Viewer
from app.services.lobby_lock import LockedLobby
from app.services.lobby_pipeline import require_host, require_status
from app.services.lobby_pool import select_normal_pool
from app.services.lobby_store import SaveOutcome, get_lobby, participants
from app.services.recommendations import PoolConfig, PoolOptions, coerce_pool_config
from app.services.viewer_session import guest_is_active, lock_active_guest


def resolve_taste_switches(
    lobby_type: str,
    use_group_taste: bool | None,
    use_member_taste: bool | None,
) -> tuple[bool, bool]:
    try:
        return taste_rules.resolve_taste_switches(lobby_type, use_group_taste, use_member_taste)
    except TasteSwitchError as exc:
        raise AppError(str(exc), code="invalid_request", status_code=422) from exc


async def _create_lobby_locked(
    db: AsyncSession,
    host: Viewer,
    group: Group | None,
    participants_override: tuple[Viewer, ...] | None,
    *,
    pool_config: PoolConfig,
    use_group_taste: bool | None,
    use_member_taste: bool | None,
) -> Lobby:
    lobby_type = rules.GROUP_LOBBY if group is not None else rules.OPEN_LOBBY
    resolved_group_taste, resolved_member_taste = resolve_taste_switches(
        lobby_type,
        use_group_taste,
        use_member_taste,
    )
    if participants_override is not None:
        candidate_viewers = list(participants_override)
    elif group is not None:
        users = list(
            await db.scalars(
                select(User)
                .join(GroupMembership, GroupMembership.user_id == User.id)
                .where(GroupMembership.group_id == group.id, User.is_active.is_(True))
                .order_by(User.username)
            )
        )
        candidate_viewers = [Viewer.for_user(user) for user in users]
    else:
        candidate_viewers = [host]

    viewers: list[Viewer] = []
    seen: set[str] = set()
    for viewer in candidate_viewers:
        if viewer.identity_key in seen:
            continue
        viewers.append(viewer)
        seen.add(viewer.identity_key)

    selection = await select_normal_pool(
        db,
        group_id=group.id if group is not None else None,
        seated_member_ids=(
            sorted({viewer.user_id for viewer in viewers if viewer.user_id is not None}) if group is None else ()
        ),
        pool_config=pool_config,
        use_group_taste=resolved_group_taste,
        use_member_taste=resolved_member_taste,
    )
    lobby = Lobby(
        type=lobby_type,
        group_id=group.id if group is not None else None,
        status=rules.READY,
        pool_strategy=selection.strategy,
        use_group_taste=resolved_group_taste,
        use_member_taste=resolved_member_taste,
        pool=selection.movie_ids,
        pool_index=0,
        finalists=[],
        revealed=False,
        picks_revealed=False,
        version=0,
    )
    try:
        async with db.begin_nested():
            db.add(lobby)
            await db.flush()
    except IntegrityError as exc:
        if group is not None:
            raise AlreadyActiveLobbyError("This group already has an active room.") from exc
        raise

    lobby_participants: list[LobbyParticipant] = []
    for viewer in viewers:
        participant = LobbyParticipant(
            lobby_id=lobby.id,
            user_id=viewer.user_id,
            guest_id=viewer.guest_id,
            display_name=viewer.display_name,
        )
        db.add(participant)
        lobby_participants.append(participant)
    await db.flush()

    host_participant_row = next(
        (
            participant
            for participant in lobby_participants
            if (host.user_id is not None and participant.user_id == host.user_id)
            or (host.guest_id is not None and participant.guest_id == host.guest_id)
        ),
        None,
    )
    if host_participant_row is None:
        raise NotAMemberError("You are not a participant in this room.")
    lobby.host_participant_id = host_participant_row.id
    await db.flush()
    return lobby


async def create_lobby(
    db: AsyncSession,
    host: Viewer,
    group: Group | None = None,
    participants_override: tuple[Viewer, ...] | None = None,
    *,
    pool_config: PoolConfig | None = None,
    embedding_model: str | None = None,
    embedding_model_digest: str | None = None,
    pool_options: PoolOptions | None = None,
    use_group_taste: bool | None = None,
    use_member_taste: bool | None = None,
) -> Lobby:
    guest_ids = set()
    if host.guest_id is not None:
        guest_ids.add(host.guest_id)
    if participants_override is not None:
        guest_ids.update(viewer.guest_id for viewer in participants_override if viewer.guest_id is not None)
    for guest_id in sorted(guest_ids, key=str):
        if await lock_active_guest(db, guest_id) is None:
            raise NotJoinableError("This guest session is no longer active.")

    host_user = host.user
    if group is not None:
        if host_user is None:
            raise NotAMemberError("Guests cannot create group rooms.")
        await group_access.lock(db, group.id)
        if not await group_access.is_member(db, group.id, host_user.id):
            raise NotAMemberError("You are not a member of this group.")
        active = await db.scalar(
            select(Lobby.id).where(
                Lobby.group_id == group.id,
                Lobby.status.in_(list(rules.ACTIVE_STATUSES)),
            )
        )
        if active is not None:
            raise AlreadyActiveLobbyError("This group already has an active room.")

    config = coerce_pool_config(
        pool_config,
        embedding_model=embedding_model,
        embedding_model_digest=embedding_model_digest,
        pool_options=pool_options,
    )
    return await _create_lobby_locked(
        db,
        host,
        group,
        participants_override,
        pool_config=config,
        use_group_taste=use_group_taste,
        use_member_taste=use_member_taste,
    )


def _require_restartable(
    lobby: Lobby,
    participants: list[LobbyParticipant],
    viewer: Viewer,
) -> None:
    require_host(participants, lobby, viewer)
    require_status(lobby, *action_specs.RESTART.statuses)


async def restart_lobby(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    *,
    pool_config: PoolConfig | None = None,
    embedding_model: str | None = None,
    embedding_model_digest: str | None = None,
    pool_options: PoolOptions | None = None,
) -> SaveOutcome:
    lobby = await get_lobby(db, lobby_id)
    snapshot = await participants(db, lobby_id)
    _require_restartable(lobby, snapshot, viewer)
    seated_guest_ids = (
        tuple(participant.guest_id for participant in snapshot if participant.guest_id is not None)
        if lobby.group_id is None
        else ()
    )
    locked = await LockedLobby.open(db, lobby_id, viewer, guest_ids=seated_guest_ids)
    lobby = locked.lobby
    current_participants = locked.participants
    _require_restartable(lobby, current_participants, viewer)
    config = coerce_pool_config(
        pool_config,
        embedding_model=embedding_model,
        embedding_model_digest=embedding_model_digest,
        pool_options=pool_options,
    )
    if lobby.group_id is not None:
        group = await db.get(Group, lobby.group_id)
        if group is None:
            raise LobbyNotFoundError("This room is no longer available.")
        host_user = viewer.user
        if host_user is None:
            raise NotAMemberError("Guests cannot create group rooms.")
        if not await group_access.is_member(db, lobby.group_id, host_user.id):
            raise NotAMemberError("You are not a member of this group.")
        active = await db.scalar(
            select(Lobby.id).where(
                Lobby.group_id == lobby.group_id,
                Lobby.status.in_(list(rules.ACTIVE_STATUSES)),
            )
        )
        if active is not None:
            raise AlreadyActiveLobbyError("This group already has an active room.")
        new_lobby = await _create_lobby_locked(
            db,
            viewer,
            group,
            None,
            pool_config=config,
            use_group_taste=lobby.use_group_taste,
            use_member_taste=lobby.use_member_taste,
        )
    else:
        user_ids = {participant.user_id for participant in current_participants if participant.user_id is not None}
        guest_ids = {participant.guest_id for participant in current_participants if participant.guest_id is not None}
        users = (
            {
                user.id: user
                for user in await db.scalars(select(User).where(User.id.in_(user_ids), User.is_active.is_(True)))
            }
            if user_ids
            else {}
        )
        guests = (
            {guest.id: guest for guest in await db.scalars(select(Guest).where(Guest.id.in_(guest_ids)))}
            if guest_ids
            else {}
        )
        viewers: list[Viewer] = []
        for participant in current_participants:
            if participant.user_id is not None and participant.user_id in users:
                viewers.append(Viewer.for_user(users[participant.user_id]))
            elif participant.guest_id is not None:
                guest = guests.get(participant.guest_id)
                if guest is not None and guest_is_active(guest):
                    viewers.append(Viewer.for_guest(guest))
        new_lobby = await _create_lobby_locked(
            db,
            viewer,
            None,
            tuple(viewers),
            pool_config=config,
            use_group_taste=False,
            use_member_taste=lobby.use_member_taste,
        )
    return SaveOutcome(
        lobby=new_lobby,
        changed=True,
        event=LobbyRestarted(lobby.id, new_lobby.id),
    )
