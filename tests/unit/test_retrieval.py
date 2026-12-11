import math
from collections.abc import Callable
from datetime import date

import pytest
from sqlalchemy import event, func, inspect, select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.movie import Movie
from app.services.embeddings import DEFAULT_MODEL, DEFAULT_MODEL_DIGEST, EMBED_DIMENSIONS
from app.services.retrieval import SearchFilters, reciprocal_rank_fusion, search
from app.services.retrieval.lexical import build_lexical_statement


async def test_lexical_normalises_query_whitespace(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_factory(title="Inception", vote_count=100, release_date=date(2010, 7, 16))

    hits = await search(db_session, "  Inception \n ")

    assert hits
    assert hits[0].movie.title == "Inception"


async def test_lexical_exact_title_ranks_first(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_factory(title="Inception", vote_count=100, release_date=date(2010, 7, 16))
    movie_factory(title="Interstellar", vote_count=90, release_date=date(2014, 11, 5))
    movie_factory(title="The Matrix", vote_count=80, release_date=date(1999, 3, 31))

    hits = await search(db_session, "Inception")

    assert hits
    assert hits[0].movie.title == "Inception"


async def test_lexical_tolerates_typos(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_factory(title="Inception", vote_count=100, release_date=date(2010, 7, 16))
    movie_factory(title="Interstellar", vote_count=90, release_date=date(2014, 11, 5))

    hits = await search(db_session, "Incepton")

    assert "Inception" in [hit.movie.title for hit in hits]


async def test_lexical_matches_description_without_title_trigram(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    movie_factory(
        title="The Quiet Hour",
        description="A documentary about penguins in Antarctica",
        vote_count=10,
        release_date=date(2020, 1, 1),
    )

    hits = await search(db_session, "penguins")

    assert [hit.movie.title for hit in hits] == ["The Quiet Hour"]


async def test_lexical_unaccents_titles(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_factory(title="Amélie", vote_count=100, release_date=date(2001, 4, 25))

    hits = await search(db_session, "amelie")

    assert hits
    assert hits[0].movie.title == "Amélie"


async def test_lexical_handles_null_search_vector(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_id = movie_factory(title="Inception", vote_count=100, release_date=date(2010, 7, 16))
    await db_session.execute(text("UPDATE movies SET search_vector = NULL WHERE id = :id"), {"id": movie_id})
    await db_session.commit()
    assert await db_session.scalar(select(Movie.search_vector).where(Movie.id == movie_id)) is None

    hits = await search(db_session, "Inception")

    assert hits
    assert hits[0].movie.id == movie_id
    assert all(math.isfinite(hit.score) for hit in hits)


async def test_lexical_applies_genre_and_year_filters(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    movie_factory(
        title="Dune",
        genres="Science Fiction, Adventure",
        release_date=date(2021, 10, 22),
        runtime=155,
        vote_count=100,
    )
    movie_factory(
        title="Dune",
        genres="Science Fiction, Adventure",
        release_date=date(1984, 12, 14),
        runtime=137,
        vote_count=50,
    )
    movie_factory(
        title="Dune Drifter",
        genres="Drama",
        release_date=date(2020, 1, 1),
        runtime=90,
        vote_count=10,
    )

    hits = await search(
        db_session,
        "Dune",
        SearchFilters(genres=("Science Fiction",), year_from=2000),
    )

    assert hits
    assert all(hit.movie.release_year is not None and hit.movie.release_year >= 2000 for hit in hits)
    assert all(hit.movie.title != "Dune Drifter" for hit in hits)


async def test_lexical_filters_runtime(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_factory(title="Dune", runtime=100, vote_count=100)
    middle = movie_factory(title="Dune", runtime=150, vote_count=100)
    movie_factory(title="Dune", runtime=200, vote_count=100)

    hits = await search(db_session, "Dune", SearchFilters(min_runtime=120, max_runtime=170))

    assert [hit.movie.id for hit in hits] == [middle]


async def test_lexical_filters_media_type(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_factory(title="The Bear", media_type="movie", vote_count=100)
    movie_factory(title="The Bear", media_type="series", vote_count=100)

    hits = await search(db_session, "The Bear", SearchFilters(media_type="series"))

    assert hits
    assert all(hit.movie.media_type == "series" for hit in hits)


async def test_lexical_filters_year_boundaries(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    first = movie_factory(title="Dune", release_date=date(1980, 1, 1), vote_count=100)
    last = movie_factory(title="Dune", release_date=date(1989, 12, 31), vote_count=100)
    movie_factory(title="Dune", release_date=date(1979, 12, 31), vote_count=100)

    hits = await search(db_session, "Dune", SearchFilters(year_from=1980, year_to=1989))

    assert {hit.movie.id for hit in hits} == {first, last}


async def test_lexical_filters_votes_and_exclusions(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    low = movie_factory(title="Inception", vote_count=10)
    high = movie_factory(title="Inception", vote_count=500)
    excluded = movie_factory(title="Inception", vote_count=1000)

    hits = await search(
        db_session,
        "Inception",
        SearchFilters(min_votes=100, exclude_movie_ids=(excluded,)),
    )

    ids = {hit.movie.id for hit in hits}
    assert high in ids
    assert low not in ids
    assert excluded not in ids


async def test_lexical_excludes_adult_titles(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_factory(title="Inception", vote_count=100, release_date=date(2010, 7, 16))
    movie_factory(title="Inception After Dark", adult=True, vote_count=5000)

    hits = await search(db_session, "Inception")

    assert hits
    assert all(hit.movie.title != "Inception After Dark" for hit in hits)


async def test_empty_query_returns_popular_movies(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    quiet = movie_factory(title="Quiet", vote_count=1)
    loud = movie_factory(title="Loud", vote_count=1000)

    hits = await search(db_session, "")

    assert [hit.movie.id for hit in hits][:2] == [loud, quiet]


async def test_browse_applies_filters(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_factory(title="Movie", media_type="movie", vote_count=1000)
    series = movie_factory(title="Series", media_type="series", vote_count=1000)
    movie_factory(title="Adult", adult=True, media_type="series", vote_count=2000)

    hits = await search(db_session, "", SearchFilters(media_type="series"))

    assert [hit.movie.id for hit in hits] == [series]


async def test_lexical_returns_empty_when_nothing_matches(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    movie_factory(title="Inception", vote_count=100)

    assert await search(db_session, "zzzzzz") == []


async def test_search_rejects_non_positive_limit(db_session: AsyncSession) -> None:
    with pytest.raises(ValueError, match="limit must be positive"):
        await search(db_session, "Inception", limit=0)


async def test_trigger_refreshes_search_vector_on_update(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    movie_id = movie_factory(
        title="The Quiet Hour",
        description="A story about mountains",
        vote_count=10,
        release_date=date(2020, 1, 1),
    )
    await db_session.execute(
        text("UPDATE movies SET description = 'A documentary about penguins' WHERE id = :id"),
        {"id": movie_id},
    )
    await db_session.commit()

    hits = await search(db_session, "penguins")

    assert [hit.movie.id for hit in hits] == [movie_id]


async def test_trigger_replaces_old_search_terms(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_id = movie_factory(
        title="The Quiet Hour",
        description="A documentary about penguins",
        vote_count=10,
        release_date=date(2020, 1, 1),
    )
    await db_session.execute(
        text("UPDATE movies SET description = 'A story about mountains' WHERE id = :id"),
        {"id": movie_id},
    )
    await db_session.commit()

    assert await search(db_session, "penguins") == []
    assert [hit.movie.id for hit in await search(db_session, "mountains")] == [movie_id]


async def test_trigger_refreshes_genres_and_release_year(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    movie_id = movie_factory(
        title="Dune",
        genres="Drama",
        release_date=date(1984, 12, 14),
        vote_count=100,
    )
    await db_session.execute(
        text("UPDATE movies SET genres = 'Science Fiction, Adventure', release_date = '2021-10-22' WHERE id = :id"),
        {"id": movie_id},
    )
    await db_session.commit()

    row = (
        await db_session.execute(
            text("SELECT genres_arr, release_year FROM movies WHERE id = :id"),
            {"id": movie_id},
        )
    ).one()
    assert row[0] == ["Science Fiction", "Adventure"]
    assert row[1] == 2021


@pytest.mark.parametrize(
    ("field", "value", "query"),
    [
        ("actors", "Tom Hanks", "Tom Hanks"),
        ("director", "Denis Villeneuve", "Villeneuve"),
        ("keywords", "time travel", "time travel"),
        ("original_title", "Dune: Part Two", "Dune Part Two"),
    ],
)
async def test_lexical_matches_weighted_fields(
    db_session: AsyncSession,
    movie_factory: Callable[..., int],
    field: str,
    value: str,
    query: str,
) -> None:
    movie_id = movie_factory(title="Zeta", vote_count=10, **{field: value})

    hits = await search(db_session, query)

    assert movie_id in [hit.movie.id for hit in hits]


def test_retrieval_columns_are_deferred() -> None:
    mapper = inspect(Movie)
    assert mapper.attrs["search_vector"].deferred


def test_compiled_lexical_statement_uses_indexable_operators() -> None:
    statement = build_lexical_statement("Incepton", SearchFilters(), 20)
    compiled = str(statement.compile(dialect=postgresql.dialect()))

    assert "@@" in compiled
    assert "movies.title %" in compiled


async def test_lexical_match_uses_both_gin_indexes(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_factory(title="Inception", vote_count=100, release_date=date(2010, 7, 16))
    await db_session.execute(text("SET LOCAL enable_seqscan = off"))
    plan = (
        await db_session.execute(
            text(
                """
                EXPLAIN
                SELECT id FROM movies
                WHERE search_vector @@ websearch_to_tsquery('simple', unaccent('Incepton'))
                   OR title % 'Incepton'
                """
            )
        )
    ).scalars()
    plan_text = "\n".join(plan)

    assert "ix_movies_search_vector" in plan_text
    assert "ix_movies_title_trgm" in plan_text


async def test_prefix_bonus_escapes_like_wildcards(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    exact = movie_factory(title="100% Wolf", vote_count=10)
    movie_factory(title="1000 Wolves", vote_count=10)
    movie_factory(title="100_ Wolves", vote_count=10)

    hits = await search(db_session, "100%")

    assert hits
    assert hits[0].movie.id == exact


async def _insert_embedding(
    db_session: AsyncSession,
    movie_id: int,
    vector: list[float],
    *,
    model: str = DEFAULT_MODEL,
    model_digest: str = DEFAULT_MODEL_DIGEST,
    dimensions: int | None = None,
) -> None:
    await db_session.execute(
        text(
            """
            INSERT INTO movie_embeddings (movie_id, model, model_digest, dimensions, source_digest, embedding)
            VALUES (:movie_id, :model, :model_digest, :dimensions, :source_digest, CAST(:vector AS vector))
            """
        ),
        {
            "movie_id": movie_id,
            "model": model,
            "model_digest": model_digest,
            "dimensions": len(vector) if dimensions is None else dimensions,
            "source_digest": "test",
            "vector": str(vector),
        },
    )
    await db_session.commit()


async def test_vector_strategy_returns_nearest_movie(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    beta = movie_factory(title="Beta", vote_count=10)
    alpha = movie_factory(title="Alpha", vote_count=10)
    alpha_vector = [1.0] + [0.0] * (EMBED_DIMENSIONS - 1)
    beta_vector = [0.0] * (EMBED_DIMENSIONS - 1) + [1.0]
    await _insert_embedding(db_session, beta, beta_vector)
    await _insert_embedding(db_session, alpha, alpha_vector)

    hits = await search(
        db_session,
        "",
        strategy="vector",
        query_vector=alpha_vector,
        model=DEFAULT_MODEL,
        model_digest=DEFAULT_MODEL_DIGEST,
    )

    assert [hit.movie.id for hit in hits] == [alpha, beta]
    assert hits[0].score == pytest.approx(1.0)
    assert hits[1].score == pytest.approx(0.0)


async def test_vector_applies_filters(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    match = movie_factory(
        title="Match",
        genres="Horror",
        release_date=date(2020, 1, 1),
        vote_count=100,
    )
    wrong_genre = movie_factory(
        title="Comedy",
        genres="Comedy",
        release_date=date(2020, 1, 1),
        vote_count=100,
    )
    old = movie_factory(
        title="Old",
        genres="Horror",
        release_date=date(1990, 1, 1),
        vote_count=100,
    )
    low = movie_factory(
        title="Low",
        genres="Horror",
        release_date=date(2020, 1, 1),
        vote_count=1,
    )
    excluded = movie_factory(
        title="Excluded",
        genres="Horror",
        release_date=date(2020, 1, 1),
        vote_count=100,
    )
    adult = movie_factory(title="Adult", adult=True, vote_count=100)
    vector = [1.0] + [0.0] * (EMBED_DIMENSIONS - 1)
    for movie_id in (match, wrong_genre, old, low, excluded, adult):
        await _insert_embedding(db_session, movie_id, vector)

    hits = await search(
        db_session,
        "",
        SearchFilters(
            genres=("Horror",),
            year_from=2000,
            min_votes=10,
            exclude_movie_ids=(excluded,),
        ),
        strategy="vector",
        query_vector=vector,
        model=DEFAULT_MODEL,
        model_digest=DEFAULT_MODEL_DIGEST,
    )

    assert {hit.movie.id for hit in hits} == {match}


async def test_vector_ignores_other_model_digests(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    active = movie_factory(title="Active", vote_count=10)
    retired = movie_factory(title="Retired", vote_count=10)
    vector = [1.0] + [0.0] * (EMBED_DIMENSIONS - 1)
    await _insert_embedding(db_session, active, vector)
    await _insert_embedding(db_session, retired, vector, model_digest="old")

    hits = await search(
        db_session,
        "",
        strategy="vector",
        query_vector=vector,
        model=DEFAULT_MODEL,
        model_digest=DEFAULT_MODEL_DIGEST,
    )

    ids = [hit.movie.id for hit in hits]
    assert active in ids
    assert retired not in ids


async def test_vector_sets_hnsw_search_settings(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie = movie_factory(title="Alpha", vote_count=10)
    vector = [1.0] + [0.0] * (EMBED_DIMENSIONS - 1)
    await _insert_embedding(db_session, movie, vector)

    await search(
        db_session,
        "",
        strategy="vector",
        query_vector=vector,
        model=DEFAULT_MODEL,
        model_digest=DEFAULT_MODEL_DIGEST,
    )

    assert await db_session.scalar(select(func.current_setting("hnsw.ef_search"))) == "100"
    assert await db_session.scalar(select(func.current_setting("hnsw.iterative_scan"))) == "strict_order"


async def test_vector_candidate_depth_follows_larger_limits(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    movie = movie_factory(title="Alpha", vote_count=10)
    vector = [1.0] + [0.0] * (EMBED_DIMENSIONS - 1)
    await _insert_embedding(db_session, movie, vector)

    await search(
        db_session,
        "",
        strategy="vector",
        query_vector=vector,
        model=DEFAULT_MODEL,
        model_digest=DEFAULT_MODEL_DIGEST,
        limit=150,
    )

    assert await db_session.scalar(select(func.current_setting("hnsw.ef_search"))) == "150"


async def test_hnsw_settings_precede_the_vector_query(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    movie = movie_factory(title="Alpha", vote_count=10)
    vector = [1.0] + [0.0] * (EMBED_DIMENSIONS - 1)
    await _insert_embedding(db_session, movie, vector)
    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany) -> None:
        statements.append(statement)

    sync_engine = db_session.bind.sync_engine
    event.listen(sync_engine, "before_cursor_execute", record)
    try:
        await search(
            db_session,
            "",
            strategy="vector",
            query_vector=vector,
            model=DEFAULT_MODEL,
            model_digest=DEFAULT_MODEL_DIGEST,
        )
    finally:
        event.remove(sync_engine, "before_cursor_execute", record)

    setting_positions = [index for index, statement in enumerate(statements) if "set_config" in statement]
    vector_position = next(
        index
        for index, statement in enumerate(statements)
        if "movie_embeddings" in statement and "SELECT" in statement.upper()
    )
    assert setting_positions
    assert max(setting_positions) < vector_position


async def test_vector_ignores_mismatched_dimension_metadata(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    movie = movie_factory(title="Alpha", vote_count=10)
    vector = [1.0] + [0.0] * (EMBED_DIMENSIONS - 1)
    await _insert_embedding(db_session, movie, vector, dimensions=768)

    hits = await search(
        db_session,
        "",
        strategy="vector",
        query_vector=vector,
        model=DEFAULT_MODEL,
        model_digest=DEFAULT_MODEL_DIGEST,
    )

    assert hits == []


def test_reciprocal_rank_fusion_prefers_shared_results() -> None:
    fused = reciprocal_rank_fusion([[1, 2, 3], [4, 2]])

    ids = [movie_id for movie_id, _score in fused]
    assert ids[0] == 2
    assert set(ids) == {1, 2, 3, 4}


def test_reciprocal_rank_fusion_scores_and_tie_break() -> None:
    scores = dict(reciprocal_rank_fusion([[1, 2], [3, 2]]))

    assert scores[2] == pytest.approx(2 / 62)
    assert scores[1] == pytest.approx(1 / 61)
    assert [movie_id for movie_id, _ in reciprocal_rank_fusion([[2], [1]])] == [1, 2]


async def test_hybrid_marks_movies_found_by_both_sources(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    inception = movie_factory(title="Inception", vote_count=100, release_date=date(2010, 7, 16))
    movie_factory(title="Interstellar", vote_count=90, release_date=date(2014, 11, 5))
    vector = [1.0] + [0.0] * (EMBED_DIMENSIONS - 1)
    await _insert_embedding(db_session, inception, vector)

    hits = await search(
        db_session,
        "Inception",
        strategy="hybrid",
        query_vector=vector,
        model=DEFAULT_MODEL,
        model_digest=DEFAULT_MODEL_DIGEST,
    )

    assert hits
    assert hits[0].movie.id == inception
    assert hits[0].sources == ("lexical", "vector")


async def test_hybrid_falls_back_to_lexical(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_factory(title="Inception", vote_count=100, release_date=date(2010, 7, 16))

    hits = await search(db_session, "Inception", strategy="hybrid")

    assert hits
    assert hits[0].sources == ("lexical",)


async def test_hybrid_requires_model_with_query_vector(db_session: AsyncSession) -> None:
    vector = [1.0] + [0.0] * (EMBED_DIMENSIONS - 1)

    with pytest.raises(ValueError, match="model and model_digest"):
        await search(db_session, "Inception", strategy="hybrid", query_vector=vector)


async def test_hybrid_raises_without_vector_candidates(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    movie_factory(title="Inception", vote_count=100)
    vector = [1.0] + [0.0] * (EMBED_DIMENSIONS - 1)

    with pytest.raises(ValueError, match="no vector candidates"):
        await search(
            db_session,
            "Inception",
            strategy="hybrid",
            query_vector=vector,
            model=DEFAULT_MODEL,
            model_digest=DEFAULT_MODEL_DIGEST,
        )


async def test_hybrid_returns_empty_when_filters_exclude_all(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    movie = movie_factory(title="Inception", vote_count=100, release_date=date(2010, 7, 16))
    vector = [1.0] + [0.0] * (EMBED_DIMENSIONS - 1)
    await _insert_embedding(db_session, movie, vector)

    hits = await search(
        db_session,
        "Inception",
        SearchFilters(year_from=3000),
        strategy="hybrid",
        query_vector=vector,
        model=DEFAULT_MODEL,
        model_digest=DEFAULT_MODEL_DIGEST,
    )

    assert hits == []


async def test_hybrid_includes_vector_only_results(db_session: AsyncSession, movie_factory: Callable[..., int]) -> None:
    movie_factory(title="Inception", vote_count=100, release_date=date(2010, 7, 16))
    vector_only = movie_factory(title="Unrelated", vote_count=10)
    vector = [1.0] + [0.0] * (EMBED_DIMENSIONS - 1)
    await _insert_embedding(db_session, vector_only, vector)

    hits = await search(
        db_session,
        "Inception",
        strategy="hybrid",
        query_vector=vector,
        model=DEFAULT_MODEL,
        model_digest=DEFAULT_MODEL_DIGEST,
    )

    by_id = {hit.movie.id: hit for hit in hits}
    assert vector_only in by_id
    assert by_id[vector_only].sources == ("vector",)


async def test_lexical_strategy_returns_lexical_sources(
    db_session: AsyncSession, movie_factory: Callable[..., int]
) -> None:
    movie_factory(title="Inception", vote_count=100, release_date=date(2010, 7, 16))

    hits = await search(db_session, "Inception", strategy="lexical")

    assert hits
    assert hits[0].sources == ("lexical",)


async def test_search_rejects_limit_above_the_cap(db_session: AsyncSession) -> None:
    with pytest.raises(ValueError, match="1000"):
        await search(db_session, "Inception", limit=1001)


async def test_vector_requires_query_vector(db_session: AsyncSession) -> None:
    with pytest.raises(ValueError, match="query_vector"):
        await search(db_session, "Inception", strategy="vector")


async def test_search_rejects_unknown_strategy(db_session: AsyncSession) -> None:
    with pytest.raises(ValueError, match="unsupported strategy"):
        await search(db_session, "Inception", strategy="dense")


async def test_search_rejects_wrong_query_vector_dimensions(db_session: AsyncSession) -> None:
    with pytest.raises(ValueError, match="dimensions"):
        await search(
            db_session,
            "Inception",
            strategy="vector",
            query_vector=[1.0],
            model=DEFAULT_MODEL,
            model_digest=DEFAULT_MODEL_DIGEST,
        )
