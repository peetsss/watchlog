from collections.abc import Callable, Iterable
from dataclasses import dataclass
from uuid import UUID

from app.models.lobby import Lobby, LobbyParticipant


@dataclass(frozen=True)
class RemovalPlan:
    host_replacement_id: UUID | None = None
    delete_lobby: bool = False


def plan_removal(
    lobby: Lobby,
    participants: Iterable[LobbyParticipant],
    removed_ids: set[UUID],
    is_eligible: Callable[[LobbyParticipant], bool],
) -> RemovalPlan:
    if lobby.host_participant_id not in removed_ids:
        return RemovalPlan()
    replacement = next(
        (participant for participant in participants if participant.id not in removed_ids and is_eligible(participant)),
        None,
    )
    if replacement is None:
        return RemovalPlan(delete_lobby=True)
    return RemovalPlan(host_replacement_id=replacement.id)
