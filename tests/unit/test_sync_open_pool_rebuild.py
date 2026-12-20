import pytest
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.domain.lobby import rules
from app.models.embedding import MovieEmbedding
from app.models.lobby import Lobby, LobbyParticipant
from app.models.movie import Movie
from app.models.personal import PersonalEntry
from app.models.user import User
from app.services.embeddings import EMBED_DIMENSIONS
from app.services.lobby_pool import rebuild_open_lobby_pool_sync
from app.services.recommendations import TIER_POOL_OPTIONS


def _vector(*values: float) -> list[float]:
    vector = [0.0] * EMBED_DIMENSIONS
    for index, value in enumerate(values):
        vector[index] = value
    return vector


def _embedding(movie: Movie, vector: list[float], settings: Settings) -> MovieEmbedding:
    return MovieEmbedding(
        movie_id=movie.id,
        model=settings.embedding_model,
        model_digest=settings.embedding_model_digest,
        dimensions=EMBED_DIMENSIONS,
        source_digest="test",
        embedding=vector,
    )


def _open_lobby(
    session: Session,
    member: User,
    *,
    use_member_taste: bool = True,
) -> tuple[Lobby, list[LobbyParticipant]]:
    lobby = Lobby(
        type="open",
        status="ready",
        pool=[],
        pool_strategy=rules.POOL_POPULAR,
        finalists=[],
        version=0,
        use_group_taste=False,
        use_member_taste=use_member_taste,
    )
    session.add(lobby)
    session.flush()
    seat = LobbyParticipant(lobby_id=lobby.id, user_id=member.id, display_name=member.username)
    session.add(seat)
    session.flush()
    lobby.host_participant_id = seat.id
    session.commit()
    return lobby, [seat]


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
    genres: str = "Drama",
) -> Movie:
    return Movie(
        tmdb_id=tmdb_id,
        title=title,
        media_type=media_type,
        adult=adult,
        status=status,
        poster_path=poster_path,
        vote_count=votes,
        tmdb_score=score,
        popularity=popularity,
        genres=genres,
        genres_arr=[genres],
    )


def test_sync_rebuild_keeps_want_to_watch_and_excludes_seen_and_watched(
    sync_session: Session,
    test_settings: Settings,
) -> None:
    alice = User(username="alice", password_hash="unused")
    liked = Movie(
        tmdb_id=300001, title="Liked", media_type="movie", popularity=1.0, genres="Drama", genres_arr=["Drama"]
    )
    seen = Movie(
        tmdb_id=300002, title="Seen", media_type="movie", popularity=100.0, genres="Horror", genres_arr=["Horror"]
    )
    watched = Movie(
        tmdb_id=300003, title="Watched", media_type="movie", popularity=90.0, genres="Comedy", genres_arr=["Comedy"]
    )
    wanted = Movie(
        tmdb_id=300004, title="Wanted", media_type="movie", popularity=80.0, genres="Action", genres_arr=["Action"]
    )
    candidate = Movie(
        tmdb_id=300005, title="Candidate", media_type="movie", popularity=1.0, genres="Sci-Fi", genres_arr=["Sci-Fi"]
    )
    sync_session.add_all([alice, liked, seen, watched, wanted, candidate])
    sync_session.flush()
    sync_session.add_all(
        [
            PersonalEntry(user_id=alice.id, movie_id=liked.id, status="watched", score=8),
            PersonalEntry(user_id=alice.id, movie_id=seen.id, status="seen"),
            PersonalEntry(user_id=alice.id, movie_id=watched.id, status="watched", score=7),
            PersonalEntry(user_id=alice.id, movie_id=wanted.id, status="want_to_watch"),
            _embedding(liked, _vector(1.0, 0.0), test_settings),
            _embedding(candidate, _vector(0.9, 0.1), test_settings),
        ]
    )
    lobby, seats = _open_lobby(sync_session, alice)

    selection = rebuild_open_lobby_pool_sync(
        sync_session,
        lobby,
        seats,
        model=test_settings.embedding_model,
        model_digest=test_settings.embedding_model_digest,
    )

    assert selection is not None
    assert selection.strategy == rules.POOL_TASTE
    assert candidate.id in lobby.pool
    assert wanted.id in lobby.pool
    assert seen.id not in lobby.pool
    assert watched.id not in lobby.pool
    assert liked.id not in lobby.pool


def test_sync_rebuild_member_taste_off_falls_back_to_popular_with_exclusions(
    sync_session: Session,
    test_settings: Settings,
) -> None:
    alice = User(username="alice", password_hash="unused")
    liked = Movie(
        tmdb_id=301001, title="Liked", media_type="movie", popularity=1.0, genres="Drama", genres_arr=["Drama"]
    )
    seen = Movie(
        tmdb_id=301002, title="Seen", media_type="movie", popularity=100.0, genres="Horror", genres_arr=["Horror"]
    )
    watched = Movie(
        tmdb_id=301003, title="Watched", media_type="movie", popularity=90.0, genres="Comedy", genres_arr=["Comedy"]
    )
    wanted = Movie(
        tmdb_id=301004, title="Wanted", media_type="movie", popularity=80.0, genres="Action", genres_arr=["Action"]
    )
    candidate = Movie(
        tmdb_id=301005, title="Candidate", media_type="movie", popularity=70.0, genres="Sci-Fi", genres_arr=["Sci-Fi"]
    )
    sync_session.add_all([alice, liked, seen, watched, wanted, candidate])
    sync_session.flush()
    sync_session.add_all(
        [
            PersonalEntry(user_id=alice.id, movie_id=liked.id, status="watched", score=8),
            PersonalEntry(user_id=alice.id, movie_id=seen.id, status="seen"),
            PersonalEntry(user_id=alice.id, movie_id=watched.id, status="watched", score=7),
            PersonalEntry(user_id=alice.id, movie_id=wanted.id, status="want_to_watch"),
            _embedding(liked, _vector(1.0, 0.0), test_settings),
            _embedding(candidate, _vector(0.9, 0.1), test_settings),
        ]
    )
    lobby, seats = _open_lobby(sync_session, alice, use_member_taste=False)

    selection = rebuild_open_lobby_pool_sync(
        sync_session,
        lobby,
        seats,
        model=test_settings.embedding_model,
        model_digest=test_settings.embedding_model_digest,
    )

    assert selection is not None
    assert selection.strategy == rules.POOL_POPULAR
    assert wanted.id in lobby.pool
    assert candidate.id in lobby.pool
    assert seen.id not in lobby.pool
    assert watched.id not in lobby.pool
    assert liked.id not in lobby.pool
    assert lobby.pool.index(wanted.id) < lobby.pool.index(candidate.id)


def test_sync_rebuild_applies_tier_options_and_tops_up(sync_session: Session) -> None:
    alice = User(username="alice", password_hash="unused")
    eligible = [
        _tier_movie(302001, "Eligible One", votes=5000, score=8.0, popularity=1.0, genres="Drama"),
        _tier_movie(302002, "Eligible Two", votes=4000, score=7.0, popularity=2.0, genres="Comedy"),
    ]
    below_gate = [
        _tier_movie(302003, "Below One", votes=100, score=9.0, popularity=30.0, genres="Action"),
        _tier_movie(302004, "Below Two", votes=100, score=9.0, popularity=20.0, genres="Horror"),
    ]
    excluded = [
        _tier_movie(302005, "Series", media_type="series", votes=99999, score=9.9, popularity=1000.0),
        _tier_movie(302006, "Adult", adult=True, votes=99999, score=9.9, popularity=999.0),
        _tier_movie(302007, "Unreleased", status="In Production", votes=99999, score=9.9, popularity=998.0),
        _tier_movie(302008, "No Poster", poster_path="", votes=99999, score=9.9, popularity=997.0),
    ]
    sync_session.add_all([alice, *eligible, *below_gate, *excluded])
    sync_session.flush()
    lobby, seats = _open_lobby(sync_session, alice)

    selection = rebuild_open_lobby_pool_sync(
        sync_session,
        lobby,
        seats,
        pool_options=TIER_POOL_OPTIONS,
    )

    assert selection is not None
    assert selection.strategy == rules.POOL_POPULAR
    assert lobby.pool == [eligible[0].id, eligible[1].id, below_gate[0].id, below_gate[1].id]
    assert not set(movie.id for movie in excluded) & set(lobby.pool)


def test_sync_rebuild_without_config_resolves_configured_settings(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alice = User(username="alice", password_hash="unused")
    liked = Movie(
        tmdb_id=303001, title="Liked", media_type="movie", popularity=1.0, genres="Drama", genres_arr=["Drama"]
    )
    close = Movie(
        tmdb_id=303002, title="Close", media_type="movie", popularity=2.0, genres="Comedy", genres_arr=["Comedy"]
    )
    far = Movie(
        tmdb_id=303003, title="Far", media_type="movie", popularity=100.0, genres="Horror", genres_arr=["Horror"]
    )
    sync_session.add_all([alice, liked, close, far])
    sync_session.flush()
    sync_session.add_all(
        [
            PersonalEntry(user_id=alice.id, movie_id=liked.id, status="watched", score=8),
            _embedding(liked, _vector(1.0, 0.0), test_settings),
            _embedding(close, _vector(0.9, 0.1), test_settings),
            _embedding(far, _vector(0.0, 1.0), test_settings),
        ]
    )
    lobby, seats = _open_lobby(sync_session, alice)
    monkeypatch.setattr("app.services.lobby_pool.get_settings", lambda: test_settings)

    selection = rebuild_open_lobby_pool_sync(sync_session, lobby, seats)

    assert selection is not None
    assert selection.strategy == rules.POOL_TASTE
    assert lobby.pool == [close.id, far.id]


def test_sync_rebuild_without_config_falls_back_to_popular_without_embeddings(
    sync_session: Session,
    test_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alice = User(username="alice", password_hash="unused")
    liked = Movie(
        tmdb_id=304001, title="Liked", media_type="movie", popularity=1.0, genres="Drama", genres_arr=["Drama"]
    )
    popular = Movie(
        tmdb_id=304002, title="Popular", media_type="movie", popularity=100.0, genres="Horror", genres_arr=["Horror"]
    )
    other = Movie(
        tmdb_id=304003, title="Other", media_type="movie", popularity=10.0, genres="Comedy", genres_arr=["Comedy"]
    )
    sync_session.add_all([alice, liked, popular, other])
    sync_session.flush()
    sync_session.add(PersonalEntry(user_id=alice.id, movie_id=liked.id, status="watched", score=8))
    lobby, seats = _open_lobby(sync_session, alice)
    monkeypatch.setattr("app.services.lobby_pool.get_settings", lambda: test_settings)

    selection = rebuild_open_lobby_pool_sync(sync_session, lobby, seats)

    assert selection is not None
    assert selection.strategy == rules.POOL_POPULAR
    assert lobby.pool == [popular.id, other.id]
