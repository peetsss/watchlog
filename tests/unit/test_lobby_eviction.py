from types import SimpleNamespace
from uuid import uuid4

from app.services.lobby_eviction import EvictionTarget, plan_eviction
from app.services.lobby_roster import RosterPolicy


def _participant(user_id: int) -> SimpleNamespace:
    return SimpleNamespace(id=uuid4(), user_id=user_id, guest_id=None)


def test_plan_eviction_splits_deleted_lobbies_from_seat_removals() -> None:
    host = _participant(1)
    guest = _participant(2)
    lobby = SimpleNamespace(id=uuid4(), host_participant_id=host.id, version=1)
    policy = RosterPolicy(live_member_ids=frozenset({host.user_id, guest.user_id}))

    plan = plan_eviction([EvictionTarget(lobby=lobby, participants=[host, guest], removed_ids={guest.id})], policy)

    assert plan.deleted == ()
    assert plan.removals[0].participant_ids == frozenset({guest.id})
    assert plan.removals[0].host_replacement_id is None


def test_plan_eviction_deletes_a_hostless_lobby() -> None:
    host = _participant(1)
    lobby = SimpleNamespace(id=uuid4(), host_participant_id=host.id, version=1)

    plan = plan_eviction([EvictionTarget(lobby=lobby, participants=[host], removed_ids={host.id})], RosterPolicy())

    assert plan.deleted == (lobby,)
    assert plan.removals == ()


def test_plan_eviction_hands_the_host_to_a_live_participant() -> None:
    host = _participant(1)
    replacement = _participant(2)
    lobby = SimpleNamespace(id=uuid4(), host_participant_id=host.id, version=1)
    policy = RosterPolicy(live_member_ids=frozenset({replacement.user_id}))

    plan = plan_eviction(
        [EvictionTarget(lobby=lobby, participants=[host, replacement], removed_ids={host.id})],
        policy,
    )

    assert plan.removals[0].host_replacement_id == replacement.id


def test_plan_eviction_skips_targets_with_no_matching_participant() -> None:
    host = _participant(1)
    lobby = SimpleNamespace(id=uuid4(), host_participant_id=host.id, version=1)

    plan = plan_eviction(
        [EvictionTarget(lobby=lobby, participants=[host], removed_ids={uuid4()})],
        RosterPolicy(),
    )

    assert plan.deleted == ()
    assert plan.removals == ()
