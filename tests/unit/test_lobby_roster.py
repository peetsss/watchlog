from types import SimpleNamespace
from uuid import uuid4

from app.services.lobby_roster import plan_removal


def _participant(user_id: int, *, eligible: bool = True) -> SimpleNamespace:
    return SimpleNamespace(id=uuid4(), user_id=user_id, guest_id=None, eligible=eligible)


def test_removing_a_non_host_keeps_the_host() -> None:
    host = _participant(1)
    guest = _participant(2)
    lobby = SimpleNamespace(host_participant_id=host.id)

    plan = plan_removal(lobby, [host, guest], {guest.id}, lambda row: True)

    assert plan.host_replacement_id is None
    assert plan.delete_lobby is False


def test_removing_the_host_picks_the_first_eligible_participant() -> None:
    host = _participant(1)
    ineligible = _participant(2)
    replacement = _participant(3)
    lobby = SimpleNamespace(host_participant_id=host.id)

    plan = plan_removal(
        lobby,
        [host, ineligible, replacement],
        {host.id},
        lambda row: row is replacement,
    )

    assert plan.host_replacement_id == replacement.id
    assert plan.delete_lobby is False


def test_removing_the_host_without_a_replacement_deletes_the_lobby() -> None:
    host = _participant(1)
    lobby = SimpleNamespace(host_participant_id=host.id)

    plan = plan_removal(lobby, [host], {host.id}, lambda row: True)

    assert plan.host_replacement_id is None
    assert plan.delete_lobby is True


def test_the_removed_host_is_not_its_own_replacement() -> None:
    host = _participant(1)
    lobby = SimpleNamespace(host_participant_id=host.id)

    plan = plan_removal(lobby, [host], {host.id}, lambda row: row is host)

    assert plan.host_replacement_id is None
    assert plan.delete_lobby is True
