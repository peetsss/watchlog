import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.domain.lobby import rules
from app.models.embedding import MovieEmbedding
from app.models.group import Group, GroupMembership, GroupMovie
from app.models.lobby import Lobby
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.user import User
from app.services.embeddings import EMBED_DIMENSIONS
from app.services.lobby_pool import select_normal_pool
from app.services.recommendations import (
    TIER_POOL_OPTIONS,
    PoolOptions,
    diverse_popular_pool,
    genre_diversity,
    popular_pool,
    random_pool,
    rank_by_centroid,
    taste_centroid,
    taste_movie_ids,
    watched_movie_ids,
)


def _vector(*values: float) -> list[float]:
    vector = [0.0] * EMBED_DIMENSIONS
    for index, value in enumerate(values):
        vector[index] = value
    return vector


def _embedding(movie_id: int, vector: list[float], settings: Settings) -> MovieEmbedding:
    return MovieEmbedding(
        movie_id=movie_id,
        model=settings.embedding_model,
        model_digest=settings.embedding_model_digest,
        dimensions=EMBED_DIMENSIONS,
        source_digest="test",
        embedding=vector,
    )


async def _group_movie(
    db: AsyncSession,
    group: Group,
    movie: Movie,
    *,
    status: str = "watched",
) -> GroupMovie:
    row = GroupMovie(group_id=group.id, movie_id=movie.id, status=status)
    db.add(row)
    await db.flush()
    return row


async def _score(db: AsyncSession, group_movie: GroupMovie, user: User, score: int) -> None:
    db.add(PersonalEntry(user_id=user.id, movie_id=group_movie.movie_id, status="watched", score=score))
    await db.flush()


async def _join(db: AsyncSession, group: Group, user: User) -> None:
    db.add(GroupMembership(group_id=group.id, user_id=user.id))
    await db.flush()


async def test_taste_signals_include_high_scores_and_winners(db_session: AsyncSession) -> None:
    group = Group(name="Friday Film Club")
    other_group = Group(name="Other Club")
    user = User(username="alice", password_hash="unused")
    db_session.add_all([group, other_group, user])
    await db_session.flush()
    await _join(db_session, group, user)
    await _join(db_session, other_group, user)
    liked = Movie(tmdb_id=1, title="Liked", media_type="movie")
    weak = Movie(tmdb_id=2, title="Weak", media_type="movie")
    winner = Movie(tmdb_id=3, title="Winner", media_type="movie")
    elsewhere = Movie(tmdb_id=4, title="Elsewhere", media_type="movie")
    other_winner = Movie(tmdb_id=5, title="Other winner", media_type="movie")
    unfinished_winner = Movie(tmdb_id=6, title="Unfinished winner", media_type="movie")
    co_winner = Movie(tmdb_id=7, title="Co-winner", media_type="movie")
    db_session.add_all([liked, weak, winner, elsewhere, other_winner, unfinished_winner, co_winner])
    await db_session.flush()
    await _score(db_session, await _group_movie(db_session, group, liked), user, 8)
    await _score(db_session, await _group_movie(db_session, group, weak), user, 6)
    await _score(db_session, await _group_movie(db_session, other_group, elsewhere), user, 9)
    db_session.add_all(
        [
            Lobby(
                type="group",
                group_id=group.id,
                status="finished",
                pool=[],
                finalists=[],
                version=0,
                winner_movie_ids=[winner.id, co_winner.id],
            ),
            Lobby(
                type="group",
                group_id=other_group.id,
                status="finished",
                pool=[],
                finalists=[],
                version=0,
                winner_movie_ids=[other_winner.id],
            ),
            Lobby(
                type="group",
                group_id=group.id,
                status="playing",
                pool=[],
                finalists=[],
                version=0,
                winner_movie_ids=[unfinished_winner.id],
            ),
        ]
    )
    await db_session.flush()

    assert await taste_movie_ids(db_session, group.id) == sorted([liked.id, winner.id, co_winner.id])


@pytest.mark.parametrize("winner_count", [0, 1, 3])
async def test_taste_movie_ids_include_every_finished_lobby_winner(
    db_session: AsyncSession,
    winner_count: int,
) -> None:
    group = Group(name="Friday Film Club")
    winners = [Movie(tmdb_id=200 + index, title=f"Winner {index}", media_type="movie") for index in range(winner_count)]
    db_session.add_all([group, *winners])
    await db_session.flush()
    db_session.add(
        Lobby(
            type="group",
            group_id=group.id,
            status="finished",
            pool=[],
            finalists=[movie.id for movie in winners],
            winner_movie_ids=[movie.id for movie in winners],
            version=0,
        )
    )
    await db_session.flush()

    assert await taste_movie_ids(db_session, group.id) == [movie.id for movie in winners]


async def test_taste_centroid_averages_active_embeddings(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    other_group = Group(name="Other Club")
    user = User(username="alice", password_hash="unused")
    db_session.add_all([group, other_group, user])
    await db_session.flush()
    await _join(db_session, group, user)
    await _join(db_session, other_group, user)
    first = Movie(tmdb_id=10, title="First", media_type="movie")
    second = Movie(tmdb_id=11, title="Second", media_type="movie")
    weak = Movie(tmdb_id=12, title="Weak", media_type="movie")
    elsewhere = Movie(tmdb_id=13, title="Elsewhere", media_type="movie")
    db_session.add_all([first, second, weak, elsewhere])
    await db_session.flush()
    await _score(db_session, await _group_movie(db_session, group, first), user, 8)
    await _score(db_session, await _group_movie(db_session, group, second), user, 9)
    await _score(db_session, await _group_movie(db_session, group, weak), user, 5)
    await _score(db_session, await _group_movie(db_session, other_group, elsewhere), user, 9)
    db_session.add_all(
        [
            _embedding(first.id, _vector(1.0, 0.0), test_settings),
            _embedding(second.id, _vector(0.0, 1.0), test_settings),
            _embedding(weak.id, _vector(0.0, 0.0, 1.0), test_settings),
            _embedding(elsewhere.id, _vector(1.0, 1.0), test_settings),
        ]
    )
    await db_session.flush()

    centroid = await taste_centroid(
        db_session,
        group.id,
        model=test_settings.embedding_model,
        model_digest=test_settings.embedding_model_digest,
    )

    assert centroid is not None
    assert centroid[:3] == pytest.approx([0.5, 0.5, 0.0])


async def test_taste_pool_excludes_watched_and_keeps_up_next(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    user = User(username="alice", password_hash="unused")
    db_session.add_all([group, user])
    await db_session.flush()
    await _join(db_session, group, user)
    liked = Movie(tmdb_id=20, title="Liked", media_type="movie")
    up_next = Movie(tmdb_id=21, title="Up next", media_type="movie")
    close = Movie(tmdb_id=22, title="Close", media_type="movie")
    far = Movie(tmdb_id=23, title="Far", media_type="movie")
    watched = Movie(tmdb_id=24, title="Watched", media_type="movie")
    adult = Movie(tmdb_id=25, title="Adult", media_type="movie", adult=True)
    wrong_model = Movie(tmdb_id=26, title="Wrong model", media_type="movie")
    wrong_digest = Movie(tmdb_id=27, title="Wrong digest", media_type="movie")
    wrong_dimensions = Movie(tmdb_id=28, title="Wrong dimensions", media_type="movie")
    db_session.add_all([liked, up_next, close, far, watched, adult, wrong_model, wrong_digest, wrong_dimensions])
    await db_session.flush()
    await _score(db_session, await _group_movie(db_session, group, liked), user, 8)
    await _group_movie(db_session, group, up_next, status="up_next")
    await _group_movie(db_session, group, watched)
    db_session.add_all(
        [
            _embedding(liked.id, _vector(1.0, 0.0), test_settings),
            _embedding(up_next.id, _vector(0.8, 0.2), test_settings),
            _embedding(close.id, _vector(0.9, 0.1), test_settings),
            _embedding(far.id, _vector(0.0, 1.0), test_settings),
            _embedding(watched.id, _vector(1.0, 0.0), test_settings),
            _embedding(adult.id, _vector(1.0, 0.0), test_settings),
            MovieEmbedding(
                movie_id=wrong_model.id,
                model="other-model",
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(1.0, 0.0),
            ),
            MovieEmbedding(
                movie_id=wrong_digest.id,
                model=test_settings.embedding_model,
                model_digest="other-digest",
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(1.0, 0.0),
            ),
            MovieEmbedding(
                movie_id=wrong_dimensions.id,
                model=test_settings.embedding_model,
                model_digest=test_settings.embedding_model_digest,
                dimensions=512,
                source_digest="test",
                embedding=_vector(1.0, 0.0),
            ),
        ]
    )
    await db_session.flush()

    selection = await select_normal_pool(
        db_session,
        group_id=group.id,
        size=2,
        model=test_settings.embedding_model,
        model_digest=test_settings.embedding_model_digest,
    )

    assert selection.strategy == rules.POOL_TASTE
    assert selection.movie_ids == [close.id, up_next.id]


async def test_tier_taste_ranking_excludes_ineligible_candidates(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    obscure = Movie(
        tmdb_id=40,
        title="Obscure",
        media_type="movie",
        status="Released",
        poster_path=None,
        vote_count=10,
        tmdb_score=9.0,
    )
    series = Movie(
        tmdb_id=41,
        title="Series",
        media_type="series",
        status="Released",
        poster_path="/poster.jpg",
        vote_count=99999,
        tmdb_score=9.9,
    )
    eligible = Movie(
        tmdb_id=42,
        title="Eligible",
        media_type="movie",
        status="Released",
        poster_path="/poster.jpg",
        vote_count=5000,
        tmdb_score=8.0,
    )
    db_session.add_all([obscure, series, eligible])
    await db_session.flush()
    db_session.add_all(
        [
            _embedding(obscure.id, _vector(1.0, 0.0), test_settings),
            _embedding(series.id, _vector(1.0, 0.0), test_settings),
            _embedding(eligible.id, _vector(0.9, 0.1), test_settings),
        ]
    )
    await db_session.flush()
    centroid = _vector(1.0, 0.0)

    tiered = await rank_by_centroid(
        db_session,
        centroid,
        exclude_movie_ids=(),
        size=3,
        model=test_settings.embedding_model,
        model_digest=test_settings.embedding_model_digest,
        pool_options=TIER_POOL_OPTIONS,
    )
    legacy = await rank_by_centroid(
        db_session,
        centroid,
        exclude_movie_ids=(),
        size=3,
        model=test_settings.embedding_model,
        model_digest=test_settings.embedding_model_digest,
    )

    assert tiered == [eligible.id]
    assert set(legacy) == {obscure.id, series.id, eligible.id}


async def test_tier_group_pool_taste_half_skips_ineligible_candidates(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    user = User(username="alice", password_hash="unused")
    db_session.add_all([group, user])
    await db_session.flush()
    await _join(db_session, group, user)
    liked = Movie(tmdb_id=50, title="Liked", media_type="movie", status="Released", poster_path="/poster.jpg")
    posterless = Movie(
        tmdb_id=51,
        title="Posterless",
        media_type="movie",
        status="Released",
        poster_path=None,
        vote_count=99999,
        tmdb_score=9.9,
    )
    close = Movie(
        tmdb_id=52,
        title="Close",
        media_type="movie",
        status="Released",
        poster_path="/poster.jpg",
        vote_count=5000,
        tmdb_score=8.0,
    )
    far = Movie(
        tmdb_id=53,
        title="Far",
        media_type="movie",
        status="Released",
        poster_path="/poster.jpg",
        vote_count=4000,
        tmdb_score=7.0,
    )
    db_session.add_all([liked, posterless, close, far])
    await db_session.flush()
    await _score(db_session, await _group_movie(db_session, group, liked), user, 8)
    db_session.add_all(
        [
            _embedding(liked.id, _vector(1.0, 0.0), test_settings),
            _embedding(posterless.id, _vector(1.0, 0.0), test_settings),
            _embedding(close.id, _vector(0.9, 0.1), test_settings),
            _embedding(far.id, _vector(0.0, 1.0), test_settings),
        ]
    )
    await db_session.flush()

    selection = await select_normal_pool(
        db_session,
        group_id=group.id,
        size=4,
        model=test_settings.embedding_model,
        model_digest=test_settings.embedding_model_digest,
        pool_options=TIER_POOL_OPTIONS,
    )

    assert selection.strategy == rules.POOL_TASTE
    assert selection.movie_ids == [close.id, far.id]


async def test_taste_pool_falls_back_to_diverse_popular_picks(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    db_session.add(group)
    await db_session.flush()
    drama = Movie(tmdb_id=30, title="Drama", media_type="movie", popularity=100, genres="Drama")
    comedy = Movie(tmdb_id=31, title="Comedy", media_type="movie", popularity=90, genres="Comedy")
    second_drama = Movie(tmdb_id=32, title="Second drama", media_type="movie", popularity=80, genres="Drama")
    horror = Movie(tmdb_id=33, title="Horror", media_type="movie", popularity=70, genres="Horror")
    watched = Movie(tmdb_id=34, title="Watched", media_type="movie", popularity=95, genres="Horror")
    adult = Movie(tmdb_id=35, title="Adult", media_type="movie", popularity=99, adult=True, genres="Drama")
    db_session.add_all([drama, comedy, second_drama, horror, watched, adult])
    await db_session.flush()
    await _group_movie(db_session, group, watched)

    selection = await select_normal_pool(
        db_session,
        group_id=group.id,
        size=3,
        model=test_settings.embedding_model,
        model_digest=test_settings.embedding_model_digest,
    )

    assert selection.strategy == rules.POOL_POPULAR
    assert selection.movie_ids == [drama.id, comedy.id, horror.id]


async def test_taste_pool_tops_up_with_diverse_popular_picks(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    user = User(username="alice", password_hash="unused")
    db_session.add_all([group, user])
    await db_session.flush()
    await _join(db_session, group, user)
    liked = Movie(tmdb_id=40, title="Liked", media_type="movie")
    close = Movie(tmdb_id=41, title="Close", media_type="movie", popularity=100, genres="Drama")
    same_genre = Movie(tmdb_id=42, title="Same genre", media_type="movie", popularity=60, genres="Drama")
    popular = Movie(tmdb_id=43, title="Popular", media_type="movie", popularity=50, genres="Drama")
    other_genre = Movie(tmdb_id=44, title="Other genre", media_type="movie", popularity=30, genres="Comedy")
    also_popular = Movie(tmdb_id=45, title="Also popular", media_type="movie", popularity=40, genres="Comedy")
    db_session.add_all([liked, close, same_genre, popular, other_genre, also_popular])
    await db_session.flush()
    await _score(db_session, await _group_movie(db_session, group, liked), user, 8)
    db_session.add_all(
        [
            _embedding(liked.id, _vector(1.0, 0.0), test_settings),
            _embedding(close.id, _vector(0.9, 0.1), test_settings),
        ]
    )
    await db_session.flush()

    selection = await select_normal_pool(
        db_session,
        group_id=group.id,
        size=3,
        model=test_settings.embedding_model,
        model_digest=test_settings.embedding_model_digest,
    )

    assert selection.strategy == rules.POOL_TASTE
    assert selection.movie_ids == [close.id, same_genre.id, also_popular.id]
    assert len(set(selection.movie_ids)) == len(selection.movie_ids)


async def test_taste_signals_require_active_membership(db_session: AsyncSession) -> None:
    group = Group(name="Friday Film Club")
    user = User(username="alice", password_hash="unused")
    db_session.add_all([group, user])
    await db_session.flush()
    membership = GroupMembership(group_id=group.id, user_id=user.id)
    db_session.add(membership)
    movie = Movie(tmdb_id=60, title="Liked", media_type="movie")
    db_session.add(movie)
    await db_session.flush()
    await _score(db_session, await _group_movie(db_session, group, movie), user, 9)

    assert await taste_movie_ids(db_session, group.id) == [movie.id]

    await db_session.delete(membership)
    await db_session.flush()

    assert await taste_movie_ids(db_session, group.id) == []


async def test_taste_signals_include_the_score_boundary(db_session: AsyncSession) -> None:
    group = Group(name="Friday Film Club")
    user = User(username="alice", password_hash="unused")
    db_session.add_all([group, user])
    await db_session.flush()
    await _join(db_session, group, user)
    boundary = Movie(tmdb_id=61, title="Boundary", media_type="movie")
    below = Movie(tmdb_id=62, title="Below", media_type="movie")
    db_session.add_all([boundary, below])
    await db_session.flush()
    await _score(db_session, await _group_movie(db_session, group, boundary), user, 7)
    await _score(db_session, await _group_movie(db_session, group, below), user, 6)

    assert await taste_movie_ids(db_session, group.id) == [boundary.id]


async def test_centroid_ignores_wrong_model_digest_and_dimensions(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    user = User(username="alice", password_hash="unused")
    db_session.add_all([group, user])
    await db_session.flush()
    await _join(db_session, group, user)
    first = Movie(tmdb_id=63, title="First", media_type="movie")
    second = Movie(tmdb_id=64, title="Second", media_type="movie")
    wrong_dimensions = Movie(tmdb_id=65, title="Wrong dimensions", media_type="movie")
    db_session.add_all([first, second, wrong_dimensions])
    await db_session.flush()
    await _score(db_session, await _group_movie(db_session, group, first), user, 8)
    await _score(db_session, await _group_movie(db_session, group, second), user, 8)
    await _score(db_session, await _group_movie(db_session, group, wrong_dimensions), user, 8)
    db_session.add_all(
        [
            _embedding(first.id, _vector(1.0, 0.0), test_settings),
            _embedding(second.id, _vector(0.0, 1.0), test_settings),
            MovieEmbedding(
                movie_id=first.id,
                model="other-model",
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(1.0, 1.0),
            ),
            MovieEmbedding(
                movie_id=second.id,
                model=test_settings.embedding_model,
                model_digest="other-digest",
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(1.0, 1.0),
            ),
            MovieEmbedding(
                movie_id=wrong_dimensions.id,
                model=test_settings.embedding_model,
                model_digest=test_settings.embedding_model_digest,
                dimensions=512,
                source_digest="test",
                embedding=_vector(0.0, 0.0, 1.0),
            ),
        ]
    )
    await db_session.flush()

    centroid = await taste_centroid(
        db_session,
        group.id,
        model=test_settings.embedding_model,
        model_digest=test_settings.embedding_model_digest,
    )

    assert centroid is not None
    assert centroid[:3] == pytest.approx([0.5, 0.5, 0.0])


async def test_taste_pool_falls_back_when_signals_have_no_embeddings(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    user = User(username="alice", password_hash="unused")
    db_session.add_all([group, user])
    await db_session.flush()
    await _join(db_session, group, user)
    liked = Movie(tmdb_id=66, title="Liked", media_type="movie")
    candidate = Movie(tmdb_id=67, title="Candidate", media_type="movie", popularity=50, genres="Drama")
    db_session.add_all([liked, candidate])
    await db_session.flush()
    await _score(db_session, await _group_movie(db_session, group, liked), user, 8)

    selection = await select_normal_pool(
        db_session,
        group_id=group.id,
        size=1,
        model=test_settings.embedding_model,
        model_digest=test_settings.embedding_model_digest,
    )

    assert selection.strategy == rules.POOL_POPULAR
    assert selection.movie_ids == [candidate.id]


async def test_taste_pool_uses_the_default_size(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    user = User(username="alice", password_hash="unused")
    db_session.add_all([group, user])
    await db_session.flush()
    await _join(db_session, group, user)
    liked = Movie(tmdb_id=68, title="Liked", media_type="movie")
    db_session.add(liked)
    await db_session.flush()
    await _score(db_session, await _group_movie(db_session, group, liked), user, 8)
    db_session.add(_embedding(liked.id, _vector(1.0, 0.0), test_settings))
    for index in range(30):
        candidate = Movie(tmdb_id=800 + index, title=f"Candidate {index}", media_type="movie")
        db_session.add(candidate)
        await db_session.flush()
        db_session.add(_embedding(candidate.id, _vector(0.9, 0.1), test_settings))
    await db_session.flush()

    selection = await select_normal_pool(
        db_session,
        group_id=group.id,
        model=test_settings.embedding_model,
        model_digest=test_settings.embedding_model_digest,
    )

    assert selection.strategy == rules.POOL_TASTE
    assert len(selection.movie_ids) == rules.POOL_SIZE


async def test_group_pool_uses_taste_history_by_default(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    user = User(username="alice", password_hash="unused")
    db_session.add_all([group, user])
    await db_session.flush()
    await _join(db_session, group, user)
    liked = Movie(tmdb_id=73, title="Liked", media_type="movie")
    candidate = Movie(tmdb_id=74, title="Candidate", media_type="movie")
    db_session.add_all([liked, candidate])
    await db_session.flush()
    await _score(db_session, await _group_movie(db_session, group, liked), user, 8)
    db_session.add_all(
        [
            _embedding(liked.id, _vector(1.0, 0.0), test_settings),
            _embedding(candidate.id, _vector(0.9, 0.1), test_settings),
        ]
    )
    await db_session.flush()

    selection = await select_normal_pool(
        db_session,
        group_id=group.id,
        model=test_settings.embedding_model,
        model_digest=test_settings.embedding_model_digest,
    )

    assert selection.strategy == rules.POOL_TASTE
    assert selection.movie_ids == [candidate.id]


async def test_popular_pool_keeps_pure_popularity_order(db_session: AsyncSession) -> None:
    first = Movie(tmdb_id=69, title="First", media_type="movie", popularity=100, genres="Drama")
    second = Movie(tmdb_id=70, title="Second", media_type="movie", popularity=90, genres="Drama")
    third = Movie(tmdb_id=71, title="Third", media_type="movie", popularity=80, genres="Comedy")
    adult = Movie(tmdb_id=72, title="Adult", media_type="movie", popularity=200, adult=True, genres="Drama")
    excluded = Movie(tmdb_id=75, title="Excluded", media_type="movie", popularity=300, genres="Drama")
    db_session.add_all([first, second, third, adult, excluded])
    await db_session.flush()
    exclude = {excluded.id}

    popular = await popular_pool(db_session, exclude_movie_ids=exclude, size=3)
    diverse = await diverse_popular_pool(db_session, exclude_movie_ids=exclude, size=3)

    assert popular == [first.id, second.id, third.id]
    assert diverse == [first.id, third.id, second.id]
    assert excluded.id not in popular
    assert excluded.id not in diverse


async def test_random_pool_seed_is_reproducible(db_session: AsyncSession) -> None:
    movies = [Movie(tmdb_id=900 + index, title=f"Film {index}", media_type="movie") for index in range(10)]
    adult = Movie(tmdb_id=910, title="Adult", media_type="movie", adult=True)
    db_session.add_all([*movies, adult])
    await db_session.flush()
    excluded = movies[0]
    eligible = [movie.id for movie in movies[1:]]

    first = await random_pool(db_session, exclude_movie_ids={excluded.id}, size=3, seed=7)
    second = await random_pool(db_session, exclude_movie_ids={excluded.id}, size=3, seed=7)

    assert first == second
    assert len(first) == 3
    assert first != eligible[:3]
    assert excluded.id not in first
    assert adult.id not in first


async def test_watched_movie_ids_keep_up_next_films(db_session: AsyncSession) -> None:
    group = Group(name="Friday Film Club")
    db_session.add(group)
    await db_session.flush()
    up_next = Movie(tmdb_id=50, title="Up next", media_type="movie")
    watched = Movie(tmdb_id=51, title="Watched", media_type="movie")
    db_session.add_all([up_next, watched])
    await db_session.flush()
    await _group_movie(db_session, group, up_next, status="up_next")
    await _group_movie(db_session, group, watched)

    assert await watched_movie_ids(db_session, group.id) == {watched.id}


@pytest.mark.parametrize(
    ("genres", "expected"),
    [
        ([], 0.0),
        ([["Drama"], ["Drama"]], 0.0),
        ([["Drama"], ["Comedy"]], 1.0),
        ([["Drama"], ["Comedy"], ["Horror"], ["Drama"]], 0.75),
    ],
)
def test_genre_diversity(genres: list[list[str]], expected: float) -> None:
    assert genre_diversity(genres) == pytest.approx(expected)


async def test_external_blend_weight_reorders_tier_popular_pool(db_session: AsyncSession) -> None:
    loved_elsewhere = Movie(
        tmdb_id=71,
        title="Evergreen Favourite",
        media_type="movie",
        status="Released",
        poster_path="/a.jpg",
        adult=False,
        vote_count=5000,
        tmdb_score=8.0,
        popularity=50.0,
        genres_arr=["Drama"],
        external_score=5.0,
    )
    loved_externally = Movie(
        tmdb_id=72,
        title="External Darling",
        media_type="movie",
        status="Released",
        poster_path="/b.jpg",
        adult=False,
        vote_count=5000,
        tmdb_score=7.0,
        popularity=40.0,
        genres_arr=["Drama"],
        external_score=9.5,
    )
    db_session.add_all([loved_elsewhere, loved_externally])
    await db_session.flush()

    evergreen_only = await diverse_popular_pool(
        db_session,
        exclude_movie_ids=(),
        size=2,
        pool_options=PoolOptions(deck_tier_enabled=True),
    )
    blended = await diverse_popular_pool(
        db_session,
        exclude_movie_ids=(),
        size=2,
        pool_options=PoolOptions(deck_tier_enabled=True, external_blend_weight=1.0),
    )

    assert evergreen_only == [loved_elsewhere.id, loved_externally.id]
    assert blended == [loved_externally.id, loved_elsewhere.id]


async def test_external_blend_weight_crossover_pins_the_convex_formula(
    db_session: AsyncSession,
) -> None:
    evergreen_leader = Movie(
        tmdb_id=81,
        title="Evergreen Leader",
        media_type="movie",
        status="Released",
        poster_path="/a.jpg",
        adult=False,
        vote_count=1000,
        tmdb_score=9.0,
        popularity=10.0,
        genres_arr=["Drama"],
        external_score=4.0,
    )
    external_leader = Movie(
        tmdb_id=82,
        title="External Leader",
        media_type="movie",
        status="Released",
        poster_path="/b.jpg",
        adult=False,
        vote_count=1000,
        tmdb_score=7.0,
        popularity=10.0,
        genres_arr=["Drama"],
        external_score=10.0,
    )
    db_session.add_all([evergreen_leader, external_leader])
    await db_session.flush()

    crossover = await diverse_popular_pool(
        db_session,
        exclude_movie_ids=(),
        size=2,
        pool_options=PoolOptions(deck_tier_enabled=True, external_blend_weight=0.15),
    )

    assert crossover == [external_leader.id, evergreen_leader.id]


async def test_external_blend_missing_score_falls_back_to_evergreen(db_session: AsyncSession) -> None:
    missing_external = Movie(
        tmdb_id=91,
        title="No External Data",
        media_type="movie",
        status="Released",
        poster_path="/a.jpg",
        adult=False,
        vote_count=10000,
        tmdb_score=10.0,
        popularity=10.0,
        genres_arr=["Drama"],
        external_score=None,
    )
    strong_external = Movie(
        tmdb_id=92,
        title="Strong External",
        media_type="movie",
        status="Released",
        poster_path="/b.jpg",
        adult=False,
        vote_count=1000,
        tmdb_score=7.0,
        popularity=10.0,
        genres_arr=["Drama"],
        external_score=9.0,
    )
    db_session.add_all([missing_external, strong_external])
    await db_session.flush()
    missing_id, strong_id = missing_external.id, strong_external.id

    blended = await diverse_popular_pool(
        db_session,
        exclude_movie_ids=(),
        size=2,
        pool_options=PoolOptions(deck_tier_enabled=True, external_blend_weight=1.0),
    )

    assert blended == [missing_id, strong_id]


@pytest.mark.parametrize("weight", [-0.1, 1.5])
async def test_external_blend_weight_outside_range_is_rejected(db_session: AsyncSession, weight: float) -> None:
    with pytest.raises(ValueError, match="external_blend_weight"):
        await diverse_popular_pool(
            db_session,
            exclude_movie_ids=(),
            size=2,
            pool_options=PoolOptions(deck_tier_enabled=True, external_blend_weight=weight),
        )
