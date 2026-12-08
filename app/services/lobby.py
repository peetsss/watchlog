from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import actions as action_specs
from app.domain.lobby import rules
from app.domain.lobby.exceptions import (
    AlreadyActiveLobbyError,
    InvalidStateError,
    LobbyNotFoundError,
    NotAMemberError,
    NotJoinableError,
)
from app.models.group import Group, GroupMembership
from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyParticipant
from app.models.user import User
from app.realtime.events import LobbyChanged, LobbyRestarted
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
from app.services.lobby_pipeline import lock_guest, require_host, require_status
from app.services.lobby_pool import select_pool
from app.services.lobby_projection import get_summary
from app.services.lobby_roster import plan_removal
from app.services.lobby_store import (
    add_participant,
    find_participant,
    get_lobby,
    participants,
    remove_participants,
)
from app.services.viewer_session import guest_is_active, lock_active_guest


async def _get_lobby(db: AsyncSession, lobby_id: UUID, *, lock: bool = False) -> Lobby:
    return await get_lobby(db, lobby_id, lock=lock)


async def create_lobby(
    db: AsyncSession,
    host: Viewer,
    group: Group | None = None,
    participants_override: tuple[Viewer, ...] | None = None,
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

    lobby_type = rules.GROUP_LOBBY if group is not None else rules.OPEN_LOBBY
    movie_ids = await select_pool(db, group=group)
    lobby = Lobby(
        type=lobby_type,
        group_id=group.id if group is not None else None,
        status=rules.READY,
        pool=movie_ids,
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


async def restart_lobby(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    lobby = await _get_lobby(db, lobby_id)
    if lobby.status != rules.FINISHED:
        raise InvalidStateError("That action is not available right now.")
    snapshot = await participants(db, lobby_id)
    require_host(snapshot, lobby, viewer)
    require_status(lobby, *action_specs.RESTART.statuses)
    await lock_guest(db, viewer)
    for guest_id in sorted({row.guest_id for row in snapshot if row.guest_id is not None}, key=str):
        await lock_active_guest(db, guest_id)
    if lobby.group_id is not None:
        await group_access.lock(db, lobby.group_id)
    lobby = await _get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    require_host(current_participants, lobby, viewer)
    require_status(lobby, rules.FINISHED)
    if lobby.group_id is not None:
        group = await db.get(Group, lobby.group_id)
        if group is None:
            raise LobbyNotFoundError("This room is no longer available.")
        new_lobby = await create_lobby(db, viewer, group=group)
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
        new_lobby = await create_lobby(db, viewer, participants_override=tuple(viewers))
    queue_event(db, LobbyRestarted(lobby.id, new_lobby.id))
    return new_lobby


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
