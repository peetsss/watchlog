from collections.abc import Awaitable, Callable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import actions as action_specs
from app.domain.lobby import engine, rules
from app.domain.lobby.exceptions import (
    AlreadyActiveLobbyError,
    InvalidChoiceError,
    InvalidStateError,
    LobbyNotFoundError,
    NotAMemberError,
    NotHostError,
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
from app.services.lobby_events import queue_event
from app.services.lobby_pool import select_pool
from app.services.lobby_projection import get_summary
from app.services.lobby_roster import plan_removal
from app.services.lobby_store import (
    add_participant,
    find_participant,
    get_lobby,
    host_participant,
    load_game,
    participant_for_viewer,
    participants,
    remove_participants,
    save_game,
)
from app.services.viewer_session import guest_is_active, lock_active_guest


async def _get_lobby(db: AsyncSession, lobby_id: UUID, *, lock: bool = False) -> Lobby:
    return await get_lobby(db, lobby_id, lock=lock)


def _require_host(participants: list[LobbyParticipant], lobby: Lobby, viewer: Viewer) -> LobbyParticipant:
    host = host_participant(participants, lobby)
    participant = participant_for_viewer(participants, viewer)
    if host is None or host.id != participant.id:
        raise NotHostError("Only the host can do that.")
    return host


def _require_status(lobby: Lobby, *statuses: str) -> None:
    if lobby.status not in statuses:
        raise InvalidStateError("That action is not available right now.")


async def _lock_guest(db: AsyncSession, viewer: Viewer) -> None:
    if viewer.guest_id is not None and await lock_active_guest(db, viewer.guest_id) is None:
        raise NotJoinableError("This guest session is no longer active.")


async def _perform_action(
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
) -> Lobby:
    await _lock_guest(db, viewer)
    if lock_group:
        group_id = await db.scalar(select(Lobby.group_id).where(Lobby.id == lobby_id))
        if group_id is not None:
            # Group -> Lobby is the canonical order: a concurrent group leave locks
            # the group before the active lobbies and then waits for the lobby.
            await group_access.lock(db, group_id)
    lobby = await _get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    participant = participant_for_viewer(current_participants, viewer)
    if lobby.status in spec.noop_statuses:
        return lobby
    if spec.require_host:
        _require_host(current_participants, lobby, viewer)
    _require_status(lobby, *spec.statuses)
    if precondition is not None:
        precondition(lobby, participant)
    if prepare is not None:
        current_participants = await prepare(db, lobby, current_participants)
    before = await load_game(db, lobby, current_participants)
    after = apply(before, participant)
    if after is None:
        return lobby
    return await save_game(db, lobby, current_participants, before, after, reason=reason)


async def _perform_removal(
    db: AsyncSession,
    lobby_id: UUID,
    viewer: Viewer,
    *,
    spec: action_specs.LobbyActionSpec,
    reason: str,
) -> Lobby:
    await _lock_guest(db, viewer)
    lobby = await _get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    participant = participant_for_viewer(current_participants, viewer)
    if participant.id == lobby.host_participant_id:
        raise NotAMemberError("The host cannot leave the room.")
    _require_status(lobby, *spec.statuses)
    return await remove_participants(db, lobby, {participant.id}, reason)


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


async def leave_lobby(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    return await _perform_removal(
        db,
        lobby_id,
        viewer,
        spec=action_specs.LEAVE,
        reason="leave",
    )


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


async def mark_ready(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    return await _perform_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.READY,
        apply=lambda game, participant: engine.mark_ready(game, str(participant.id)),
        reason="ready",
    )


async def unready(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    return await _perform_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.UNREADY,
        apply=lambda game, participant: engine.unready(game, str(participant.id)),
        reason="unready",
    )


async def _prepare_start(
    db: AsyncSession,
    lobby: Lobby,
    current_participants: list[LobbyParticipant],
) -> list[LobbyParticipant]:
    host = host_participant(current_participants, lobby)
    if host is None:
        raise NotHostError("Only the host can do that.")
    before = await load_game(db, lobby, current_participants)
    participating = before.ready | {str(host.id)}
    participating_ids = {UUID(participant_id) for participant_id in participating}
    for participant in current_participants:
        if participant.id not in participating_ids:
            await db.delete(participant)
    await db.flush()
    return await participants(db, lobby.id)


async def start_lobby(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    return await _perform_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.START,
        prepare=_prepare_start,
        apply=lambda game, participant: engine.start(game, game.ready | {str(participant.id)}),
        reason="start",
    )


async def vote(db: AsyncSession, lobby_id: UUID, viewer: Viewer, movie_id: int, choice: str) -> Lobby:
    if choice not in rules.VOTE_CHOICES:
        raise InvalidChoiceError("That vote is not valid.")

    def precondition(lobby: Lobby, _: LobbyParticipant) -> None:
        if lobby.revealed:
            raise InvalidStateError("This movie has already been revealed.")

    def apply(game: engine.Game, participant: LobbyParticipant) -> engine.Game | None:
        if game.current is None:
            return engine.reconcile(game)
        if movie_id != game.current:
            return None
        return engine.vote(game, str(participant.id), movie_id, choice)

    return await _perform_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.VOTE,
        apply=apply,
        reason="vote",
        precondition=precondition,
    )


async def next_round(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    def require_revealed(lobby: Lobby, _: LobbyParticipant) -> None:
        if not lobby.revealed:
            raise InvalidStateError("This movie has not been revealed yet.")

    return await _perform_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.NEXT_ROUND,
        apply=lambda game, _: engine.next_round(game),
        reason="next_round",
        precondition=require_revealed,
    )


async def pick(db: AsyncSession, lobby_id: UUID, viewer: Viewer, movie_id: int) -> Lobby:
    def precondition(lobby: Lobby, _: LobbyParticipant) -> None:
        if lobby.picks_revealed:
            raise InvalidStateError("The final picks have already been revealed.")

    def apply(game: engine.Game, participant: LobbyParticipant) -> engine.Game:
        if movie_id not in game.candidates:
            raise InvalidChoiceError("That movie is not a finalist.")
        return engine.pick(game, str(participant.id), movie_id)

    return await _perform_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.PICK,
        apply=apply,
        reason="pick",
        precondition=precondition,
    )


async def advance(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    def require_hidden(lobby: Lobby, _: LobbyParticipant) -> None:
        if lobby.revealed:
            raise InvalidStateError("This movie has already been revealed.")

    return await _perform_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.ADVANCE,
        apply=lambda game, _: engine.reconcile(game) if game.current is None else engine.advance(game),
        reason="advance",
        precondition=require_hidden,
    )


async def finalize_lobby(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    def require_host_before_reveal(lobby: Lobby, participant: LobbyParticipant) -> None:
        if not lobby.picks_revealed and participant.id != lobby.host_participant_id:
            raise NotHostError("Only the host can finalize before every pick is in.")

    return await _perform_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.FINALIZE,
        apply=lambda game, _: engine.finalize(game),
        reason="finalize",
        precondition=require_host_before_reveal,
        lock_group=True,
    )


async def end_lobby(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    return await _perform_action(
        db,
        lobby_id,
        viewer,
        spec=action_specs.END,
        apply=lambda game, _: engine.end(game),
        reason="end",
    )


async def restart_lobby(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    lobby = await _get_lobby(db, lobby_id)
    if lobby.status != rules.FINISHED:
        raise InvalidStateError("That action is not available right now.")
    snapshot = await participants(db, lobby_id)
    _require_host(snapshot, lobby, viewer)
    _require_status(lobby, *action_specs.RESTART.statuses)
    await _lock_guest(db, viewer)
    for guest_id in sorted({row.guest_id for row in snapshot if row.guest_id is not None}, key=str):
        await lock_active_guest(db, guest_id)
    if lobby.group_id is not None:
        await group_access.lock(db, lobby.group_id)
    lobby = await _get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    _require_host(current_participants, lobby, viewer)
    _require_status(lobby, rules.FINISHED)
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
