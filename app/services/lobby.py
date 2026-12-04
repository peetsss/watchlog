from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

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
from app.services.identity import Viewer
from app.services.lobby_events import (
    LobbyEventPolicy,
    commits_deferred,
    flush_pending_events,
    has_publisher,
    queue_event,
)
from app.services.lobby_pool import resolve_pool
from app.services.lobby_projection import get_summary
from app.services.lobby_store import (
    add_participant,
    find_participant,
    host_participant,
    load_game,
    participant_for_viewer,
    participants,
    remove_participants,
    save_game,
)
from app.services.viewer_session import guest_is_active, lock_active_guest


async def _get_lobby(db: AsyncSession, lobby_id: UUID, *, lock: bool = False) -> Lobby:
    statement = select(Lobby).where(Lobby.id == lobby_id)
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    lobby = await db.scalar(statement)
    if lobby is None:
        raise LobbyNotFoundError("This room is no longer available.")
    return lobby


def _require_host(participants: list[LobbyParticipant], lobby: Lobby, viewer: Viewer) -> LobbyParticipant:
    host = host_participant(participants, lobby)
    participant = participant_for_viewer(participants, viewer)
    if host is None or host.id != participant.id:
        raise NotHostError("Only the host can do that.")
    return host


def _require_status(lobby: Lobby, *statuses: str) -> None:
    if lobby.status not in statuses:
        raise InvalidStateError("That action is not available right now.")


async def create_lobby(
    db: AsyncSession,
    host: Viewer,
    group: Group | None = None,
    participants_override: tuple[Viewer, ...] | None = None,
    *,
    commit: bool = True,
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
        await db.execute(select(Group.id).where(Group.id == group.id).with_for_update())
        membership = await db.scalar(
            select(GroupMembership).where(
                GroupMembership.group_id == group.id,
                GroupMembership.user_id == host_user.id,
            )
        )
        if membership is None:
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
    movie_ids = await resolve_pool(db, group=group)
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
    if commit:
        await db.commit()
        await db.refresh(lobby)
    return lobby


async def join_lobby(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    if viewer.guest_id is not None and await lock_active_guest(db, viewer.guest_id) is None:
        raise NotJoinableError("This guest session is no longer active.")
    row = (await db.execute(select(Lobby.type, Lobby.group_id).where(Lobby.id == lobby_id))).one_or_none()
    if row is None:
        raise LobbyNotFoundError("This room is no longer available.")
    lobby_type, group_id = row
    if lobby_type == rules.GROUP_LOBBY and group_id is not None:
        await db.execute(select(Group.id).where(Group.id == group_id).with_for_update())
    lobby = await _get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    if find_participant(current_participants, viewer) is not None:
        return lobby
    if lobby.status != rules.READY:
        raise NotJoinableError("The night has already started")
    if lobby.type == rules.GROUP_LOBBY:
        if viewer.user_id is None or lobby.group_id is None:
            raise NotJoinableError("Only group members can join this room")
        membership = await db.scalar(
            select(GroupMembership.user_id).where(
                GroupMembership.group_id == lobby.group_id,
                GroupMembership.user_id == viewer.user_id,
            )
        )
        if membership is None:
            raise NotJoinableError("This room is private to its group")
    if any(
        participant.display_name.casefold() == viewer.display_name.casefold() for participant in current_participants
    ):
        raise NotJoinableError("That display name is taken in this room")

    return await add_participant(db, lobby, viewer)


async def leave_lobby(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    lobby = await _get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    participant = participant_for_viewer(current_participants, viewer)
    if participant.id == lobby.host_participant_id:
        raise NotAMemberError("The host cannot leave the room.")
    _require_status(lobby, rules.READY, rules.PLAYING, rules.FINAL_ROUND)
    return await remove_participants(
        db,
        lobby,
        {participant.id},
        "leave",
        policy=LobbyEventPolicy.PUBLISH,
    )


async def remove_group_member_from_lobbies(db: AsyncSession, group_id: UUID, user_id: int) -> list[LobbyChanged]:
    lobbies = list(
        await db.scalars(
            select(Lobby)
            .where(
                Lobby.group_id == group_id,
                Lobby.status.in_(list(rules.ACTIVE_STATUSES)),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    deleted_events: list[LobbyChanged] = []
    active_user_ids = set(
        await db.scalars(
            select(GroupMembership.user_id)
            .join(User, User.id == GroupMembership.user_id)
            .where(GroupMembership.group_id == group_id, User.is_active.is_(True))
        )
    )
    for lobby in lobbies:
        current_participants = await participants(db, lobby.id)
        participant = next((row for row in current_participants if row.user_id == user_id), None)
        if participant is None:
            continue
        replacement_id = None
        if participant.id == lobby.host_participant_id:
            replacement = next(
                (row for row in current_participants if row.id != participant.id and row.user_id in active_user_ids),
                None,
            )
            if replacement is None:
                deleted_events.append(LobbyChanged(lobby.id, lobby.version + 1, "lobby_deleted"))
                await db.delete(lobby)
                continue
            replacement_id = replacement.id
        await remove_participants(
            db,
            lobby,
            {participant.id},
            "member_left",
            host_replacement_id=replacement_id,
        )
    return deleted_events


async def mark_ready(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    lobby = await _get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    participant = participant_for_viewer(current_participants, viewer)
    _require_status(lobby, rules.READY)
    before = await load_game(db, lobby, current_participants)
    after = engine.mark_ready(before, str(participant.id))
    return await save_game(db, lobby, current_participants, before, after, reason="ready")


async def unready(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    lobby = await _get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    participant = participant_for_viewer(current_participants, viewer)
    _require_status(lobby, rules.READY)
    before = await load_game(db, lobby, current_participants)
    after = engine.unready(before, str(participant.id))
    return await save_game(db, lobby, current_participants, before, after, reason="unready")


async def start_lobby(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    lobby = await _get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    host = _require_host(current_participants, lobby, viewer)
    _require_status(lobby, rules.READY)
    before = await load_game(db, lobby, current_participants)
    participating = before.ready | {str(host.id)}
    participating_ids = {UUID(participant_id) for participant_id in participating}
    for participant in current_participants:
        if participant.id not in participating_ids:
            await db.delete(participant)
    await db.flush()
    current_participants = await participants(db, lobby.id)
    after = engine.start(await load_game(db, lobby, current_participants), participating)
    return await save_game(db, lobby, current_participants, before, after, reason="start")


async def vote(db: AsyncSession, lobby_id: UUID, viewer: Viewer, movie_id: int, choice: str) -> Lobby:
    lobby = await _get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    participant = participant_for_viewer(current_participants, viewer)
    if choice not in rules.VOTE_CHOICES:
        raise InvalidChoiceError("That vote is not valid.")
    _require_status(lobby, rules.PLAYING)
    if lobby.revealed:
        raise InvalidStateError("This movie has already been revealed.")

    before = await load_game(db, lobby, current_participants)
    if before.current is None:
        after = engine.reconcile(before)
        return await save_game(db, lobby, current_participants, before, after, reason="vote")
    if movie_id != before.current:
        return lobby
    after = engine.vote(before, str(participant.id), movie_id, choice)
    return await save_game(db, lobby, current_participants, before, after, reason="vote")


async def next_round(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    lobby = await _get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    participant_for_viewer(current_participants, viewer)
    _require_status(lobby, rules.PLAYING)
    if not lobby.revealed:
        raise InvalidStateError("This movie has not been revealed yet.")
    before = await load_game(db, lobby, current_participants)
    after = engine.next_round(before)
    return await save_game(db, lobby, current_participants, before, after, reason="next_round")


async def pick(db: AsyncSession, lobby_id: UUID, viewer: Viewer, movie_id: int) -> Lobby:
    lobby = await _get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    participant = participant_for_viewer(current_participants, viewer)
    _require_status(lobby, rules.FINAL_ROUND)
    if lobby.picks_revealed:
        raise InvalidStateError("The final picks have already been revealed.")
    before = await load_game(db, lobby, current_participants)
    if movie_id not in before.candidates:
        raise InvalidChoiceError("That movie is not a finalist.")
    after = engine.pick(before, str(participant.id), movie_id)
    return await save_game(db, lobby, current_participants, before, after, reason="pick")


async def advance(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    lobby = await _get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    _require_host(current_participants, lobby, viewer)
    _require_status(lobby, rules.PLAYING)
    if lobby.revealed:
        raise InvalidStateError("This movie has already been revealed.")
    before = await load_game(db, lobby, current_participants)
    after = engine.reconcile(before) if before.current is None else engine.advance(before)
    return await save_game(db, lobby, current_participants, before, after, reason="advance")


async def finalize_lobby(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    group_id = await db.scalar(select(Lobby.group_id).where(Lobby.id == lobby_id))
    if group_id is not None:
        # Group -> Lobby is the canonical order: a concurrent group leave locks
        # the group before the active lobbies and then waits for the lobby.
        await db.execute(select(Group.id).where(Group.id == group_id).with_for_update())
    lobby = await _get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    participant = participant_for_viewer(current_participants, viewer)
    _require_status(lobby, rules.FINAL_ROUND)
    if not lobby.picks_revealed and participant.id != lobby.host_participant_id:
        raise NotHostError("Only the host can finalize before every pick is in.")
    before = await load_game(db, lobby, current_participants)
    after = engine.finalize(before)
    return await save_game(db, lobby, current_participants, before, after, reason="finalize")


async def end_lobby(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    lobby = await _get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    _require_host(current_participants, lobby, viewer)
    if lobby.status == rules.FINISHED:
        return lobby
    _require_status(lobby, rules.READY, rules.PLAYING, rules.FINAL_ROUND)
    before = await load_game(db, lobby, current_participants)
    after = engine.end(before)
    return await save_game(db, lobby, current_participants, before, after, reason="end")


async def restart_lobby(db: AsyncSession, lobby_id: UUID, viewer: Viewer) -> Lobby:
    lobby = await _get_lobby(db, lobby_id)
    if lobby.status != rules.FINISHED:
        raise InvalidStateError("That action is not available right now.")
    snapshot = await participants(db, lobby_id)
    _require_host(snapshot, lobby, viewer)
    if not has_publisher(db):
        raise RuntimeError("Lobby restart cannot be committed without a publisher")
    if viewer.guest_id is not None and await lock_active_guest(db, viewer.guest_id) is None:
        raise NotJoinableError("This guest session is no longer active.")
    for guest_id in sorted({row.guest_id for row in snapshot if row.guest_id is not None}, key=str):
        await lock_active_guest(db, guest_id)
    if lobby.group_id is not None:
        await db.execute(select(Group.id).where(Group.id == lobby.group_id).with_for_update())
    lobby = await _get_lobby(db, lobby_id, lock=True)
    current_participants = await participants(db, lobby.id)
    _require_host(current_participants, lobby, viewer)
    _require_status(lobby, rules.FINISHED)
    if lobby.group_id is not None:
        group = await db.get(Group, lobby.group_id)
        if group is None:
            raise LobbyNotFoundError("This room is no longer available.")
        new_lobby = await create_lobby(db, viewer, group=group, commit=False)
    else:
        viewers: list[Viewer] = []
        for participant in current_participants:
            if participant.user_id is not None:
                user_model = await db.get(User, participant.user_id)
                if user_model is not None and user_model.is_active:
                    viewers.append(Viewer.for_user(user_model))
            elif participant.guest_id is not None:
                guest = await db.get(Guest, participant.guest_id)
                if guest is not None and guest_is_active(guest):
                    viewers.append(Viewer.for_guest(guest))
        new_lobby = await create_lobby(db, viewer, participants_override=tuple(viewers), commit=False)
    queue_event(db, LobbyRestarted(lobby.id, new_lobby.id))
    if not commits_deferred(db):
        await db.commit()
        await db.refresh(new_lobby)
        await flush_pending_events(db)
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
