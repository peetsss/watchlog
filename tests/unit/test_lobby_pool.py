from collections.abc import Sequence
from datetime import date
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.domain.lobby import rules
from app.models.group import Group, GroupMovie
from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyIdea, LobbyParticipant
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.user import User
from app.schemas.lobby import LobbyIdeaIn
from app.services import lobby_actions, lobby_membership
from app.services.identity import Viewer
from app.services.lobby_ideas import normalize_ideas
from app.services.lobby_lifecycle import create_lobby
from app.services.lobby_pool import select_idea_pool, select_normal_pool
from app.services.lobby_store import participants, remove_participants
from app.services.recommendations import TIER_POOL_OPTIONS


def _idea_movie(
    tmdb_id: int,
    title: str,
    *,
    genres: Sequence[str],
    release_year: int = 2000,
    popularity: float = 1.0,
) -> Movie:
    return Movie(
        tmdb_id=tmdb_id,
        title=title,
        media_type="movie",
        adult=False,
        release_date=date(release_year, 1, 1),
        release_year=release_year,
        genres=", ".join(genres),
        genres_arr=list(genres),
        popularity=popularity,
    )


async def _idea_lobby(
    db_session: AsyncSession,
    ideas: Sequence[Sequence[tuple[str, str]]],
    *,
    lobby_id: UUID | None = None,
) -> Lobby:
    lobby = Lobby(
        type="open",
        status="ready",
        pool_strategy=rules.POOL_POPULAR,
        pool=[],
        finalists=[],
        version=0,
    )
    if lobby_id is not None:
        lobby.id = lobby_id
    db_session.add(lobby)
    await db_session.flush()
    for participant_index, participant_ideas in enumerate(ideas):
        guest = Guest(display_name=f"Guest {participant_index}")
        db_session.add(guest)
        await db_session.flush()
        participant = LobbyParticipant(lobby_id=lobby.id, guest_id=guest.id, display_name=guest.display_name)
        db_session.add(participant)
        await db_session.flush()
        normalized = normalize_ideas([LobbyIdeaIn(kind=kind, value=value) for kind, value in participant_ideas])
        for position, idea in enumerate(normalized):
            db_session.add(
                LobbyIdea(
                    lobby_id=lobby.id,
                    participant_id=participant.id,
                    kind=idea.kind,
                    value=idea.value,
                    normalized_value=idea.normalized_value,
                    position=position,
                )
            )
    await db_session.flush()
    return lobby


async def test_idea_pool_caps_title_matches_at_twenty(db_session: AsyncSession) -> None:
    title_movies = [
        _idea_movie(1000 + index, f"Title {index:02d}", genres=["Horror"], popularity=index + 1) for index in range(21)
    ]
    fillers = [
        _idea_movie(1100 + index, f"Filler {index:02d}", genres=["Horror"], popularity=1000 - index)
        for index in range(25)
    ]
    db_session.add_all([*title_movies, *fillers])
    await db_session.flush()
    lobby = await _idea_lobby(
        db_session,
        [[("title", f"Title {participant * 3 + offset:02d}") for offset in range(3)] for participant in range(7)],
    )

    selection = await select_idea_pool(db_session, lobby)

    assert selection is not None
    assert len(selection.movie_ids) == rules.POOL_SIZE
    assert set(selection.movie_ids[:20]) <= {movie.id for movie in title_movies}
    assert len(set(selection.movie_ids[:20])) == 20
    assert selection.movie_ids[20:] == [movie.id for movie in fillers[:5]]
    again = await select_idea_pool(db_session, lobby)
    assert again is not None
    assert again.movie_ids == selection.movie_ids


async def test_idea_pool_guarantees_minority_seat_over_three_slots(db_session: AsyncSession) -> None:
    actions = [
        _idea_movie(10 + index, f"Action {index}", genres=["Action"], popularity=100 - index) for index in range(3)
    ]
    western = _idea_movie(20, "Western", genres=["Western"], popularity=1)
    fillers = [
        _idea_movie(30 + index, f"Filler {index}", genres=["Horror"], release_year=2010, popularity=1000 - index)
        for index in range(5)
    ]
    db_session.add_all([*actions, western, *fillers])
    await db_session.flush()
    lobby = await _idea_lobby(
        db_session,
        [[("genre", "Action")] for _ in range(4)] + [[("genre", "Western")]],
    )

    selection = await select_idea_pool(db_session, lobby, size=8)

    assert selection is not None
    assert len(selection.movie_ids) == 8
    assert selection.movie_ids[:3] == [actions[0].id, western.id, actions[1].id]


async def test_ideas_more_than_seats_guarantee_top_weighted_ideas(db_session: AsyncSession) -> None:
    actions = [
        _idea_movie(10 + index, f"Action {index}", genres=["Action"], popularity=100 - index) for index in range(2)
    ]
    westerns = [
        _idea_movie(20 + index, f"Western {index}", genres=["Western"], popularity=90 - index) for index in range(2)
    ]
    comedy = _idea_movie(30, "Comedy", genres=["Comedy"], popularity=80)
    fillers = [
        _idea_movie(40 + index, f"Filler {index}", genres=["Horror"], release_year=2010, popularity=1000 - index)
        for index in range(5)
    ]
    db_session.add_all([*actions, *westerns, comedy, *fillers])
    await db_session.flush()
    lobby = await _idea_lobby(
        db_session,
        [
            *[[("genre", "Action")] for _ in range(5)],
            *[[("genre", "Western")] for _ in range(2)],
            [("genre", "Comedy")],
        ],
    )

    selection = await select_idea_pool(db_session, lobby, size=7)

    assert selection is not None
    assert len(selection.movie_ids) == 7
    assert selection.movie_ids[:2] == [actions[0].id, westerns[0].id]


async def test_cross_genre_credits_leave_weighted_extra_seats(db_session: AsyncSession) -> None:
    overlaps = [
        _idea_movie(100 + index, f"Overlap {index}", genres=["Action", "Western"], popularity=100 - index)
        for index in range(5)
    ]
    actions = [
        _idea_movie(200 + index, f"Action {index}", genres=["Action"], popularity=90 - index) for index in range(20)
    ]
    westerns = [
        _idea_movie(300 + index, f"Western {index}", genres=["Western"], popularity=80 - index) for index in range(12)
    ]
    db_session.add_all([*overlaps, *actions, *westerns])
    await db_session.flush()
    lobby = await _idea_lobby(
        db_session,
        [
            [("genre", "Action"), ("genre", "Western")],
            [("genre", "Action")],
            [("genre", "Action")],
        ],
    )

    selection = await select_idea_pool(db_session, lobby)

    assert selection is not None
    assert len(selection.movie_ids) == rules.POOL_SIZE
    expected = [
        *[movie.id for movie in overlaps],
        actions[0].id,
        westerns[0].id,
        *[movie.id for movie in actions[1:14]],
    ]
    assert selection.movie_ids[:20] == expected


async def test_genre_and_decade_overlap_uses_release_year(db_session: AsyncSession) -> None:
    both = _idea_movie(1, "Both", genres=["Action"], release_year=1995, popularity=1)
    action_only = _idea_movie(2, "Action only", genres=["Action"], release_year=2000, popularity=100)
    decade_only = _idea_movie(3, "Decade only", genres=["Drama"], release_year=1995, popularity=50)
    fillers = [
        _idea_movie(10 + index, f"Filler {index}", genres=["Horror"], release_year=2010, popularity=1000 - index)
        for index in range(5)
    ]
    db_session.add_all([both, action_only, decade_only, *fillers])
    await db_session.flush()
    lobby = await _idea_lobby(db_session, [[("genre", "Action"), ("decade", "1990s")]])

    selection = await select_idea_pool(db_session, lobby)

    assert selection is not None
    assert selection.movie_ids[0] == both.id
    assert set(selection.movie_ids[1:3]) == {action_only.id, decade_only.id}


async def test_cross_genre_order_uses_tier_evergreen_rank(db_session: AsyncSession) -> None:
    proven = _tier_movie(1, "Proven", votes=100000, score=8.0, popularity=999.0)
    proven.genres = "Action, Western"
    proven.genres_arr = ["Action", "Western"]
    newcomer = _tier_movie(2, "Newcomer", votes=500, score=10.0, popularity=500.0)
    newcomer.genres = "Action, Western"
    newcomer.genres_arr = ["Action", "Western"]
    fillers = [_tier_movie(10 + index, f"Filler {index}", votes=1000, score=8.0, popularity=1.0) for index in range(5)]
    db_session.add_all([proven, newcomer, *fillers])
    await db_session.flush()
    lobby = await _idea_lobby(db_session, [[("genre", "Action"), ("genre", "Western")]])

    selection = await select_idea_pool(db_session, lobby, pool_options=TIER_POOL_OPTIONS)

    assert selection is not None
    assert selection.movie_ids[:2] == [newcomer.id, proven.id]


async def test_idea_order_shuffle_depends_on_lobby_id(db_session: AsyncSession) -> None:
    action = _idea_movie(1, "Action", genres=["Action"])
    western = _idea_movie(2, "Western", genres=["Western"])
    db_session.add_all([action, western])
    await db_session.flush()
    first_lobby = await _idea_lobby(
        db_session,
        [[("genre", "Action"), ("genre", "Western")]],
        lobby_id=UUID("af105a21-4686-53da-a4f9-819449147c5f"),
    )
    second_lobby = await _idea_lobby(
        db_session,
        [[("genre", "Action"), ("genre", "Western")]],
        lobby_id=UUID("adcc33f9-c99c-5d46-b802-ed13b450bf32"),
    )

    first = await select_idea_pool(db_session, first_lobby)
    again = await select_idea_pool(db_session, first_lobby)
    second = await select_idea_pool(db_session, second_lobby)

    assert first is not None
    assert again is not None
    assert second is not None
    assert first.movie_ids == again.movie_ids
    assert set(first.movie_ids) == {action.id, western.id}
    assert set(second.movie_ids) == {action.id, western.id}
    assert first.movie_ids[0] != second.movie_ids[0]


async def test_title_order_shuffle_depends_on_lobby_id(db_session: AsyncSession) -> None:
    alpha = _idea_movie(1, "Alpha", genres=["Drama"], popularity=100)
    zulu = _idea_movie(2, "Zulu", genres=["Drama"], popularity=1)
    db_session.add_all([alpha, zulu])
    await db_session.flush()
    first_lobby = await _idea_lobby(
        db_session,
        [[("title", "Alpha"), ("title", "Zulu")]],
        lobby_id=UUID("a40ba5fe-3f21-5667-905e-6d7f5e23ef08"),
    )
    second_lobby = await _idea_lobby(
        db_session,
        [[("title", "Alpha"), ("title", "Zulu")]],
        lobby_id=UUID("476f8668-58c2-588b-96ab-3cb1139d186c"),
    )

    first = await select_idea_pool(db_session, first_lobby)
    second = await select_idea_pool(db_session, second_lobby)

    assert first is not None
    assert second is not None
    assert set(first.movie_ids) == {alpha.id, zulu.id}
    assert set(second.movie_ids) == {alpha.id, zulu.id}
    assert first.movie_ids[0] != second.movie_ids[0]


async def test_idea_pool_size_six_uses_one_idea_slot(db_session: AsyncSession) -> None:
    matches = [
        _idea_movie(1, "Match low", genres=["Horror"], release_year=1995, popularity=1),
        _idea_movie(2, "Match high", genres=["Horror"], release_year=1995, popularity=2),
    ]
    fillers = [
        _idea_movie(10 + index, f"Filler {index}", genres=["Horror"], popularity=100 - index) for index in range(5)
    ]
    db_session.add_all([*matches, *fillers])
    await db_session.flush()
    lobby = await _idea_lobby(db_session, [[("decade", "1990s")]])

    selection = await select_idea_pool(db_session, lobby, size=6)

    assert selection is not None
    assert selection.movie_ids == [matches[1].id, *[movie.id for movie in fillers]]


async def test_idea_pool_small_size_uses_only_normal_fill(db_session: AsyncSession) -> None:
    matching = _idea_movie(1, "Nineties", genres=["Horror"], release_year=1995, popularity=1)
    fillers = [
        _idea_movie(10 + index, f"Filler {index}", genres=["Horror"], popularity=100 - index) for index in range(5)
    ]
    db_session.add_all([matching, *fillers])
    await db_session.flush()
    lobby = await _idea_lobby(db_session, [[("decade", "1990s")]])

    selection = await select_idea_pool(db_session, lobby, size=5)

    assert selection is not None
    assert selection.movie_ids == [movie.id for movie in fillers]


async def test_normal_pool_excludes_adult_and_watched_group_films(db_session: AsyncSession) -> None:
    group = Group(name="Friday Film Club")
    db_session.add(group)
    kept = Movie(tmdb_id=1, title="Keep", media_type="movie", adult=False)
    adult = Movie(tmdb_id=2, title="Adult", media_type="movie", adult=True)
    watched = Movie(tmdb_id=3, title="Watched", media_type="movie", adult=False)
    db_session.add_all([kept, adult, watched])
    await db_session.flush()
    db_session.add_all(
        [
            GroupMovie(group_id=group.id, movie_id=kept.id, status="up_next"),
            GroupMovie(group_id=group.id, movie_id=watched.id, status="watched"),
        ]
    )
    await db_session.flush()

    selection = await select_normal_pool(db_session, group_id=group.id, size=10)

    assert selection.movie_ids == [kept.id]
    assert selection.strategy == rules.POOL_POPULAR


async def test_normal_pool_respects_the_size_limit(db_session: AsyncSession) -> None:
    db_session.add_all(
        [Movie(tmdb_id=100 + index, title=f"Film {index}", media_type="movie", adult=False) for index in range(10)]
    )
    await db_session.flush()

    selection = await select_normal_pool(db_session, size=3)

    assert len(selection.movie_ids) == 3


async def test_normal_pool_returns_empty_when_no_eligible_movies(db_session: AsyncSession) -> None:
    db_session.add(Movie(tmdb_id=200, title="Adult only", media_type="movie", adult=True))
    await db_session.flush()

    selection = await select_normal_pool(db_session)

    assert selection.movie_ids == []


async def test_normal_pool_uses_the_default_size(db_session: AsyncSession) -> None:
    db_session.add_all(
        [Movie(tmdb_id=300 + index, title=f"Film {index}", media_type="movie", adult=False) for index in range(30)]
    )
    await db_session.flush()

    selection = await select_normal_pool(db_session)

    assert len(selection.movie_ids) == rules.POOL_SIZE


@pytest.mark.parametrize("size", [0, -1])
async def test_normal_pool_requires_a_positive_size(db_session: AsyncSession, size: int) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        await select_normal_pool(db_session, size=size)


def _tier_movie(
    tmdb_id: int,
    title: str,
    *,
    votes: int = 1000,
    score: float = 8.0,
    popularity: float = 1.0,
    media_type: str = "movie",
    adult: bool = False,
    status: str = "Released",
    poster_path: str | None = "/poster.jpg",
) -> Movie:
    return Movie(
        tmdb_id=tmdb_id,
        title=title,
        media_type=media_type,
        adult=adult,
        status=status,
        poster_path=poster_path,
        genres="Drama",
        genres_arr=["Drama"],
        vote_count=votes,
        tmdb_score=score,
        popularity=popularity,
    )


async def test_tier_pool_has_zero_leakage(db_session: AsyncSession) -> None:
    eligible = [
        _tier_movie(1, "Eligible One", votes=5000, score=8.0, popularity=1.0),
        _tier_movie(2, "Eligible Two", votes=4000, score=7.5, popularity=2.0),
        _tier_movie(3, "Eligible Three", votes=3000, score=7.0, popularity=3.0),
    ]
    leakers = [
        _tier_movie(4, "Series", media_type="series", votes=99999, score=9.9, popularity=999.0),
        _tier_movie(5, "Adult", adult=True, votes=99999, score=9.9, popularity=998.0),
        _tier_movie(6, "Unreleased", status="In Production", votes=99999, score=9.9, popularity=997.0),
        _tier_movie(7, "Low Votes", votes=499, score=9.9, popularity=996.0),
        _tier_movie(8, "Low Score", votes=99999, score=5.9, popularity=995.0),
        _tier_movie(9, "No Poster", poster_path=None, votes=99999, score=9.9, popularity=994.0),
        _tier_movie(10, "Empty Poster", poster_path="", votes=99999, score=9.9, popularity=993.0),
    ]
    db_session.add_all([*eligible, *leakers])
    await db_session.flush()

    selection = await select_normal_pool(db_session, size=3, pool_options=TIER_POOL_OPTIONS)

    assert set(selection.movie_ids) == {movie.id for movie in eligible}
    assert selection.strategy == rules.POOL_POPULAR


async def test_tier_pool_orders_by_evergreen_not_raw_popularity(db_session: AsyncSession) -> None:
    proven = _tier_movie(1, "Proven", votes=100000, score=8.0, popularity=999.0)
    newcomer = _tier_movie(2, "Newcomer", votes=500, score=10.0, popularity=500.0)
    middling = _tier_movie(3, "Middling", votes=600, score=6.0, popularity=1.0)
    db_session.add_all([proven, newcomer, middling])
    await db_session.flush()

    selection = await select_normal_pool(db_session, size=3, pool_options=TIER_POOL_OPTIONS)

    assert selection.movie_ids == [newcomer.id, proven.id, middling.id]


async def test_tier_pool_tiebreaks_on_popularity_then_votes_then_id(db_session: AsyncSession) -> None:
    popular = _tier_movie(1, "Popular", votes=1000, score=8.0, popularity=50.0)
    quiet = _tier_movie(2, "Quiet", votes=1000, score=8.0, popularity=10.0)
    voted = _tier_movie(3, "Voted", votes=3000, score=8.0, popularity=5.0)
    fewer_votes = _tier_movie(4, "Fewer Votes", votes=500, score=8.0, popularity=5.0)
    first = _tier_movie(5, "First", votes=700, score=8.0, popularity=1.0)
    second = _tier_movie(6, "Second", votes=700, score=8.0, popularity=1.0)
    db_session.add_all([popular, quiet, voted, fewer_votes, first, second])
    await db_session.flush()

    selection = await select_normal_pool(db_session, size=6, pool_options=TIER_POOL_OPTIONS)

    assert selection.movie_ids == [popular.id, quiet.id, voted.id, fewer_votes.id, first.id, second.id]


async def test_tier_pool_tops_up_when_few_films_pass_the_gate(db_session: AsyncSession) -> None:
    eligible = [
        _tier_movie(1, "Eligible One", votes=5000, score=8.0, popularity=1.0),
        _tier_movie(2, "Eligible Two", votes=4000, score=7.0, popularity=2.0),
    ]
    below_gate = [
        _tier_movie(3, "Below One", votes=100, score=9.0, popularity=30.0),
        _tier_movie(4, "Below Two", votes=100, score=9.0, popularity=20.0),
        _tier_movie(5, "Below Three", votes=100, score=9.0, popularity=10.0),
    ]
    never = [
        _tier_movie(6, "Series", media_type="series", votes=99999, score=9.9, popularity=1000.0),
        _tier_movie(7, "Adult", adult=True, votes=99999, score=9.9, popularity=999.0),
        _tier_movie(8, "Unreleased", status="In Production", votes=99999, score=9.9, popularity=998.0),
        _tier_movie(9, "Empty Poster", poster_path="", votes=99999, score=9.9, popularity=997.0),
    ]
    db_session.add_all([*eligible, *below_gate, *never])
    await db_session.flush()

    selection = await select_normal_pool(db_session, size=5, pool_options=TIER_POOL_OPTIONS)

    assert selection.movie_ids == [eligible[0].id, eligible[1].id, *[movie.id for movie in below_gate]]


async def test_popular_pool_without_the_tier_flag_keeps_the_previous_behaviour(
    db_session: AsyncSession,
) -> None:
    series = _tier_movie(1, "Series", media_type="series", votes=99999, score=9.9, popularity=999.0)
    movie = _tier_movie(2, "Movie", votes=100, score=5.0, popularity=1.0)
    db_session.add_all([series, movie])
    await db_session.flush()

    selection = await select_normal_pool(db_session, size=2)

    assert set(selection.movie_ids) == {series.id, movie.id}


async def test_tier_pool_excludes_watched_group_films(db_session: AsyncSession) -> None:
    group = Group(name="Friday Film Club")
    db_session.add(group)
    watched = _tier_movie(1, "Watched", votes=5000, score=8.0, popularity=99.0)
    kept = _tier_movie(2, "Kept", votes=4000, score=8.0, popularity=1.0)
    db_session.add_all([watched, kept])
    await db_session.flush()
    db_session.add(
        GroupMovie(group_id=group.id, movie_id=watched.id, status="watched"),
    )
    await db_session.flush()

    selection = await select_normal_pool(
        db_session,
        group_id=group.id,
        size=2,
        pool_options=TIER_POOL_OPTIONS,
    )

    assert selection.movie_ids == [kept.id]


async def test_tier_window_reaches_the_twenty_fifth_multiplier(db_session: AsyncSession) -> None:
    dramas = [
        _tier_movie(100 + index, f"Drama {index}", votes=100000 - index * 1000, score=8.0, popularity=1000.0 - index)
        for index in range(60)
    ]
    comedy = _tier_movie(999, "Comedy", votes=500, score=8.0, popularity=970.5)
    comedy.genres = "Comedy"
    comedy.genres_arr = ["Comedy"]
    db_session.add_all([*dramas, comedy])
    await db_session.flush()

    selection = await select_normal_pool(db_session, size=2, pool_options=TIER_POOL_OPTIONS)

    assert selection.movie_ids == [dramas[0].id, comedy.id]


async def test_group_pool_falls_back_to_popular_without_an_embedding_model(
    db_session: AsyncSession,
) -> None:
    group = Group(name="Friday Film Club")
    db_session.add(group)
    db_session.add(Movie(tmdb_id=400, title="Film", media_type="movie", adult=False))
    await db_session.flush()

    selection = await select_normal_pool(db_session, group_id=group.id)

    assert selection.strategy == rules.POOL_POPULAR


async def test_open_lobby_pool_rebuilds_when_seated_members_join_and_leave(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    host = User(username="host", password_hash="unused")
    bob = User(username="bob", password_hash="unused")
    popular = Movie(tmdb_id=4100, title="Popular", media_type="movie", adult=False, popularity=100.0)
    other = Movie(tmdb_id=4101, title="Other", media_type="movie", adult=False, popularity=10.0)
    db_session.add_all([host, bob, popular, other])
    await db_session.flush()
    lobby = await create_lobby(
        db_session,
        Viewer.for_user(host),
        embedding_model=test_settings.embedding_model,
        embedding_model_digest=test_settings.embedding_model_digest,
    )
    assert set(lobby.pool) == {popular.id, other.id}

    db_session.add(PersonalEntry(user_id=bob.id, movie_id=popular.id, status="seen"))
    await db_session.flush()
    joined = await lobby_membership.join_lobby(
        db_session,
        lobby.id,
        Viewer.for_user(bob),
        embedding_model=test_settings.embedding_model,
        embedding_model_digest=test_settings.embedding_model_digest,
    )

    assert joined.event is not None
    assert joined.event.reason == "join"
    assert lobby.pool == [other.id]

    bob_seat = next(
        participant for participant in await participants(db_session, lobby.id) if participant.user_id == bob.id
    )
    left = await remove_participants(
        db_session,
        lobby,
        {bob_seat.id},
        "leave",
        embedding_model=test_settings.embedding_model,
        embedding_model_digest=test_settings.embedding_model_digest,
    )

    assert left.event is not None
    assert left.event.reason == "leave"
    assert set(lobby.pool) == {popular.id, other.id}


async def test_open_lobby_start_recomputes_pool_from_final_players(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    host = User(username="host", password_hash="unused")
    bob = User(username="bob", password_hash="unused")
    popular = Movie(tmdb_id=4200, title="Popular", media_type="movie", adult=False, popularity=100.0)
    other = Movie(tmdb_id=4201, title="Other", media_type="movie", adult=False, popularity=10.0)
    db_session.add_all([host, bob, popular, other])
    await db_session.flush()
    lobby = await create_lobby(
        db_session,
        Viewer.for_user(host),
        embedding_model=test_settings.embedding_model,
        embedding_model_digest=test_settings.embedding_model_digest,
    )
    db_session.add(PersonalEntry(user_id=bob.id, movie_id=popular.id, status="seen"))
    await db_session.flush()
    await lobby_membership.join_lobby(
        db_session,
        lobby.id,
        Viewer.for_user(bob),
        embedding_model=test_settings.embedding_model,
        embedding_model_digest=test_settings.embedding_model_digest,
    )
    assert popular.id not in lobby.pool
    await lobby_actions.mark_ready(db_session, lobby.id, Viewer.for_user(host), {})

    started = await lobby_actions.start_lobby(
        db_session,
        lobby.id,
        Viewer.for_user(host),
        {},
        settings=test_settings,
    )

    assert started.lobby.status == rules.PLAYING
    assert popular.id in started.lobby.pool
    remaining = await participants(db_session, lobby.id)
    assert [participant.user_id for participant in remaining] == [host.id]
