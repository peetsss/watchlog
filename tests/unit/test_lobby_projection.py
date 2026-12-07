from app.services.lobby_projection import reveal_flags


def test_shortlisted_requires_reveal_and_a_finalist() -> None:
    hidden = reveal_flags(
        revealed=False,
        picks_revealed=False,
        current_id=7,
        finalist_ids=(7,),
        pick_counts=None,
    )
    revealed = reveal_flags(
        revealed=True,
        picks_revealed=False,
        current_id=7,
        finalist_ids=(7,),
        pick_counts=None,
    )
    skipped = reveal_flags(
        revealed=True,
        picks_revealed=False,
        current_id=8,
        finalist_ids=(7,),
        pick_counts=None,
    )

    assert hidden == (False, False)
    assert revealed == (True, False)
    assert skipped == (False, False)


def test_tie_requires_two_positive_equal_pick_counts() -> None:
    tied = reveal_flags(
        revealed=False,
        picks_revealed=True,
        current_id=None,
        finalist_ids=(7, 8),
        pick_counts={7: 2, 8: 2},
    )
    not_tied = reveal_flags(
        revealed=False,
        picks_revealed=True,
        current_id=None,
        finalist_ids=(7, 8),
        pick_counts={7: 2, 8: 1},
    )
    no_picks = reveal_flags(
        revealed=False,
        picks_revealed=True,
        current_id=None,
        finalist_ids=(7, 8),
        pick_counts={},
    )
    single_finalist = reveal_flags(
        revealed=False,
        picks_revealed=True,
        current_id=None,
        finalist_ids=(7,),
        pick_counts={7: 2},
    )

    assert tied == (False, True)
    assert not_tied == (False, False)
    assert no_picks == (False, False)
    assert single_finalist == (False, False)
