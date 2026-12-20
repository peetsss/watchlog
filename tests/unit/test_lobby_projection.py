from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.lobby import rules
from app.models.lobby import Lobby
from app.models.movie import Movie
from app.services.lobby_projection import (
    LobbySnapshot,
    _pick_counts,
    _pick_map,
    _submitted_count,
    _vote_map,
    _vote_section,
    reveal_flags,
)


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


def test_pick_and_vote_maps_drop_rows_from_removed_participants() -> None:
    kept, removed = uuid4(), uuid4()
    participants = [SimpleNamespace(id=kept)]
    picks = [
        SimpleNamespace(participant_id=kept, movie_id=7),
        SimpleNamespace(participant_id=kept, movie_id=8),
        SimpleNamespace(participant_id=removed, movie_id=9),
    ]
    votes = [
        SimpleNamespace(participant_id=kept, movie_id=7, choice="interested"),
        SimpleNamespace(participant_id=removed, movie_id=7, choice="watched"),
    ]

    assert _pick_map(participants, picks) == {str(kept): frozenset({7, 8})}
    assert _vote_map(participants, votes) == {7: {str(kept): "interested"}}


def test_pick_counts_only_exist_after_reveal() -> None:
    picks = {"a": frozenset({7}), "b": frozenset({7}), "c": frozenset({8})}

    assert _pick_counts(SimpleNamespace(picks_revealed=False), picks) is None
    assert _pick_counts(SimpleNamespace(picks_revealed=True), picks) == {7: 2, 8: 1}


def test_vote_section_counts_only_revealed_current_votes() -> None:
    participant = SimpleNamespace(id=uuid4(), display_name="Riley")
    hidden = SimpleNamespace(revealed=False)

    total, tally, ballot = _vote_section(hidden, [participant], 7, {str(participant.id): "interested"})
    assert (total, tally, ballot) == (1, None, [])

    revealed = SimpleNamespace(revealed=True)
    total, tally, ballot = _vote_section(
        revealed,
        [participant],
        7,
        {str(participant.id): "interested", "other": "watched"},
    )
    assert total == 2
    assert tally is not None
    assert (tally.interested, tally.watched, tally.not_interested, tally.total) == (1, 1, 0, 2)
    assert [(entry.participant_id, entry.choice) for entry in ballot] == [(str(participant.id), "interested")]


def test_submitted_count_follows_the_phase_and_counts_non_empty_pick_sets() -> None:
    assert _submitted_count(SimpleNamespace(status=rules.PLAYING), 7, 3, {"a": frozenset({7})}) == 3
    assert _submitted_count(SimpleNamespace(status=rules.PLAYING), None, 3, {"a": frozenset({7})}) == 0
    assert (
        _submitted_count(
            SimpleNamespace(status=rules.FINAL_ROUND),
            None,
            3,
            {"a": frozenset({7}), "b": frozenset()},
        )
        == 1
    )
    assert _submitted_count(SimpleNamespace(status=rules.READY), None, 3, {"a": frozenset({7})}) == 0


async def test_load_many_batches_watch_availability_and_slices_per_lobby(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    movies = [Movie(tmdb_id=300000 + index, title=f"Movie {index}", media_type="movie") for index in range(4)]
    db_session.add_all(movies)
    await db_session.flush()
    current, first_finalist, second_finalist, winner = (movie.id for movie in movies)
    first = Lobby(
        type="open",
        status="playing",
        pool=[current],
        pool_index=0,
        finalists=[first_finalist, second_finalist],
        winner_movie_id=winner,
        version=0,
    )
    second = Lobby(type="open", status="ready", pool=[], finalists=[second_finalist], version=0)
    db_session.add_all([first, second])
    await db_session.flush()
    calls: list[set[int]] = []

    async def fake(
        db: AsyncSession,
        movie_ids: set[int],
        region: str,
        ttl_seconds: int,
    ) -> dict[int, object]:
        calls.append(set(movie_ids))
        return {movie_id: SimpleNamespace(region=region) for movie_id in movie_ids}

    monkeypatch.setattr("app.services.lobby_projection.load_cached_availability", fake)

    snapshots = await LobbySnapshot.load_many(
        db_session,
        [first, second],
        watch_region="US",
        watch_ttl_seconds=60,
    )

    assert calls == [{first_finalist, second_finalist, winner}]
    assert set(snapshots[first.id].watch_by_movie) == {first_finalist, second_finalist, winner}
    assert set(snapshots[second.id].watch_by_movie) == {second_finalist}
    assert current not in snapshots[first.id].watch_by_movie


async def test_load_without_a_region_skips_watch_availability(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lobby = Lobby(type="open", status="ready", pool=[], finalists=[201], version=0)
    db_session.add(lobby)
    await db_session.flush()
    calls: list[set[int]] = []

    async def fake(
        db: AsyncSession,
        movie_ids: set[int],
        region: str,
        ttl_seconds: int,
    ) -> dict[int, object]:
        calls.append(set(movie_ids))
        return {}

    monkeypatch.setattr("app.services.lobby_projection.load_cached_availability", fake)

    snapshot = await LobbySnapshot.load(db_session, lobby)

    assert calls == []
    assert dict(snapshot.watch_by_movie) == {}
