from uuid import uuid4

import pytest
from sqlalchemy import event, inspect
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.domain.lobby import rules
from app.models.embedding import MovieEmbedding
from app.models.group import Group, GroupMembership, GroupMovie
from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyIdea, LobbyParticipant
from app.models.movie import Movie
from app.models.personal import GuestSeenEntry, PersonalEntry
from app.models.user import User
from app.services.embeddings import EMBED_DIMENSIONS
from app.services.lobby_pool import seated_user_ids, select_idea_pool, select_lobby_pool, select_normal_pool
from app.services.recommendations import (
    TIER_POOL_OPTIONS,
    PoolConfig,
    PoolOptions,
    active_group_member_ids,
    blend_taste_vectors,
    diverse_popular_pool,
    genre_diversity,
    group_lobby_excluded_movie_ids,
    group_taste_vector,
    member_average_vector,
    popular_pool,
    random_pool,
    rank_by_centroid,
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


async def test_group_taste_vector_averages_active_embeddings(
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

    centroid = await group_taste_vector(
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
        pool_config=PoolConfig(model=test_settings.embedding_model, model_digest=test_settings.embedding_model_digest),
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
        pool_config=PoolConfig(
            model=test_settings.embedding_model,
            model_digest=test_settings.embedding_model_digest,
            pool_options=TIER_POOL_OPTIONS,
        ),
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
        pool_config=PoolConfig(model=test_settings.embedding_model, model_digest=test_settings.embedding_model_digest),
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
        pool_config=PoolConfig(model=test_settings.embedding_model, model_digest=test_settings.embedding_model_digest),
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


async def test_group_taste_vector_ignores_wrong_model_digest_and_dimensions(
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

    centroid = await group_taste_vector(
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
        pool_config=PoolConfig(model=test_settings.embedding_model, model_digest=test_settings.embedding_model_digest),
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
        pool_config=PoolConfig(model=test_settings.embedding_model, model_digest=test_settings.embedding_model_digest),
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
        pool_config=PoolConfig(model=test_settings.embedding_model, model_digest=test_settings.embedding_model_digest),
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


async def test_member_taste_vector_uses_watched_scores_at_or_above_seven(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    user = User(username="alice", password_hash="unused")
    boundary = Movie(tmdb_id=2001, title="Boundary", media_type="movie")
    below = Movie(tmdb_id=2002, title="Below", media_type="movie")
    seen = Movie(tmdb_id=2003, title="Seen", media_type="movie")
    wanted = Movie(tmdb_id=2004, title="Wanted", media_type="movie")
    db_session.add_all([user, boundary, below, seen, wanted])
    await db_session.flush()
    db_session.add_all(
        [
            PersonalEntry(user_id=user.id, movie_id=boundary.id, status="watched", score=7),
            PersonalEntry(user_id=user.id, movie_id=below.id, status="watched", score=6),
            PersonalEntry(user_id=user.id, movie_id=seen.id, status="seen", score=None),
            PersonalEntry(user_id=user.id, movie_id=wanted.id, status="want_to_watch", score=None),
            _embedding(boundary.id, _vector(1.0, 0.0), test_settings),
            _embedding(below.id, _vector(0.0, 1.0), test_settings),
            _embedding(seen.id, _vector(0.0, 0.0, 1.0), test_settings),
            _embedding(wanted.id, _vector(0.0, 0.0, 0.0, 1.0), test_settings),
        ]
    )
    await db_session.flush()

    vector = await member_average_vector(
        db_session,
        [user.id],
        model=test_settings.embedding_model,
        model_digest=test_settings.embedding_model_digest,
    )

    assert vector is not None
    assert vector[:4] == pytest.approx([1.0, 0.0, 0.0, 0.0])


async def test_member_taste_vector_skips_missing_and_mismatched_embeddings(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    user = User(username="alice", password_hash="unused")
    matched = Movie(tmdb_id=2011, title="Matched", media_type="movie")
    missing = Movie(tmdb_id=2012, title="Missing", media_type="movie")
    wrong_digest = Movie(tmdb_id=2013, title="Wrong digest", media_type="movie")
    wrong_model = Movie(tmdb_id=2014, title="Wrong model", media_type="movie")
    db_session.add_all([user, matched, missing, wrong_digest, wrong_model])
    await db_session.flush()
    db_session.add_all(
        [
            PersonalEntry(user_id=user.id, movie_id=matched.id, status="watched", score=8),
            PersonalEntry(user_id=user.id, movie_id=missing.id, status="watched", score=8),
            PersonalEntry(user_id=user.id, movie_id=wrong_digest.id, status="watched", score=8),
            PersonalEntry(user_id=user.id, movie_id=wrong_model.id, status="watched", score=8),
            _embedding(matched.id, _vector(0.6, 0.8), test_settings),
            MovieEmbedding(
                movie_id=wrong_digest.id,
                model=test_settings.embedding_model,
                model_digest="other-digest",
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(1.0, 0.0),
            ),
            MovieEmbedding(
                movie_id=wrong_model.id,
                model="other-model",
                model_digest=test_settings.embedding_model_digest,
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(0.0, 1.0),
            ),
        ]
    )
    await db_session.flush()

    vector = await member_average_vector(
        db_session,
        [user.id],
        model=test_settings.embedding_model,
        model_digest=test_settings.embedding_model_digest,
    )
    missing_only = User(username="bob", password_hash="unused")
    db_session.add(missing_only)
    await db_session.flush()
    db_session.add(PersonalEntry(user_id=missing_only.id, movie_id=missing.id, status="watched", score=9))
    await db_session.flush()

    assert vector is not None
    assert vector[:3] == pytest.approx([0.6, 0.8, 0.0])
    assert (
        await member_average_vector(
            db_session,
            [missing_only.id],
            model=test_settings.embedding_model,
            model_digest=test_settings.embedding_model_digest,
        )
        is None
    )


async def test_member_average_weights_members_equally(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    alice = User(username="alice", password_hash="unused")
    bob = User(username="bob", password_hash="unused")
    carol = User(username="carol", password_hash="unused")
    inactive = User(username="inactive", password_hash="unused", is_active=False)
    db_session.add_all([group, alice, bob, carol, inactive])
    await db_session.flush()
    for user in (alice, bob, carol, inactive):
        await _join(db_session, group, user)
    first = Movie(tmdb_id=2021, title="Alice one", media_type="movie")
    second = Movie(tmdb_id=2022, title="Alice two", media_type="movie")
    third = Movie(tmdb_id=2023, title="Bob", media_type="movie")
    fourth = Movie(tmdb_id=2024, title="Inactive", media_type="movie")
    unseen = Movie(tmdb_id=2025, title="Carol seen", media_type="movie")
    db_session.add_all([first, second, third, fourth, unseen])
    await db_session.flush()
    db_session.add_all(
        [
            PersonalEntry(user_id=alice.id, movie_id=first.id, status="watched", score=8),
            PersonalEntry(user_id=alice.id, movie_id=second.id, status="watched", score=9),
            PersonalEntry(user_id=bob.id, movie_id=third.id, status="watched", score=7),
            PersonalEntry(user_id=carol.id, movie_id=unseen.id, status="seen", score=None),
            PersonalEntry(user_id=inactive.id, movie_id=fourth.id, status="watched", score=10),
            _embedding(first.id, _vector(1.0, 0.0), test_settings),
            _embedding(second.id, _vector(1.0, 0.0), test_settings),
            _embedding(third.id, _vector(0.0, 1.0), test_settings),
            _embedding(fourth.id, _vector(0.0, 0.0, 1.0), test_settings),
            _embedding(unseen.id, _vector(0.0, 0.0, 0.0, 1.0), test_settings),
        ]
    )
    await db_session.flush()

    member_ids = await active_group_member_ids(db_session, group.id)
    embedding_queries: list[str] = []

    def count_queries(
        connection: object,
        cursor: object,
        statement: str,
        parameters: object,
        context: object,
        executemany: bool,
    ) -> None:
        lowered = statement.lower()
        if "personal_entries" in lowered and "movie_embeddings" in lowered:
            embedding_queries.append(statement)

    event.listen(db_session.bind.sync_engine, "before_cursor_execute", count_queries)
    try:
        vector = await member_average_vector(
            db_session,
            member_ids,
            model=test_settings.embedding_model,
            model_digest=test_settings.embedding_model_digest,
        )
    finally:
        event.remove(db_session.bind.sync_engine, "before_cursor_execute", count_queries)

    assert member_ids == sorted([alice.id, bob.id, carol.id])
    assert len(embedding_queries) == 1
    assert vector is not None
    assert vector[:4] == pytest.approx([0.5, 0.5, 0.0, 0.0])


def test_blend_taste_vectors_covers_switches_and_fallbacks() -> None:
    group = [1.0, 0.0]
    member = [0.0, 1.0]

    both = blend_taste_vectors(group, member, use_group_taste=True, use_member_taste=True)
    group_only = blend_taste_vectors(group, member, use_group_taste=True, use_member_taste=False)
    member_only = blend_taste_vectors(group, member, use_group_taste=False, use_member_taste=True)
    neither = blend_taste_vectors(group, member, use_group_taste=False, use_member_taste=False)
    member_fallback = blend_taste_vectors(None, member, use_group_taste=True, use_member_taste=True)
    group_fallback = blend_taste_vectors(group, None, use_group_taste=True, use_member_taste=True)

    assert both is not None
    assert both == pytest.approx([2 / 3, 1 / 3])
    assert group_only == group
    assert member_only == member
    assert neither is None
    assert member_fallback == member
    assert group_fallback == group


async def _switch_group_fixture(
    db_session: AsyncSession,
    test_settings: Settings,
    *,
    with_group_signal: bool = True,
    with_member_signal: bool = True,
) -> tuple[Group, Movie, Movie, Movie, Movie, Movie, Movie, Movie]:
    group = Group(name="Friday Film Club")
    alice = User(username="alice", password_hash="unused")
    db_session.add_all([group, alice])
    await db_session.flush()
    await _join(db_session, group, alice)
    winner = Movie(tmdb_id=2101, title="Winner", media_type="movie", adult=False)
    personal = Movie(tmdb_id=2102, title="Personal", media_type="movie", adult=False)
    group_close = Movie(
        tmdb_id=2103,
        title="Group close",
        media_type="movie",
        adult=False,
        popularity=10,
    )
    member_close = Movie(
        tmdb_id=2104,
        title="Member close",
        media_type="movie",
        adult=False,
        popularity=20,
    )
    blend_close = Movie(
        tmdb_id=2105,
        title="Blend close",
        media_type="movie",
        adult=False,
        popularity=30,
    )
    up_next = Movie(
        tmdb_id=2106,
        title="Up next",
        media_type="movie",
        adult=False,
        popularity=40,
    )
    db_session.add_all([winner, group_close, member_close, blend_close, up_next, personal])
    await db_session.flush()
    if with_group_signal:
        db_session.add_all(
            [
                GroupMovie(group_id=group.id, movie_id=winner.id, status="watched"),
                Lobby(
                    type="group",
                    group_id=group.id,
                    status="finished",
                    pool=[],
                    finalists=[],
                    version=0,
                    winner_movie_ids=[winner.id],
                ),
                _embedding(winner.id, _vector(1.0, 0.0), test_settings),
            ]
        )
    if with_member_signal:
        db_session.add_all(
            [
                PersonalEntry(user_id=alice.id, movie_id=personal.id, status="watched", score=8),
                _embedding(personal.id, _vector(0.0, 1.0), test_settings),
            ]
        )
    db_session.add_all(
        [
            GroupMovie(group_id=group.id, movie_id=up_next.id, status="up_next"),
            _embedding(group_close.id, _vector(1.0, 0.0), test_settings),
            _embedding(member_close.id, _vector(0.0, 1.0), test_settings),
            _embedding(blend_close.id, _vector(2 / 3, 1 / 3), test_settings),
        ]
    )
    await db_session.flush()
    return group, winner, personal, group_close, member_close, blend_close, up_next, alice


async def test_group_lobby_exclusions_include_watched_and_member_scored_group_films(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group, winner, personal, _group_close, _member_close, _blend_close, up_next, alice = await _switch_group_fixture(
        db_session, test_settings
    )
    bob = User(username="bob", password_hash="unused")
    outsider = User(username="outsider", password_hash="unused")
    inactive = User(username="inactive", password_hash="unused", is_active=False)
    seen_movie = Movie(tmdb_id=2107, title="Personal seen", media_type="movie", adult=False, popularity=5.0)
    scored_up_next = Movie(tmdb_id=2109, title="Scored up next", media_type="movie", adult=False, popularity=6.0)
    group_watched = Movie(tmdb_id=2108, title="Group watched", media_type="movie", adult=False, popularity=1.0)
    outsider_scored = Movie(tmdb_id=2110, title="Outsider scored", media_type="movie", adult=False, popularity=7.0)
    inactive_scored = Movie(tmdb_id=2114, title="Inactive scored", media_type="movie", adult=False, popularity=8.0)
    db_session.add_all(
        [bob, outsider, inactive, seen_movie, scored_up_next, group_watched, outsider_scored, inactive_scored]
    )
    await db_session.flush()
    await _join(db_session, group, bob)
    await _join(db_session, group, inactive)
    db_session.add_all(
        [
            GroupMovie(group_id=group.id, movie_id=seen_movie.id, status="up_next"),
            GroupMovie(group_id=group.id, movie_id=scored_up_next.id, status="up_next"),
            GroupMovie(group_id=group.id, movie_id=group_watched.id, status="watched"),
            GroupMovie(group_id=group.id, movie_id=outsider_scored.id, status="up_next"),
            GroupMovie(group_id=group.id, movie_id=inactive_scored.id, status="up_next"),
            PersonalEntry(user_id=alice.id, movie_id=seen_movie.id, status="seen"),
            PersonalEntry(user_id=alice.id, movie_id=scored_up_next.id, status="watched", score=6),
            PersonalEntry(user_id=alice.id, movie_id=group_watched.id, status="watched", score=9),
            PersonalEntry(user_id=outsider.id, movie_id=outsider_scored.id, status="watched", score=9),
            PersonalEntry(user_id=inactive.id, movie_id=inactive_scored.id, status="watched", score=9),
            _embedding(scored_up_next.id, _vector(1.0, 0.0), test_settings),
            _embedding(group_watched.id, _vector(1.0, 0.0), test_settings),
        ]
    )
    await db_session.flush()

    assert await group_lobby_excluded_movie_ids(db_session, group.id) == {
        winner.id,
        scored_up_next.id,
        group_watched.id,
    }

    selection = await select_normal_pool(
        db_session,
        group_id=group.id,
        size=20,
        use_group_taste=False,
        use_member_taste=False,
        pool_config=PoolConfig(model=test_settings.embedding_model, model_digest=test_settings.embedding_model_digest),
    )

    assert selection.strategy == rules.POOL_POPULAR
    assert personal.id in selection.movie_ids
    assert seen_movie.id in selection.movie_ids
    assert up_next.id in selection.movie_ids
    assert outsider_scored.id in selection.movie_ids
    assert inactive_scored.id in selection.movie_ids
    assert scored_up_next.id not in selection.movie_ids
    assert group_watched.id not in selection.movie_ids
    assert winner.id not in selection.movie_ids

    taste_selection = await select_normal_pool(
        db_session,
        group_id=group.id,
        size=2,
        use_group_taste=True,
        use_member_taste=True,
        pool_config=PoolConfig(model=test_settings.embedding_model, model_digest=test_settings.embedding_model_digest),
    )

    assert taste_selection.strategy == rules.POOL_TASTE
    assert scored_up_next.id not in taste_selection.movie_ids
    assert group_watched.id not in taste_selection.movie_ids
    assert winner.id not in taste_selection.movie_ids


@pytest.mark.parametrize(
    ("use_group_taste", "use_member_taste", "expected_first"),
    [
        (True, True, "blend"),
        (True, False, "group"),
        (False, True, "member"),
    ],
)
async def test_group_pool_applies_switch_combinations(
    db_session: AsyncSession,
    test_settings: Settings,
    use_group_taste: bool,
    use_member_taste: bool,
    expected_first: str,
) -> None:
    group, _winner, _personal, group_close, member_close, blend_close, _up_next, _alice = await _switch_group_fixture(
        db_session, test_settings
    )

    selection = await select_normal_pool(
        db_session,
        group_id=group.id,
        size=2,
        use_group_taste=use_group_taste,
        use_member_taste=use_member_taste,
        pool_config=PoolConfig(model=test_settings.embedding_model, model_digest=test_settings.embedding_model_digest),
    )

    expected = {"blend": blend_close, "group": group_close, "member": member_close}[expected_first]
    assert selection.strategy == rules.POOL_TASTE
    assert selection.movie_ids[0] == expected.id


async def test_group_pool_both_switches_off_uses_diverse_popular_and_exclusions(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group, winner, _personal, _group_close, _member_close, _blend_close, up_next, _alice = await _switch_group_fixture(
        db_session, test_settings
    )

    selection = await select_normal_pool(
        db_session,
        group_id=group.id,
        size=2,
        use_group_taste=False,
        use_member_taste=False,
        pool_config=PoolConfig(model=test_settings.embedding_model, model_digest=test_settings.embedding_model_digest),
    )

    assert selection.strategy == rules.POOL_POPULAR
    assert selection.movie_ids[0] == up_next.id
    assert winner.id not in selection.movie_ids


@pytest.mark.parametrize(
    ("with_group_signal", "with_member_signal", "expected_first", "expected_strategy"),
    [
        (True, False, "group", rules.POOL_TASTE),
        (False, True, "member", rules.POOL_TASTE),
        (False, False, "up_next", rules.POOL_POPULAR),
    ],
)
async def test_group_pool_uses_one_usable_vector_or_falls_back_to_popular(
    db_session: AsyncSession,
    test_settings: Settings,
    with_group_signal: bool,
    with_member_signal: bool,
    expected_first: str,
    expected_strategy: str,
) -> None:
    group, _winner, _personal, group_close, member_close, _blend_close, up_next, _alice = await _switch_group_fixture(
        db_session,
        test_settings,
        with_group_signal=with_group_signal,
        with_member_signal=with_member_signal,
    )

    selection = await select_normal_pool(
        db_session,
        group_id=group.id,
        size=2,
        use_group_taste=True,
        use_member_taste=True,
        pool_config=PoolConfig(model=test_settings.embedding_model, model_digest=test_settings.embedding_model_digest),
    )

    expected = {"group": group_close, "member": member_close, "up_next": up_next}[expected_first]
    assert selection.strategy == expected_strategy
    assert selection.movie_ids[0] == expected.id


async def test_group_pool_falls_back_when_embeddings_are_missing_or_mismatched(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    alice = User(username="alice", password_hash="unused")
    winner = Movie(tmdb_id=2111, title="Winner", media_type="movie", adult=False)
    personal = Movie(tmdb_id=2112, title="Personal", media_type="movie", adult=False)
    candidate = Movie(tmdb_id=2113, title="Candidate", media_type="movie", adult=False, popularity=5)
    db_session.add_all([group, alice, winner, personal, candidate])
    await db_session.flush()
    await _join(db_session, group, alice)
    db_session.add_all(
        [
            Lobby(
                type="group",
                group_id=group.id,
                status="finished",
                pool=[],
                finalists=[],
                version=0,
                winner_movie_ids=[winner.id],
            ),
            PersonalEntry(user_id=alice.id, movie_id=personal.id, status="watched", score=9),
            MovieEmbedding(
                movie_id=winner.id,
                model=test_settings.embedding_model,
                model_digest="other-digest",
                dimensions=EMBED_DIMENSIONS,
                source_digest="test",
                embedding=_vector(1.0, 0.0),
            ),
            _embedding(candidate.id, _vector(1.0, 0.0), test_settings),
        ]
    )
    await db_session.flush()

    selection = await select_normal_pool(
        db_session,
        group_id=group.id,
        size=1,
        pool_config=PoolConfig(model=test_settings.embedding_model, model_digest=test_settings.embedding_model_digest),
    )

    assert selection.strategy == rules.POOL_POPULAR
    assert selection.movie_ids == [candidate.id]


async def test_group_idea_fill_uses_current_taste_switches(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group, _winner, _personal, group_close, member_close, blend_close, up_next, alice = await _switch_group_fixture(
        db_session, test_settings
    )
    idea_movie = Movie(tmdb_id=2150, title="Idea Movie", media_type="movie", adult=False, popularity=1)
    db_session.add(idea_movie)
    await db_session.flush()
    lobby = Lobby(
        type="group",
        group_id=group.id,
        status="ready",
        pool=[],
        finalists=[],
        version=0,
        use_group_taste=True,
        use_member_taste=True,
    )
    db_session.add(lobby)
    await db_session.flush()
    seat = LobbyParticipant(lobby_id=lobby.id, user_id=alice.id, display_name=alice.username)
    db_session.add(seat)
    await db_session.flush()
    lobby.host_participant_id = seat.id
    db_session.add(
        LobbyIdea(
            lobby_id=lobby.id,
            participant_id=seat.id,
            kind="title",
            value="Idea Movie",
            normalized_value="title:idea movie",
            position=0,
        )
    )
    await db_session.flush()

    both = await select_idea_pool(
        db_session,
        lobby,
        size=6,
        pool_config=PoolConfig(
            model=test_settings.embedding_model,
            model_digest=test_settings.embedding_model_digest,
        ),
    )
    assert both is not None
    assert both.movie_ids[0] == idea_movie.id
    assert both.movie_ids[1] == blend_close.id
    assert both.strategy == rules.POOL_TASTE

    lobby.use_member_taste = False
    group_only = await select_idea_pool(
        db_session,
        lobby,
        size=6,
        pool_config=PoolConfig(
            model=test_settings.embedding_model,
            model_digest=test_settings.embedding_model_digest,
        ),
    )
    assert group_only is not None
    assert group_only.movie_ids[0] == idea_movie.id
    assert group_only.movie_ids[1] == group_close.id
    assert group_only.strategy == rules.POOL_TASTE

    lobby.use_group_taste = False
    lobby.use_member_taste = False
    popular = await select_idea_pool(
        db_session,
        lobby,
        size=6,
        pool_config=PoolConfig(
            model=test_settings.embedding_model,
            model_digest=test_settings.embedding_model_digest,
        ),
    )
    assert popular is not None
    assert popular.movie_ids[0] == idea_movie.id
    assert popular.movie_ids[1] == up_next.id
    assert popular.strategy == rules.POOL_POPULAR


async def test_group_idea_pool_excludes_group_films_scored_by_members(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    group = Group(name="Friday Film Club")
    alice = User(username="alice", password_hash="unused")
    bob = User(username="bob", password_hash="unused")
    scored_idea = Movie(tmdb_id=2160, title="Idea Scored", media_type="movie", adult=False, popularity=100.0)
    unscored = Movie(tmdb_id=2161, title="Idea Unscored", media_type="movie", adult=False, popularity=1.0)
    db_session.add_all([group, alice, bob, scored_idea, unscored])
    await db_session.flush()
    await _join(db_session, group, alice)
    await _join(db_session, group, bob)
    db_session.add_all(
        [
            GroupMovie(group_id=group.id, movie_id=scored_idea.id, status="up_next"),
            GroupMovie(group_id=group.id, movie_id=unscored.id, status="up_next"),
            PersonalEntry(user_id=alice.id, movie_id=scored_idea.id, status="watched", score=6),
        ]
    )
    lobby = Lobby(
        type="group",
        group_id=group.id,
        status="ready",
        pool=[],
        finalists=[],
        version=0,
        use_group_taste=False,
        use_member_taste=False,
    )
    db_session.add(lobby)
    await db_session.flush()
    seat = LobbyParticipant(lobby_id=lobby.id, user_id=alice.id, display_name=alice.username)
    db_session.add(seat)
    await db_session.flush()
    lobby.host_participant_id = seat.id
    db_session.add(
        LobbyIdea(
            lobby_id=lobby.id,
            participant_id=seat.id,
            kind="title",
            value="Idea Scored",
            normalized_value="title:idea scored",
            position=0,
        )
    )
    await db_session.flush()

    selection = await select_idea_pool(
        db_session,
        lobby,
        size=6,
        pool_config=PoolConfig(
            model=test_settings.embedding_model,
            model_digest=test_settings.embedding_model_digest,
        ),
    )

    assert selection is not None
    assert scored_idea.id not in selection.movie_ids
    assert selection.movie_ids == [unscored.id]
    assert selection.strategy == rules.POOL_POPULAR


async def _open_pool_fixture(
    db_session: AsyncSession,
    test_settings: Settings,
) -> dict[str, User | Movie | Guest]:
    alice = User(username="alice", password_hash="unused")
    bob = User(username="bob", password_hash="unused")
    inactive = User(username="inactive", password_hash="unused", is_active=False)
    guest = Guest(display_name="Riley")
    movies = {
        name: Movie(tmdb_id=3000 + index, title=name, media_type="movie")
        for index, name in enumerate(
            [
                "alice one",
                "alice two",
                "bob film",
                "inactive film",
                "near alice",
                "equal center",
                "popular alice",
                "popular bob",
                "watched signal",
                "seen movie",
                "wanted movie",
                "guest seen",
                "inactive direction",
            ]
        )
    }
    db_session.add_all([alice, bob, inactive, guest, *movies.values()])
    await db_session.flush()
    db_session.add_all(
        [
            PersonalEntry(user_id=alice.id, movie_id=movies["alice one"].id, status="watched", score=8),
            PersonalEntry(user_id=alice.id, movie_id=movies["alice two"].id, status="watched", score=9),
            PersonalEntry(user_id=bob.id, movie_id=movies["bob film"].id, status="watched", score=7),
            PersonalEntry(user_id=inactive.id, movie_id=movies["inactive film"].id, status="watched", score=10),
            _embedding(movies["alice one"].id, _vector(1.0, 0.0), test_settings),
            _embedding(movies["alice two"].id, _vector(1.0, 0.0), test_settings),
            _embedding(movies["bob film"].id, _vector(0.0, 1.0), test_settings),
            _embedding(movies["inactive film"].id, _vector(0.0, 1.0), test_settings),
            _embedding(movies["near alice"].id, _vector(0.9397, 0.3420), test_settings),
            _embedding(movies["equal center"].id, _vector(0.7071, 0.7071), test_settings),
            _embedding(movies["inactive direction"].id, _vector(0.447, 0.894), test_settings),
        ]
    )
    await db_session.flush()
    return {
        "alice": alice,
        "bob": bob,
        "inactive": inactive,
        "guest": guest,
        **movies,
    }


async def test_open_pool_weights_seated_members_equally(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    fixture = await _open_pool_fixture(db_session, test_settings)
    alice = fixture["alice"]
    bob = fixture["bob"]
    inactive = fixture["inactive"]
    assert isinstance(alice, User) and isinstance(bob, User) and isinstance(inactive, User)

    selection = await select_normal_pool(
        db_session,
        seated_member_ids=[alice.id, bob.id, inactive.id],
        size=2,
        use_member_taste=True,
        pool_config=PoolConfig(model=test_settings.embedding_model, model_digest=test_settings.embedding_model_digest),
    )

    assert selection.strategy == rules.POOL_TASTE
    assert selection.movie_ids[0] == fixture["equal center"].id


async def test_open_pool_falls_back_to_popular_without_signals_or_switched_off(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    fixture = await _open_pool_fixture(db_session, test_settings)
    alice = fixture["alice"]
    bob = fixture["bob"]
    guest = fixture["guest"]
    assert isinstance(alice, User) and isinstance(bob, User) and isinstance(guest, Guest)
    near_alice = fixture["near alice"]
    equal_center = fixture["equal center"]
    assert isinstance(near_alice, Movie) and isinstance(equal_center, Movie)
    near_alice.popularity = 100.0
    near_alice.genres_arr = ["Drama"]
    equal_center.popularity = 90.0
    equal_center.genres_arr = ["Comedy"]
    await db_session.flush()

    switched_off = await select_normal_pool(
        db_session,
        seated_member_ids=[alice.id, bob.id],
        size=2,
        use_member_taste=False,
        pool_config=PoolConfig(model=test_settings.embedding_model, model_digest=test_settings.embedding_model_digest),
    )
    guest_only = await select_normal_pool(
        db_session,
        seated_member_ids=seated_user_ids(
            [
                LobbyParticipant(lobby_id=uuid4(), guest_id=guest.id, display_name=guest.display_name),
            ]
        ),
        size=2,
        use_member_taste=True,
        pool_config=PoolConfig(model=test_settings.embedding_model, model_digest=test_settings.embedding_model_digest),
    )

    assert switched_off.strategy == rules.POOL_POPULAR
    assert switched_off.movie_ids[0] == near_alice.id
    assert guest_only.strategy == rules.POOL_POPULAR
    assert guest_only.movie_ids[0] == near_alice.id


async def test_open_pool_always_excludes_seen_and_watched_but_keeps_want_to_watch(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    fixture = await _open_pool_fixture(db_session, test_settings)
    alice = fixture["alice"]
    assert isinstance(alice, User)
    watched_signal = fixture["watched signal"]
    seen_movie = fixture["seen movie"]
    wanted_movie = fixture["wanted movie"]
    near_alice = fixture["near alice"]
    assert isinstance(watched_signal, Movie)
    assert isinstance(seen_movie, Movie)
    assert isinstance(wanted_movie, Movie)
    assert isinstance(near_alice, Movie)
    watched_signal.popularity = 1000.0
    seen_movie.popularity = 900.0
    wanted_movie.popularity = 800.0
    near_alice.popularity = 1.0
    for movie in (watched_signal, seen_movie, wanted_movie, near_alice):
        movie.genres_arr = [movie.title]
    db_session.add_all(
        [
            PersonalEntry(user_id=alice.id, movie_id=watched_signal.id, status="watched", score=8),
            PersonalEntry(user_id=alice.id, movie_id=seen_movie.id, status="seen", score=None),
            PersonalEntry(user_id=alice.id, movie_id=wanted_movie.id, status="want_to_watch", score=None),
            _embedding(watched_signal.id, _vector(1.0, 0.0), test_settings),
            _embedding(seen_movie.id, _vector(1.0, 0.0), test_settings),
        ]
    )
    await db_session.flush()

    taste_on = await select_normal_pool(
        db_session,
        seated_member_ids=[alice.id],
        size=3,
        use_member_taste=True,
        pool_config=PoolConfig(model=test_settings.embedding_model, model_digest=test_settings.embedding_model_digest),
    )
    taste_off = await select_normal_pool(
        db_session,
        seated_member_ids=[alice.id],
        size=3,
        use_member_taste=False,
        pool_config=PoolConfig(model=test_settings.embedding_model, model_digest=test_settings.embedding_model_digest),
    )

    assert taste_on.strategy == rules.POOL_TASTE
    assert watched_signal.id not in taste_on.movie_ids
    assert seen_movie.id not in taste_on.movie_ids
    assert wanted_movie.id in taste_on.movie_ids
    assert taste_off.strategy == rules.POOL_POPULAR
    assert watched_signal.id not in taste_off.movie_ids
    assert seen_movie.id not in taste_off.movie_ids
    assert wanted_movie.id in taste_off.movie_ids


async def test_open_pool_ignores_guest_seen_entries(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    fixture = await _open_pool_fixture(db_session, test_settings)
    alice = fixture["alice"]
    guest = fixture["guest"]
    guest_seen = fixture["guest seen"]
    assert isinstance(alice, User) and isinstance(guest, Guest) and isinstance(guest_seen, Movie)
    guest_seen.popularity = 1000.0
    guest_seen.genres_arr = ["Guest"]
    await db_session.flush()
    lobby = Lobby(
        type="open",
        status="ready",
        pool=[],
        finalists=[],
        version=0,
        use_group_taste=False,
        use_member_taste=True,
    )
    db_session.add(lobby)
    await db_session.flush()
    member_seat = LobbyParticipant(lobby_id=lobby.id, user_id=alice.id, display_name=alice.username)
    guest_seat = LobbyParticipant(lobby_id=lobby.id, guest_id=guest.id, display_name=guest.display_name)
    db_session.add_all([member_seat, guest_seat])
    await db_session.flush()
    lobby.host_participant_id = member_seat.id
    db_session.add(GuestSeenEntry(guest_id=guest.id, movie_id=guest_seen.id))
    await db_session.flush()

    selection = await select_lobby_pool(
        db_session,
        lobby,
        participants=[member_seat, guest_seat],
        size=3,
        pool_config=PoolConfig(
            model=test_settings.embedding_model,
            model_digest=test_settings.embedding_model_digest,
        ),
    )

    assert guest_seen.id in selection.movie_ids
    assert seated_user_ids([member_seat, guest_seat]) == [alice.id]


async def test_open_pool_falls_back_when_embeddings_are_missing(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    member = User(username="alice", password_hash="unused")
    liked = Movie(tmdb_id=3100, title="Liked", media_type="movie", popularity=1.0)
    candidate = Movie(tmdb_id=3101, title="Candidate", media_type="movie", popularity=50.0)
    db_session.add_all([member, liked, candidate])
    await db_session.flush()
    db_session.add(PersonalEntry(user_id=member.id, movie_id=liked.id, status="watched", score=9))
    await db_session.flush()

    selection = await select_normal_pool(
        db_session,
        seated_member_ids=[member.id],
        size=1,
        use_member_taste=True,
        pool_config=PoolConfig(model=test_settings.embedding_model, model_digest=test_settings.embedding_model_digest),
    )

    assert selection.strategy == rules.POOL_POPULAR
    assert selection.movie_ids == [candidate.id]


async def test_open_idea_fill_uses_open_switch_exclusions_and_fallback(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    alice = User(username="alice", password_hash="unused")
    idea_movie = Movie(tmdb_id=3200, title="Idea Movie", media_type="movie", popularity=1.0)
    seen_movie = Movie(tmdb_id=3201, title="Seen Movie", media_type="movie", popularity=999.0)
    tasted = Movie(tmdb_id=3202, title="Tasted", media_type="movie", popularity=1.0)
    popular = Movie(tmdb_id=3203, title="Popular", media_type="movie", popularity=1000.0)
    wanted = Movie(tmdb_id=3204, title="Wanted", media_type="movie", popularity=500.0)
    liked = Movie(tmdb_id=3205, title="Liked", media_type="movie", popularity=1.0)
    db_session.add_all([alice, idea_movie, seen_movie, tasted, popular, wanted, liked])
    await db_session.flush()
    db_session.add_all(
        [
            PersonalEntry(user_id=alice.id, movie_id=seen_movie.id, status="seen", score=None),
            PersonalEntry(user_id=alice.id, movie_id=wanted.id, status="want_to_watch", score=None),
            PersonalEntry(user_id=alice.id, movie_id=liked.id, status="watched", score=8),
            _embedding(tasted.id, _vector(0.95, 0.05), test_settings),
            _embedding(popular.id, _vector(0.0, 1.0), test_settings),
            _embedding(liked.id, _vector(1.0, 0.0), test_settings),
        ]
    )
    await db_session.flush()
    lobby = Lobby(
        type="open",
        status="ready",
        pool=[],
        finalists=[],
        version=0,
        use_group_taste=False,
        use_member_taste=True,
    )
    db_session.add(lobby)
    await db_session.flush()
    seat = LobbyParticipant(lobby_id=lobby.id, user_id=alice.id, display_name=alice.username)
    db_session.add(seat)
    await db_session.flush()
    lobby.host_participant_id = seat.id
    db_session.add_all(
        [
            LobbyIdea(
                lobby_id=lobby.id,
                participant_id=seat.id,
                kind="title",
                value="Idea Movie",
                normalized_value="title:idea movie",
                position=0,
            ),
            LobbyIdea(
                lobby_id=lobby.id,
                participant_id=seat.id,
                kind="title",
                value="Seen Movie",
                normalized_value="title:seen movie",
                position=1,
            ),
        ]
    )
    await db_session.flush()

    taste_on = await select_idea_pool(
        db_session,
        lobby,
        size=7,
        pool_config=PoolConfig(
            model=test_settings.embedding_model,
            model_digest=test_settings.embedding_model_digest,
        ),
    )
    assert taste_on is not None
    assert taste_on.movie_ids[0] == idea_movie.id
    assert seen_movie.id not in taste_on.movie_ids
    assert wanted.id in taste_on.movie_ids
    assert taste_on.strategy == rules.POOL_TASTE
    assert tasted.id in taste_on.movie_ids

    lobby.use_member_taste = False
    taste_off = await select_idea_pool(
        db_session,
        lobby,
        size=7,
        pool_config=PoolConfig(
            model=test_settings.embedding_model,
            model_digest=test_settings.embedding_model_digest,
        ),
    )
    assert taste_off is not None
    assert taste_off.movie_ids[0] == idea_movie.id
    assert seen_movie.id not in taste_off.movie_ids
    assert wanted.id in taste_off.movie_ids
    assert taste_off.strategy == rules.POOL_POPULAR
    assert taste_off.movie_ids[1] == popular.id


async def test_open_idea_filter_matches_exclude_seen_and_watched(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    alice = User(username="alice", password_hash="unused")
    watched = Movie(
        tmdb_id=3300,
        title="Watched Drama",
        media_type="movie",
        genres="Drama",
        genres_arr=["Drama"],
        popularity=100.0,
    )
    seen = Movie(
        tmdb_id=3301,
        title="Seen Drama",
        media_type="movie",
        genres="Drama",
        genres_arr=["Drama"],
        popularity=90.0,
    )
    eligible = Movie(
        tmdb_id=3302,
        title="Eligible Drama",
        media_type="movie",
        genres="Drama",
        genres_arr=["Drama"],
        popularity=1.0,
    )
    filler = Movie(
        tmdb_id=3303,
        title="Filler",
        media_type="movie",
        genres="Comedy",
        genres_arr=["Comedy"],
        popularity=80.0,
    )
    db_session.add_all([alice, watched, seen, eligible, filler])
    await db_session.flush()
    db_session.add_all(
        [
            PersonalEntry(user_id=alice.id, movie_id=watched.id, status="watched", score=8),
            PersonalEntry(user_id=alice.id, movie_id=seen.id, status="seen", score=None),
        ]
    )
    lobby = Lobby(
        type="open",
        status="ready",
        pool=[],
        finalists=[],
        version=0,
        use_group_taste=False,
        use_member_taste=True,
    )
    db_session.add(lobby)
    await db_session.flush()
    seat = LobbyParticipant(lobby_id=lobby.id, user_id=alice.id, display_name=alice.username)
    db_session.add(seat)
    await db_session.flush()
    lobby.host_participant_id = seat.id
    db_session.add(
        LobbyIdea(
            lobby_id=lobby.id,
            participant_id=seat.id,
            kind="genre",
            value="Drama",
            normalized_value="genre:drama",
            position=0,
        )
    )
    await db_session.flush()

    selection = await select_idea_pool(
        db_session,
        lobby,
        size=6,
        pool_config=PoolConfig(
            model=test_settings.embedding_model,
            model_digest=test_settings.embedding_model_digest,
        ),
    )

    assert selection is not None
    assert watched.id not in selection.movie_ids
    assert seen.id not in selection.movie_ids
    assert selection.movie_ids[0] == eligible.id
    assert filler.id in selection.movie_ids


async def test_personal_taste_vectors_are_not_persisted(
    db_session: AsyncSession,
    test_settings: Settings,
) -> None:
    def table_names(session: Session) -> set[str]:
        return set(inspect(session.connection()).get_table_names())

    before = await db_session.run_sync(table_names)
    assert "movie_embeddings" in before
    assert not any("taste" in name for name in before)
    assert not any("vector" in name and name != "movie_embeddings" for name in before)

    user = User(username="alice", password_hash="unused")
    movie = Movie(tmdb_id=2030, title="Stored?", media_type="movie")
    db_session.add_all([user, movie])
    await db_session.flush()
    db_session.add_all(
        [
            PersonalEntry(user_id=user.id, movie_id=movie.id, status="watched", score=8),
            _embedding(movie.id, _vector(1.0, 0.0), test_settings),
        ]
    )
    await db_session.flush()
    await member_average_vector(
        db_session,
        [user.id],
        model=test_settings.embedding_model,
        model_digest=test_settings.embedding_model_digest,
    )

    after = await db_session.run_sync(table_names)
    assert after == before
