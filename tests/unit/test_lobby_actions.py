from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.domain.lobby import actions as action_specs
from app.domain.lobby import rules
from app.domain.lobby.actions import LOBBY_ACTIONS
from app.domain.lobby.exceptions import InvalidChoiceError
from app.models.guest import Guest
from app.models.lobby import Lobby
from app.services.identity import Viewer
from app.services.lobby_actions import (
    LOBBY_COMMANDS,
    ActionEffect,
    effect_for,
    perform_action,
    resolve_action,
    should_prefetch,
)
from app.services.lobby_projection import capabilities


def _viewer() -> Viewer:
    return Viewer.for_guest(Guest(display_name="Riley"))


def test_resolve_action_accepts_both_next_round_spellings() -> None:
    assert resolve_action("next-round") == "next_round"
    assert resolve_action("next_round") == "next_round"


def test_resolve_action_returns_none_for_unknown_actions() -> None:
    assert resolve_action("dance") is None


def test_every_action_spec_has_exactly_one_command_row() -> None:
    names = [command.spec.name for command in LOBBY_COMMANDS]
    specs = {spec.name: spec for spec in LOBBY_ACTIONS}
    assert len(names) == len(set(names))
    assert set(names) == set(specs)
    assert all(command.spec is specs[command.spec.name] for command in LOBBY_COMMANDS)


def test_finalize_is_a_noop_after_finish() -> None:
    assert rules.FINISHED in action_specs.FINALIZE.noop_statuses


def test_action_effects_belong_to_the_descriptor() -> None:
    assert effect_for("leave") is ActionEffect.LEAVE
    assert effect_for("restart") is ActionEffect.RESTART
    assert effect_for("ready") is ActionEffect.NONE


async def test_vote_payload_rejects_a_boolean_movie_id() -> None:
    with pytest.raises(InvalidChoiceError):
        await perform_action(  # type: ignore[arg-type]  # payload validation runs before the session is used
            None, uuid4(), _viewer(), "vote", {"movie_id": True, "choice": "interested"}
        )


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"movie_id": 10},
        {"movie_ids": []},
        {"movie_ids": [True]},
        {"movie_ids": [0]},
        {"movie_ids": [-1]},
        {"movie_ids": [10, False]},
        {"movie_ids": "10"},
    ],
)
async def test_pick_payload_rejects_missing_empty_and_invalid_movie_ids(payload: dict[str, object]) -> None:
    with pytest.raises(InvalidChoiceError):
        await perform_action(  # type: ignore[arg-type]  # payload validation runs before the session is used
            None, uuid4(), _viewer(), "pick", payload
        )


def test_prefetch_only_runs_on_transition_actions() -> None:
    final_round = SimpleNamespace(status=rules.FINAL_ROUND)
    finished = SimpleNamespace(status=rules.FINISHED)
    playing = SimpleNamespace(status=rules.PLAYING)

    assert should_prefetch(final_round, "next_round") is True
    assert should_prefetch(final_round, "advance") is True
    assert should_prefetch(finished, "finalize") is True
    assert should_prefetch(final_round, "pick") is False
    assert should_prefetch(final_round, "end") is False
    assert should_prefetch(playing, "next_round") is False


@pytest.mark.parametrize(
    ("spec", "status", "viewer_is_host", "expected"),
    [
        (action_specs.READY, rules.READY, False, True),
        (action_specs.READY, rules.PLAYING, False, False),
        (action_specs.START, rules.READY, True, True),
        (action_specs.START, rules.READY, False, False),
        (action_specs.VOTE, rules.PLAYING, False, True),
        (action_specs.VOTE, rules.READY, False, False),
        (action_specs.PICK, rules.FINAL_ROUND, False, True),
        (action_specs.PICK, rules.PLAYING, False, False),
        (action_specs.ADVANCE, rules.PLAYING, True, True),
        (action_specs.ADVANCE, rules.PLAYING, False, False),
        (action_specs.NEXT_ROUND, rules.PLAYING, False, True),
        (action_specs.FINALIZE, rules.FINAL_ROUND, False, True),
        (action_specs.FINALIZE, rules.FINISHED, False, False),
        (action_specs.END, rules.READY, True, True),
        (action_specs.END, rules.READY, False, False),
        (action_specs.END, rules.FINISHED, True, False),
        (action_specs.LEAVE, rules.PLAYING, False, True),
        (action_specs.RESTART, rules.FINISHED, True, True),
        (action_specs.RESTART, rules.FINISHED, False, False),
    ],
)
def test_action_status_and_host_policy_lives_in_the_spec(
    spec: action_specs.LobbyActionSpec,
    status: str,
    viewer_is_host: bool,
    expected: bool,
) -> None:
    assert action_specs.allows_status(spec, status, viewer_is_host=viewer_is_host) is expected


def _lobby(status: str, *, revealed: bool = False, picks_revealed: bool = False) -> Lobby:
    return Lobby(
        type=rules.OPEN_LOBBY,
        status=status,
        pool=[],
        finalists=[],
        version=0,
        revealed=revealed,
        picks_revealed=picks_revealed,
    )


def test_capabilities_derive_from_the_action_specs() -> None:
    ready = _lobby(rules.READY)
    assert capabilities(ready, True, False).can_start is True
    assert capabilities(ready, False, False).can_start is False
    assert capabilities(ready, False, True).can_unready is True

    playing = _lobby(rules.PLAYING)
    assert capabilities(playing, True, False).can_advance is True
    assert capabilities(playing, False, False).can_advance is False
    assert capabilities(playing, True, False).can_next_round is False
    assert capabilities(playing, True, False).can_end is True
    assert capabilities(playing, False, False).can_end is False
    assert capabilities(playing, False, False).can_leave is True
    assert capabilities(playing, True, False).can_leave is False

    revealed = _lobby(rules.PLAYING, revealed=True)
    assert capabilities(revealed, True, False).can_advance is False
    assert capabilities(revealed, True, False).can_next_round is True

    final = _lobby(rules.FINAL_ROUND)
    assert capabilities(final, True, False).can_finalize is True
    assert capabilities(final, False, False).can_finalize is False
    assert capabilities(_lobby(rules.FINAL_ROUND, picks_revealed=True), False, False).can_finalize is True

    finished = _lobby(rules.FINISHED)
    assert capabilities(finished, True, False).can_restart is True
    assert capabilities(finished, False, False).can_restart is False
    assert capabilities(finished, True, False).can_end is False
