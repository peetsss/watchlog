from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.domain.lobby import rules
from app.domain.lobby.exceptions import InvalidChoiceError
from app.models.guest import Guest
from app.services.identity import Viewer
from app.services.lobby_actions import ActionEffect, effect_for, perform_action, resolve_action, should_prefetch


def _viewer() -> Viewer:
    return Viewer.for_guest(Guest(display_name="Riley"))


def test_resolve_action_accepts_both_next_round_spellings() -> None:
    assert resolve_action("next-round") == "next_round"
    assert resolve_action("next_round") == "next_round"


def test_resolve_action_returns_none_for_unknown_actions() -> None:
    assert resolve_action("dance") is None


def test_action_effects_belong_to_the_descriptor() -> None:
    assert effect_for("leave") is ActionEffect.LEAVE
    assert effect_for("restart") is ActionEffect.RESTART
    assert effect_for("ready") is ActionEffect.NONE


async def test_vote_payload_rejects_a_boolean_movie_id() -> None:
    with pytest.raises(InvalidChoiceError):
        await perform_action(  # type: ignore[arg-type]  # payload validation runs before the session is used
            None, uuid4(), _viewer(), "vote", {"movie_id": True, "choice": "interested"}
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
