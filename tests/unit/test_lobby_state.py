from dataclasses import replace

from app.domain.lobby import engine, rules
from app.services.lobby_state import prepare_update


def _game() -> engine.Game:
    return engine.new_game(players=["a"], pool=[1])


def test_unchanged_game_is_a_noop() -> None:
    game = _game()

    update = prepare_update(game, game)

    assert update.changed is False
    assert update.finished is False
    assert update.winners == ()


def test_force_saves_an_unchanged_game() -> None:
    game = _game()

    update = prepare_update(game, game, force=True)

    assert update.changed is True
    assert update.finished is False


def test_finished_game_reports_the_winners() -> None:
    game = replace(_game(), status=rules.FINISHED, winners=(7, 9))

    update = prepare_update(_game(), game)

    assert update.changed is True
    assert update.finished is True
    assert update.winners == (7, 9)
