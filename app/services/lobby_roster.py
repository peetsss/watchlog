from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyParticipant
from app.models.user import User
from app.services.viewer_session import guest_is_active


@dataclass(frozen=True)
class RemovalPlan:
    host_replacement_id: UUID | None = None
    delete_lobby: bool = False


@dataclass(frozen=True)
class RosterPolicy:
    live_member_ids: frozenset[int] | None = None
    expired_guest_ids: frozenset[UUID] = frozenset()
    now: datetime | None = None

    def is_live(self, participant: LobbyParticipant, session: Session | None = None) -> bool:
        if participant.user_id is not None:
            if self.live_member_ids is not None:
                return participant.user_id in self.live_member_ids
            if session is None:
                return False
            user = session.get(User, participant.user_id)
            return user is not None and user.is_active
        if participant.guest_id is not None:
            if participant.guest_id in self.expired_guest_ids:
                return False
            if session is None:
                return False
            guest = session.get(Guest, participant.guest_id)
            return guest_is_active(guest, self.now)
        return False


def plan_removal(
    lobby: Lobby,
    participants: Iterable[LobbyParticipant],
    removed_ids: set[UUID],
    policy: RosterPolicy,
    session: Session | None = None,
) -> RemovalPlan:
    if lobby.host_participant_id not in removed_ids:
        return RemovalPlan()
    replacement = next(
        (
            participant
            for participant in participants
            if participant.id not in removed_ids and policy.is_live(participant, session)
        ),
        None,
    )
    if replacement is None:
        return RemovalPlan(delete_lobby=True)
    return RemovalPlan(host_replacement_id=replacement.id)
