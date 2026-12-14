import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.embedding import MovieEmbedding
from app.models.movie import Movie
from app.services.embeddings import (
    DEFAULT_MODEL,
    DEFAULT_MODEL_DIGEST,
    EMBED_DIMENSIONS,
    backfill_embeddings,
    build_movie_document,
    clean_names,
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

    assert stats == {"processed": 3, "embedded": 3, "failed": 0}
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

    assert backfill_embeddings(sync_session, FakeClient({})) == {"processed": 1, "embedded": 1, "failed": 0}
    assert backfill_embeddings(sync_session, FakeClient({})) == {"processed": 1, "embedded": 0, "failed": 0}


def test_backfill_full_scan_crosses_batches(sync_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    sync_session.add_all([Movie(tmdb_id=index, title=f"Movie {index}") for index in range(1, 4)])
    sync_session.commit()
    batches: list[int] = []

    def fake_request(client: FakeClient, texts: list[str], *args: object, **kwargs: object) -> list[list[float]]:
        batches.append(len(texts))
        return [[float(len(text) % 10)] + [0.0] * (EMBED_DIMENSIONS - 1) for text in texts]

    monkeypatch.setattr("app.services.embeddings.request_embeddings", fake_request)

    stats = backfill_embeddings(sync_session, FakeClient({}), batch_size=2)

    assert stats == {"processed": 3, "embedded": 3, "failed": 0}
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

    assert stats == {"processed": 4, "embedded": 2, "failed": 2}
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

    assert stats == {"processed": 3, "embedded": 0, "failed": 3}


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
    assert stats == {"processed": 1, "embedded": 1, "failed": 0}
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

    assert stats == {"processed": 1, "embedded": 1, "failed": 0}
    rows = list(sync_session.scalars(select(MovieEmbedding).order_by(MovieEmbedding.model_digest)))
    assert {row.model_digest for row in rows} == {"old", DEFAULT_MODEL_DIGEST}


def test_backfill_honors_movie_ids_and_limit(sync_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    movies = [Movie(tmdb_id=index, title=f"Movie {index}") for index in range(1, 4)]
    sync_session.add_all(movies)
    sync_session.commit()
    monkeypatch.setattr("app.services.embeddings.request_embeddings", _fake_request)

    assert backfill_embeddings(sync_session, FakeClient({}), movie_ids=[movies[0].id]) == {
        "processed": 1,
        "embedded": 1,
        "failed": 0,
    }
    assert len(sync_session.scalars(select(MovieEmbedding)).all()) == 1
    assert backfill_embeddings(
        sync_session,
        FakeClient({}),
        movie_ids=[movies[1].id, movies[2].id],
        batch_size=1,
        limit=1,
    ) == {"processed": 1, "embedded": 1, "failed": 0}
    assert len(sync_session.scalars(select(MovieEmbedding)).all()) == 2


def test_backfill_rejects_invalid_arguments(sync_session: Session) -> None:
    with pytest.raises(ValueError, match="dimensions"):
        backfill_embeddings(sync_session, FakeClient({}), dimensions=4096)
    with pytest.raises(ValueError, match="batch_size"):
        backfill_embeddings(sync_session, FakeClient({}), batch_size=0)
    with pytest.raises(ValueError, match="limit"):
        backfill_embeddings(sync_session, FakeClient({}), limit=-1)
