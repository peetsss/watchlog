import pytest

from app.services.lobby_projection import reveal_flags


@pytest.mark.parametrize(
    ("revealed", "current_id", "finalist_ids", "expected"),
    [
        (False, 7, (7,), False),
        (True, 7, (7,), True),
        (True, 8, (7,), False),
        (True, None, (7,), False),
    ],
    ids=["hidden", "revealed-finalist", "revealed-skipped", "no-current"],
)
def test_shortlisted_requires_reveal_and_a_finalist(
    revealed: bool,
    current_id: int | None,
    finalist_ids: tuple[int, ...],
    expected: bool,
) -> None:
    shortlisted, _ = reveal_flags(
        revealed=revealed,
        picks_revealed=False,
        current_id=current_id,
        finalist_ids=finalist_ids,
        pick_counts=None,
    )

    assert shortlisted is expected


@pytest.mark.parametrize(
    ("picks_revealed", "finalist_ids", "pick_counts", "expected"),
    [
        (True, (7, 8), {7: 2, 8: 2}, True),
        (True, (9, 7, 8), {7: 2, 8: 2, 9: 0}, True),
        (True, (7, 8), {7: 2, 8: 1}, False),
        (True, (7, 8), {}, False),
        (True, (7,), {7: 2}, False),
        (False, (7, 8), {7: 2, 8: 2}, False),
    ],
    ids=["two-way", "top-two-of-three", "unequal", "no-picks", "single", "not-revealed"],
)
def test_tie_requires_two_positive_equal_pick_counts(
    picks_revealed: bool,
    finalist_ids: tuple[int, ...],
    pick_counts: dict[int, int],
    expected: bool,
) -> None:
    _, tie = reveal_flags(
        revealed=False,
        picks_revealed=picks_revealed,
        current_id=None,
        finalist_ids=finalist_ids,
        pick_counts=pick_counts,
    )

    assert tie is expected
