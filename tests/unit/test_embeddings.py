import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.embedding import MovieEmbedding
from app.models.group import Group, GroupMovie
from app.models.lobby import Lobby
from app.models.movie import Movie
from app.services.embeddings import (
    DEFAULT_MODEL,
    DEFAULT_MODEL_DIGEST,
    EMBED_DIMENSIONS,
    backfill_embeddings,
    build_movie_document,
    clean_names,
    embedding_coverage,
    format_query_for_embedding,
    movie_source_digest,
    normalize_text,
    request_embeddings,
    request_query_vector,
    request_query_vector_async,
    truncate_text,
    validate_dimensions,
)


def make_movie(**kwargs: object) -> Movie:
    values: dict[str, object] = {"title": "Movie"}
    values.update(kwargs)
    return Movie(**values)


def fake_vector(value: float = 0.5) -> list[float]:
    return [value] * EMBED_DIMENSIONS


class FakeResponse:
    def __init__(self, payload: object) -> None:
        self.payload = payload

    def raise_for_status(self) -> None:
        pass

    def json(self) -> object:
        return self.payload


class FakeClient:
    def __init__(self, payload: object) -> None:
        self.payload = payload
        self.calls: list[dict[str, object]] = []

    def post(self, url: str, json: dict[str, object], timeout: float) -> FakeResponse:
        self.calls.append({"url": url, "json": json, "timeout": timeout})
        return FakeResponse(self.payload)


class FakeAsyncClient:
    def __init__(self, payload: object) -> None:
        self.payload = payload
        self.calls: list[dict[str, object]] = []

    async def post(self, url: str, json: dict[str, object], timeout: float) -> FakeResponse:
        self.calls.append({"url": url, "json": json, "timeout": timeout})
        return FakeResponse(self.payload)


def test_full_movie_document() -> None:
    movie = make_movie(
        title="Dune",
        tagline="It begins.",
        description="A noble family at war.",
        genres="Science Fiction, Adventure",
        keywords="desert, space war",
        director="Denis Villeneuve",
        actors="Timothée Chalamet, Rebecca Ferguson",
    )

    document = build_movie_document(movie)

    assert "Title: Dune" in document
    assert "Tagline: It begins." in document
    assert "Overview: A noble family at war." in document
    assert "Genres: Science Fiction, Adventure" in document
    assert "Keywords: desert, space war" in document
    assert "Directed by: Denis Villeneuve" in document
    assert "Cast: Timothée Chalamet, Rebecca Ferguson" in document


def test_sparse_movie_has_title_only() -> None:
    assert build_movie_document(make_movie(title="Dune")) == "Title: Dune"


def test_overview_is_truncated() -> None:
    document = build_movie_document(make_movie(title="Dune", description="x" * 2000))

    assert document.startswith("Title: Dune\nOverview: ")
    assert document.endswith("...")
    assert len(document) <= 2500


def test_keywords_are_capped() -> None:
    keywords = ", ".join(f"kw{index:02d}" for index in range(40))

    document = build_movie_document(make_movie(title="Dune", keywords=keywords))

    keywords_line = next(line for line in document.split("\n") if line.startswith("Keywords: "))
    assert len(keywords_line.removeprefix("Keywords: ").split(", ")) == 30


def test_whitespace_only_fields_are_skipped() -> None:
    movie = make_movie(title="Dune", description="   \n  ", tagline="")

    assert build_movie_document(movie) == "Title: Dune"


def test_normalize_text() -> None:
    assert normalize_text("a  b\nc &amp; d") == "a b c & d"
    assert normalize_text(None) == ""
    assert normalize_text("") == ""


def test_truncate_text() -> None:
    assert truncate_text("short", 100) == "short"
    truncated = truncate_text("word " * 100, 50)
    assert truncated.endswith("...")
    assert len(truncated) <= 50


def test_clean_names() -> None:
    assert clean_names("Action, action,  Adventure ,,") == ["Action", "Adventure"]
    assert clean_names(None) == []
    assert clean_names("a, b, c, d", limit=2) == ["a", "b"]


def test_movie_source_digest_tracks_the_document() -> None:
    first = make_movie(title="Dune", description="A noble family at war.")
    same = make_movie(title="Dune", description="A noble family at war.")
    changed = make_movie(title="Dune", description="A different story.")

    assert movie_source_digest(first) == movie_source_digest(same)
    assert movie_source_digest(first) != movie_source_digest(changed)


def test_format_query_for_embedding() -> None:
    wrapped = format_query_for_embedding("space opera")

    assert wrapped.startswith("Instruct: ")
    assert "\nQuery:space opera" in wrapped


def test_empty_query_raises() -> None:
    with pytest.raises(ValueError):
        format_query_for_embedding("   ")


def test_validate_dimensions() -> None:
    validate_dimensions([0.1] * EMBED_DIMENSIONS)
    with pytest.raises(ValueError):
        validate_dimensions([0.1] * 10)


def test_request_embeddings_success() -> None:
    client = FakeClient({"embeddings": [fake_vector(0.1), fake_vector(0.2)]})

    vectors = request_embeddings(client, ["a", "b"], dimensions=EMBED_DIMENSIONS)

    assert len(vectors) == 2
    assert vectors[0] == fake_vector(0.1)
    assert "dimensions" not in client.calls[0]["json"]
    assert len(client.calls[0]["json"]["input"]) == 2


def test_request_embeddings_empty_texts_skip_request() -> None:
    client = FakeClient({})

    assert request_embeddings(client, []) == []
    assert client.calls == []


def test_request_embeddings_missing_key_raises() -> None:
    client = FakeClient({"oops": []})

    with pytest.raises(ValueError):
        request_embeddings(client, ["a"])


def test_request_embeddings_count_mismatch_raises() -> None:
    client = FakeClient({"embeddings": [fake_vector()]})

    with pytest.raises(ValueError):
        request_embeddings(client, ["a", "b"])


def test_request_embeddings_dimension_mismatch_raises() -> None:
    client = FakeClient({"embeddings": [[0.1, 0.2]]})

    with pytest.raises(ValueError):
        request_embeddings(client, ["a"])


def test_request_query_vector() -> None:
    client = FakeClient({"embeddings": [fake_vector(0.3)]})

    vector = request_query_vector(client, "space opera")

    assert vector == fake_vector(0.3)
    assert "Instruct: " in client.calls[0]["json"]["input"][0]


async def test_request_query_vector_async() -> None:
    client = FakeAsyncClient({"embeddings": [fake_vector(0.4)]})

    vector = await request_query_vector_async(client, "space opera")

    assert vector == fake_vector(0.4)
    assert client.calls[0]["url"].endswith("/api/embed")
    assert client.calls[0]["json"]["model"] == DEFAULT_MODEL
    assert client.calls[0]["json"]["input"] == [format_query_for_embedding("space opera")]
    assert "dimensions" not in client.calls[0]["json"]
    assert client.calls[0]["timeout"] == 2.0


async def test_request_query_vector_async_rejects_bad_payload() -> None:
    client = FakeAsyncClient({"embeddings": []})

    with pytest.raises(ValueError):
        await request_query_vector_async(client, "space opera")


def _fake_request(client: FakeClient, texts: list[str], *args: object, **kwargs: object) -> list[list[float]]:
    return [[float(len(text) % 10)] + [0.0] * (EMBED_DIMENSIONS - 1) for text in texts]


def test_backfill_embeds_missing_movies(sync_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    movies = [
        Movie(tmdb_id=1, title="One", description="First movie"),
        Movie(tmdb_id=2, title="Two", description="Second movie"),
        Movie(tmdb_id=3, title="Three"),
    ]
    sync_session.add_all(movies)
    sync_session.commit()
    monkeypatch.setattr("app.services.embeddings.request_embeddings", _fake_request)

    stats = backfill_embeddings(sync_session, FakeClient({}))

    assert stats == {"scanned": 3, "stale": 3, "embedded": 3, "unchanged": 0, "failed": 0}
    rows = list(sync_session.scalars(select(MovieEmbedding).order_by(MovieEmbedding.movie_id)))
    assert len(rows) == 3
    assert all(row.model == DEFAULT_MODEL for row in rows)
    assert all(row.model_digest == DEFAULT_MODEL_DIGEST for row in rows)
    assert all(row.dimensions == EMBED_DIMENSIONS for row in rows)
    assert all(len(row.embedding) == EMBED_DIMENSIONS for row in rows)
    assert rows[0].source_digest == movie_source_digest(movies[0])


def test_backfill_skips_current_movies(sync_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    movie = Movie(tmdb_id=1, title="One", description="First movie")
    sync_session.add(movie)
    sync_session.commit()
    monkeypatch.setattr("app.services.embeddings.request_embeddings", _fake_request)

    assert backfill_embeddings(sync_session, FakeClient({})) == {
        "scanned": 1,
        "stale": 1,
        "embedded": 1,
        "unchanged": 0,
        "failed": 0,
    }
    assert backfill_embeddings(sync_session, FakeClient({})) == {
        "scanned": 1,
        "stale": 0,
        "embedded": 0,
        "unchanged": 1,
        "failed": 0,
    }


def test_backfill_full_scan_crosses_batches(sync_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    sync_session.add_all([Movie(tmdb_id=index, title=f"Movie {index}") for index in range(1, 4)])
    sync_session.commit()
    batches: list[int] = []

    def fake_request(client: FakeClient, texts: list[str], *args: object, **kwargs: object) -> list[list[float]]:
        batches.append(len(texts))
        return [[float(len(text) % 10)] + [0.0] * (EMBED_DIMENSIONS - 1) for text in texts]

    monkeypatch.setattr("app.services.embeddings.request_embeddings", fake_request)

    stats = backfill_embeddings(sync_session, FakeClient({}), batch_size=2)

    assert stats == {"scanned": 3, "stale": 3, "embedded": 3, "unchanged": 0, "failed": 0}
    assert batches == [2, 1]


def test_backfill_keeps_committed_batches_after_a_failure(
    sync_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    sync_session.add_all([Movie(tmdb_id=index, title=f"Movie {index}") for index in range(1, 5)])
    sync_session.commit()
    calls = 0

    def fail_on_second(client: FakeClient, texts: list[str], *args: object, **kwargs: object) -> list[list[float]]:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("ollama unavailable")
        return [[float(len(text) % 10)] + [0.0] * (EMBED_DIMENSIONS - 1) for text in texts]

    monkeypatch.setattr("app.services.embeddings.request_embeddings", fail_on_second)

    stats = backfill_embeddings(sync_session, FakeClient({}), batch_size=2)

    assert stats == {"scanned": 4, "stale": 4, "embedded": 2, "unchanged": 0, "failed": 2}
    assert len(sync_session.scalars(select(MovieEmbedding)).all()) == 2


def test_backfill_fail_fast_re_raises_after_a_failed_batch(
    sync_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    sync_session.add_all([Movie(tmdb_id=index, title=f"Movie {index}") for index in range(1, 5)])
    sync_session.commit()
    calls = 0

    def fail_on_second(client: FakeClient, texts: list[str], *args: object, **kwargs: object) -> list[list[float]]:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("ollama unavailable")
        return [[float(len(text) % 10)] + [0.0] * (EMBED_DIMENSIONS - 1) for text in texts]

    monkeypatch.setattr("app.services.embeddings.request_embeddings", fail_on_second)

    with pytest.raises(RuntimeError, match="ollama unavailable"):
        backfill_embeddings(sync_session, FakeClient({}), batch_size=2, fail_fast=True)

    assert len(sync_session.scalars(select(MovieEmbedding)).all()) == 2


def test_backfill_counts_the_whole_batch_when_stale_detection_fails(
    sync_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    sync_session.add_all([Movie(tmdb_id=index, title=f"Movie {index}") for index in range(1, 4)])
    sync_session.commit()

    def broken_digest(movie: Movie) -> str:
        raise RuntimeError("digest unavailable")

    monkeypatch.setattr("app.services.embeddings.movie_source_digest", broken_digest)

    stats = backfill_embeddings(sync_session, FakeClient({}))

    assert stats == {"scanned": 3, "stale": 0, "embedded": 0, "unchanged": 0, "failed": 3}


def test_backfill_reembeds_changed_movies(sync_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    movie = Movie(tmdb_id=1, title="One", description="First movie")
    sync_session.add(movie)
    sync_session.commit()
    monkeypatch.setattr("app.services.embeddings.request_embeddings", _fake_request)
    backfill_embeddings(sync_session, FakeClient({}))
    row = sync_session.scalars(select(MovieEmbedding)).one()
    first_digest = row.source_digest
    first_embedding = row.embedding[0]

    movie.description = "A different story"
    sync_session.commit()

    stats = backfill_embeddings(sync_session, FakeClient({}))
    row = sync_session.scalars(select(MovieEmbedding)).one()
    assert stats == {"scanned": 1, "stale": 1, "embedded": 1, "unchanged": 0, "failed": 0}
    assert row.source_digest != first_digest
    assert row.embedding[0] != first_embedding


def test_backfill_ignores_other_model_digests(sync_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    movie = Movie(tmdb_id=1, title="One", description="First movie")
    sync_session.add(movie)
    sync_session.commit()
    sync_session.add(
        MovieEmbedding(
            movie_id=movie.id,
            model=DEFAULT_MODEL,
            model_digest="old",
            dimensions=EMBED_DIMENSIONS,
            source_digest="old",
            embedding=fake_vector(0.9),
        )
    )
    sync_session.commit()
    monkeypatch.setattr("app.services.embeddings.request_embeddings", _fake_request)

    stats = backfill_embeddings(sync_session, FakeClient({}))

    assert stats == {"scanned": 1, "stale": 1, "embedded": 1, "unchanged": 0, "failed": 0}
    rows = list(sync_session.scalars(select(MovieEmbedding).order_by(MovieEmbedding.model_digest)))
    assert {row.model_digest for row in rows} == {"old", DEFAULT_MODEL_DIGEST}


def test_backfill_honors_movie_ids_and_limit(sync_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    movies = [Movie(tmdb_id=index, title=f"Movie {index}") for index in range(1, 4)]
    sync_session.add_all(movies)
    sync_session.commit()
    monkeypatch.setattr("app.services.embeddings.request_embeddings", _fake_request)

    assert backfill_embeddings(sync_session, FakeClient({}), movie_ids=[movies[0].id]) == {
        "scanned": 1,
        "stale": 1,
        "embedded": 1,
        "unchanged": 0,
        "failed": 0,
    }
    assert len(sync_session.scalars(select(MovieEmbedding)).all()) == 1
    assert backfill_embeddings(
        sync_session,
        FakeClient({}),
        movie_ids=[movies[1].id, movies[2].id],
        batch_size=1,
        limit=1,
    ) == {"scanned": 1, "stale": 1, "embedded": 1, "unchanged": 0, "failed": 0}
    assert len(sync_session.scalars(select(MovieEmbedding)).all()) == 2


def test_backfill_rejects_invalid_arguments(sync_session: Session) -> None:
    with pytest.raises(ValueError, match="dimensions"):
        backfill_embeddings(sync_session, FakeClient({}), dimensions=4096)
    with pytest.raises(ValueError, match="batch_size"):
        backfill_embeddings(sync_session, FakeClient({}), batch_size=0)
    with pytest.raises(ValueError, match="limit"):
        backfill_embeddings(sync_session, FakeClient({}), limit=-1)


def _tier_movie(
    tmdb_id: int,
    *,
    title: str | None = None,
    media_type: str = "movie",
    status: str = "Released",
    poster_path: str | None = "/p.jpg",
    adult: bool = False,
    vote_count: int | None = 1000,
    tmdb_score: float | None = 7.0,
) -> Movie:
    return Movie(
        tmdb_id=tmdb_id,
        title=title or f"Film {tmdb_id}",
        media_type=media_type,
        status=status,
        poster_path=poster_path,
        adult=adult,
        vote_count=vote_count,
        tmdb_score=tmdb_score,
    )


def test_tier_gated_backfill_embeds_only_tier_two(sync_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    tier_one = _tier_movie(1, title="Tier One")
    group_film = _tier_movie(2, title="Group Film", vote_count=5, tmdb_score=4.0)
    watched_group_film = _tier_movie(3, title="Watched Group Film", vote_count=5, tmdb_score=4.0)
    winner = _tier_movie(4, title="Winner Film", vote_count=None, tmdb_score=3.0)
    ignored = _tier_movie(5, title="Ignored Film", vote_count=5, tmdb_score=4.0)
    group = Group(name="Friday Film Club")
    sync_session.add_all([tier_one, group_film, watched_group_film, winner, ignored, group])
    sync_session.flush()
    sync_session.add_all(
        [
            GroupMovie(group_id=group.id, movie_id=group_film.id, status="up_next"),
            GroupMovie(group_id=group.id, movie_id=watched_group_film.id, status="watched"),
            Lobby(
                type="open",
                status="finished",
                pool_strategy="popular",
                pool=[],
                finalists=[],
                winner_movie_ids=[winner.id],
            ),
            Lobby(
                type="open",
                status="ready",
                pool_strategy="popular",
                pool=[],
                finalists=[],
                winner_movie_ids=[ignored.id],
            ),
        ]
    )
    sync_session.commit()
    monkeypatch.setattr("app.services.embeddings.request_embeddings", _fake_request)

    stats = backfill_embeddings(sync_session, FakeClient({}), tier_enabled=True)

    assert stats == {"scanned": 4, "stale": 4, "embedded": 4, "unchanged": 0, "failed": 0}
    embedded_ids = set(sync_session.scalars(select(MovieEmbedding.movie_id)))
    assert embedded_ids == {tier_one.id, group_film.id, watched_group_film.id, winner.id}


@pytest.mark.parametrize("winner_count", [0, 1, 3])
def test_tier_gated_backfill_embeds_every_finished_lobby_winner(
    sync_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    winner_count: int,
) -> None:
    winners = [
        _tier_movie(index, title=f"Winner {index}", vote_count=5, tmdb_score=4.0)
        for index in range(1, winner_count + 1)
    ]
    control = _tier_movie(100, title="Control", vote_count=5, tmdb_score=4.0)
    group = Group(name="Friday Film Club")
    sync_session.add_all([*winners, control, group])
    sync_session.flush()
    sync_session.add(
        Lobby(
            type="group",
            group_id=group.id,
            status="finished",
            pool_strategy="popular",
            pool=[],
            finalists=[movie.id for movie in winners],
            winner_movie_ids=[movie.id for movie in winners],
            version=0,
        )
    )
    sync_session.commit()
    monkeypatch.setattr("app.services.embeddings.request_embeddings", _fake_request)

    stats = backfill_embeddings(sync_session, FakeClient({}), tier_enabled=True)

    assert stats == {
        "scanned": winner_count,
        "stale": winner_count,
        "embedded": winner_count,
        "unchanged": 0,
        "failed": 0,
    }
    assert set(sync_session.scalars(select(MovieEmbedding.movie_id))) == {movie.id for movie in winners}


def test_tier_gated_backfill_orders_by_votes_descending(sync_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    low = _tier_movie(1, title="Low", vote_count=50, tmdb_score=2.0)
    mid = _tier_movie(2, title="Mid", vote_count=700)
    high = _tier_movie(3, title="High", vote_count=5000)
    group = Group(name="Friday Film Club")
    sync_session.add_all([low, mid, high, group])
    sync_session.flush()
    sync_session.add(GroupMovie(group_id=group.id, movie_id=low.id, status="up_next"))
    sync_session.commit()
    batches: list[list[str]] = []

    def recording_request(client: FakeClient, texts: list[str], *args: object, **kwargs: object) -> list[list[float]]:
        batches.append([text.splitlines()[0] for text in texts])
        return _fake_request(client, texts)

    monkeypatch.setattr("app.services.embeddings.request_embeddings", recording_request)

    backfill_embeddings(sync_session, FakeClient({}), batch_size=1, tier_enabled=True)

    assert batches == [["Title: High"], ["Title: Mid"], ["Title: Low"]]


def test_tier_gated_backfill_reembeds_stale_and_skips_unchanged(
    sync_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    current = _tier_movie(1, title="Current")
    stale = _tier_movie(2, title="Stale")
    ignored = _tier_movie(3, title="Ignored", vote_count=5, tmdb_score=4.0)
    sync_session.add_all([current, stale, ignored])
    sync_session.flush()
    sync_session.add_all(
        [
            MovieEmbedding(
                movie_id=current.id,
                model=DEFAULT_MODEL,
                model_digest=DEFAULT_MODEL_DIGEST,
                dimensions=EMBED_DIMENSIONS,
                source_digest=movie_source_digest(current),
                embedding=fake_vector(0.1),
            ),
            MovieEmbedding(
                movie_id=stale.id,
                model=DEFAULT_MODEL,
                model_digest=DEFAULT_MODEL_DIGEST,
                dimensions=EMBED_DIMENSIONS,
                source_digest="old",
                embedding=fake_vector(0.2),
            ),
            MovieEmbedding(
                movie_id=ignored.id,
                model=DEFAULT_MODEL,
                model_digest=DEFAULT_MODEL_DIGEST,
                dimensions=EMBED_DIMENSIONS,
                source_digest="old",
                embedding=fake_vector(0.2),
            ),
        ]
    )
    sync_session.commit()
    monkeypatch.setattr("app.services.embeddings.request_embeddings", _fake_request)

    stats = backfill_embeddings(sync_session, FakeClient({}), tier_enabled=True)

    assert stats == {"scanned": 2, "stale": 1, "embedded": 1, "unchanged": 1, "failed": 0}
    rows = {row.movie_id: row for row in sync_session.scalars(select(MovieEmbedding))}
    assert rows[stale.id].source_digest == movie_source_digest(stale)
    assert rows[ignored.id].source_digest == "old"


def test_tier_gated_backfill_filters_explicit_movie_ids(sync_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    out_of_tier = _tier_movie(1, vote_count=10, tmdb_score=4.0)
    sync_session.add(out_of_tier)
    sync_session.commit()
    monkeypatch.setattr("app.services.embeddings.request_embeddings", _fake_request)

    gated = backfill_embeddings(sync_session, FakeClient({}), movie_ids=[out_of_tier.id], tier_enabled=True)
    legacy = backfill_embeddings(sync_session, FakeClient({}), movie_ids=[out_of_tier.id], tier_enabled=False)

    assert gated == {"scanned": 0, "stale": 0, "embedded": 0, "unchanged": 0, "failed": 0}
    assert legacy == {"scanned": 1, "stale": 1, "embedded": 1, "unchanged": 0, "failed": 0}
    assert [row.movie_id for row in sync_session.scalars(select(MovieEmbedding))] == [out_of_tier.id]


def test_tier_gated_backfill_counts_unchanged_and_limit(sync_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    first = _tier_movie(1, title="First")
    second = _tier_movie(2, title="Second", vote_count=900)
    sync_session.add_all([first, second])
    sync_session.commit()
    monkeypatch.setattr("app.services.embeddings.request_embeddings", _fake_request)

    first_run = backfill_embeddings(sync_session, FakeClient({}), batch_size=1, limit=1, tier_enabled=True)
    second_run = backfill_embeddings(sync_session, FakeClient({}), batch_size=1, limit=1, tier_enabled=True)

    assert first_run == {"scanned": 1, "stale": 1, "embedded": 1, "unchanged": 0, "failed": 0}
    assert second_run["scanned"] == 2
    assert second_run["stale"] == 1
    assert second_run["embedded"] == 1
    assert second_run["unchanged"] == 1
    assert second_run["failed"] == 0


def test_tier_gated_backfill_paginates_tied_and_null_votes(
    sync_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    group = Group(name="Friday Film Club")
    movies = [
        _tier_movie(1, title="Low A", vote_count=5, tmdb_score=4.0),
        _tier_movie(2, title="High A", vote_count=1000),
        _tier_movie(3, title="Null A", vote_count=None, tmdb_score=4.0),
        _tier_movie(4, title="High B", vote_count=1000),
        _tier_movie(5, title="Low B", vote_count=5, tmdb_score=4.0),
        _tier_movie(6, title="Null B", vote_count=None, tmdb_score=4.0),
        _tier_movie(7, title="High C", vote_count=1000),
    ]
    sync_session.add_all([*movies, group])
    sync_session.flush()
    sync_session.add_all([GroupMovie(group_id=group.id, movie_id=movie.id, status="up_next") for movie in movies])
    sync_session.commit()
    batches: list[list[str]] = []

    def recording_request(client: FakeClient, texts: list[str], *args: object, **kwargs: object) -> list[list[float]]:
        batches.append([text.splitlines()[0] for text in texts])
        return _fake_request(client, texts)

    monkeypatch.setattr("app.services.embeddings.request_embeddings", recording_request)

    stats = backfill_embeddings(sync_session, FakeClient({}), batch_size=2, tier_enabled=True)

    assert stats == {"scanned": 7, "stale": 7, "embedded": 7, "unchanged": 0, "failed": 0}
    flattened = [title for batch in batches for title in batch]
    assert flattened == [
        "Title: High A",
        "Title: High B",
        "Title: High C",
        "Title: Low A",
        "Title: Low B",
        "Title: Null A",
        "Title: Null B",
    ]


def test_tier_gated_backfill_counts_stale_before_limit_clip(
    sync_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    movies = [_tier_movie(index, title=f"Film {index}") for index in range(1, 4)]
    sync_session.add_all(movies)
    sync_session.commit()
    monkeypatch.setattr("app.services.embeddings.request_embeddings", _fake_request)

    stats = backfill_embeddings(sync_session, FakeClient({}), batch_size=3, limit=1, tier_enabled=True)

    assert stats == {"scanned": 3, "stale": 3, "embedded": 1, "unchanged": 0, "failed": 0}
    assert len(sync_session.scalars(select(MovieEmbedding)).all()) == 1


def test_embedding_coverage_reports_tiers_and_vote_buckets(sync_session: Session) -> None:
    eligible_embedded = _tier_movie(1, title="Eligible Embedded", vote_count=600)
    eligible_missing = _tier_movie(2, title="Eligible Missing", vote_count=2500)
    out_of_tier = _tier_movie(3, title="Out Of Tier", vote_count=50, tmdb_score=4.0)
    group_film = _tier_movie(4, title="Group Film", vote_count=5, tmdb_score=4.0)
    null_votes = _tier_movie(5, title="Null Votes", vote_count=None, tmdb_score=4.0)
    zero_votes = _tier_movie(6, title="Zero Votes", vote_count=0, tmdb_score=4.0)
    mid_votes = _tier_movie(7, title="Mid Votes", vote_count=150, tmdb_score=4.0)
    huge_votes = _tier_movie(8, title="Huge Votes", vote_count=12000)
    group = Group(name="Coverage Club")
    sync_session.add_all(
        [
            eligible_embedded,
            eligible_missing,
            out_of_tier,
            group_film,
            null_votes,
            zero_votes,
            mid_votes,
            huge_votes,
            group,
        ]
    )
    sync_session.flush()
    sync_session.add(GroupMovie(group_id=group.id, movie_id=group_film.id, status="up_next"))
    sync_session.add_all(
        [
            MovieEmbedding(
                movie_id=eligible_embedded.id,
                model=DEFAULT_MODEL,
                model_digest=DEFAULT_MODEL_DIGEST,
                dimensions=EMBED_DIMENSIONS,
                source_digest="d",
                embedding=fake_vector(0.1),
            ),
            MovieEmbedding(
                movie_id=group_film.id,
                model=DEFAULT_MODEL,
                model_digest=DEFAULT_MODEL_DIGEST,
                dimensions=EMBED_DIMENSIONS,
                source_digest="d",
                embedding=fake_vector(0.2),
            ),
            MovieEmbedding(
                movie_id=eligible_missing.id,
                model=DEFAULT_MODEL,
                model_digest="other-digest",
                dimensions=EMBED_DIMENSIONS,
                source_digest="d",
                embedding=fake_vector(0.3),
            ),
        ]
    )
    sync_session.commit()

    rows = {
        (row.tier, row.vote_bucket): row
        for row in embedding_coverage(sync_session, model=DEFAULT_MODEL, model_digest=DEFAULT_MODEL_DIGEST)
    }

    assert rows[("tier_1", "500-1999")].movies == 1
    assert rows[("tier_1", "500-1999")].embedded == 1
    assert rows[("tier_1", "500-1999")].coverage == pytest.approx(1.0)
    assert rows[("tier_1", "2000-9999")].movies == 1
    assert rows[("tier_1", "2000-9999")].embedded == 0
    assert rows[("tier_1", "10000+")].movies == 1
    assert rows[("tier_1", "10000+")].embedded == 0
    assert rows[("tier_1", "all")].movies == 3
    assert rows[("tier_1", "all")].embedded == 1
    assert rows[("tier_1", "all")].coverage == pytest.approx(1 / 3)
    assert rows[("tier_2", "1-99")].movies == 1
    assert rows[("tier_2", "1-99")].embedded == 1
    assert rows[("tier_2", "0")].movies == 0
    assert rows[("tier_2", "0")].coverage == 0.0
    assert rows[("tier_2", "all")].movies == 4
    assert rows[("tier_2", "all")].embedded == 2
    assert rows[("tier_2", "all")].coverage == pytest.approx(0.5)
    assert rows[("tier_0", "0")].movies == 2
    assert rows[("tier_0", "0")].embedded == 0
    assert rows[("tier_0", "1-99")].movies == 2
    assert rows[("tier_0", "1-99")].embedded == 1
    assert rows[("tier_0", "100-499")].movies == 1
    assert rows[("tier_0", "100-499")].embedded == 0
    assert rows[("tier_0", "500-1999")].movies == 1
    assert rows[("tier_0", "500-1999")].embedded == 1
    assert rows[("tier_0", "2000-9999")].movies == 1
    assert rows[("tier_0", "2000-9999")].embedded == 0
    assert rows[("tier_0", "10000+")].movies == 1
    assert rows[("tier_0", "10000+")].embedded == 0
    assert rows[("tier_0", "all")].movies == 8
    assert rows[("tier_0", "all")].embedded == 2


def test_tier_gated_backfill_failure_counts_attempted_stale_rows(
    sync_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    movies = [_tier_movie(index, title=f"Film {index}") for index in range(1, 4)]
    sync_session.add_all(movies)
    sync_session.commit()

    def failing_request(client: FakeClient, texts: list[str], *args: object, **kwargs: object) -> list[list[float]]:
        raise RuntimeError("ollama down")

    monkeypatch.setattr("app.services.embeddings.request_embeddings", failing_request)

    stats = backfill_embeddings(sync_session, FakeClient({}), batch_size=3, limit=1, tier_enabled=True)

    assert stats == {"scanned": 3, "stale": 3, "embedded": 0, "unchanged": 0, "failed": 1}


def test_legacy_backfill_keeps_id_order_for_explicit_movie_ids(
    sync_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    low_id = _tier_movie(1, title="Low Id", vote_count=500)
    high_votes = _tier_movie(2, title="High Votes", vote_count=50000)
    sync_session.add_all([low_id, high_votes])
    sync_session.commit()
    monkeypatch.setattr("app.services.embeddings.request_embeddings", _fake_request)

    stats = backfill_embeddings(
        sync_session,
        FakeClient({}),
        movie_ids=[low_id.id, high_votes.id],
        limit=1,
        tier_enabled=False,
    )

    assert stats == {"scanned": 2, "stale": 2, "embedded": 1, "unchanged": 0, "failed": 0}
    assert [row.movie_id for row in sync_session.scalars(select(MovieEmbedding))] == [low_id.id]


def test_tier_gated_backfill_filters_explicit_ids_through_tier_two(
    sync_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    eligible = _tier_movie(1, title="Eligible")
    posterless = _tier_movie(2, title="Posterless", poster_path=None, vote_count=50000)
    series = _tier_movie(3, title="Series", media_type="series")
    group_film = _tier_movie(4, title="Group Film", vote_count=5, tmdb_score=4.0)
    group = Group(name="Friday Film Club")
    sync_session.add_all([group_film, posterless, series, eligible, group])
    sync_session.flush()
    sync_session.add(GroupMovie(group_id=group.id, movie_id=group_film.id, status="up_next"))
    sync_session.commit()
    requested: list[list[str]] = []

    def recording_request(client: FakeClient, texts: list[str], *args: object, **kwargs: object) -> list[list[float]]:
        requested.append([text.splitlines()[0] for text in texts])
        return _fake_request(client, texts)

    monkeypatch.setattr("app.services.embeddings.request_embeddings", recording_request)

    stats = backfill_embeddings(
        sync_session,
        FakeClient({}),
        movie_ids=[group_film.id, posterless.id, eligible.id, series.id],
        tier_enabled=True,
    )

    assert stats == {"scanned": 2, "stale": 2, "embedded": 2, "unchanged": 0, "failed": 0}
    assert [title for batch in requested for title in batch] == ["Title: Eligible", "Title: Group Film"]
    assert set(sync_session.scalars(select(MovieEmbedding.movie_id))) == {eligible.id, group_film.id}
