import json
import math
import sys
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.embedding import MovieEmbedding
from app.services.embeddings import DEFAULT_MODEL_DIGEST, EMBED_DIMENSIONS
from app.services.retrieval.evaluation import (
    QueryCase,
    aggregate,
    load_manual_queries,
    parse_strategies,
    recall_at,
    score_hits,
    write_report,
)
from scripts.eval_retrieval import evaluate, hybrid_hits, lexical_hits, main, naive_hits, vector_hits


def test_parse_strategies_allows_naive_and_lexical() -> None:
    assert parse_strategies("naive, lexical") == ["naive", "lexical"]


def test_parse_strategies_allows_vector_and_hybrid() -> None:
    assert parse_strategies("vector, hybrid") == ["vector", "hybrid"]


def test_parse_strategies_rejects_empty() -> None:
    with pytest.raises(ValueError, match="at least one strategy"):
        parse_strategies(" , ")


def test_parse_strategies_reports_unknown_strategy() -> None:
    with pytest.raises(ValueError, match="unsupported strategies: lexcial"):
        parse_strategies("lexcial")


def test_load_manual_queries_accepts_valid_file(tmp_path: Path) -> None:
    path = tmp_path / "queries.json"
    path.write_text(
        json.dumps({"queries": [{"query": "Inception", "expected": [1], "category": "title"}]}),
        encoding="utf-8",
    )

    assert load_manual_queries(path) == [QueryCase("Inception", frozenset({1}), "title")]


def test_load_manual_queries_rejects_unknown_category(tmp_path: Path) -> None:
    path = tmp_path / "queries.json"
    path.write_text(
        json.dumps({"queries": [{"query": "Inception", "expected": [1], "category": "unknown"}]}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="invalid query category"):
        load_manual_queries(path)


def test_load_manual_queries_rejects_empty_expected(tmp_path: Path) -> None:
    path = tmp_path / "queries.json"
    path.write_text(
        json.dumps({"queries": [{"query": "Inception", "expected": [], "category": "title"}]}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="invalid expected ids"):
        load_manual_queries(path)


def test_recall_at_counts_relevant_hits_in_top_k() -> None:
    assert recall_at([1, 3, 2], frozenset({1, 2}), 2) == 0.5
    assert recall_at([1, 2], frozenset({1, 2}), 10) == 1.0


def test_rank_one_scores_better_than_rank_two() -> None:
    first = score_hits("Inception", "title", [1, 2], frozenset({1}))
    second = score_hits("Inception", "title", [2, 1], frozenset({1}))

    assert first.mrr10 == 1.0
    assert second.mrr10 == 0.5
    assert first.ndcg10 > second.ndcg10


def test_ndcg_uses_the_ideal_ranking() -> None:
    perfect = score_hits("Inception", "title", [1], frozenset({1}))
    second = score_hits("Inception", "title", [2, 1], frozenset({1}))

    assert perfect.ndcg10 == pytest.approx(1.0)
    assert second.ndcg10 == pytest.approx(1 / math.log2(3))


def test_aggregate_reports_mean_metrics() -> None:
    scores = [
        score_hits("Inception", "title", [1], frozenset({1})),
        score_hits("Inception", "title", [2], frozenset({1})),
    ]

    overall = aggregate(scores)

    assert overall["count"] == 2.0
    assert overall["mrr10"] == 0.5
    assert overall["recall10"] == 0.5


def test_write_report_lists_every_category_and_count(tmp_path: Path) -> None:
    cases = [
        QueryCase("Inception", frozenset({1}), "title"),
        QueryCase("Incepton", frozenset({2}), "typo"),
    ]
    results = {
        "lexical": [
            score_hits("Inception", "title", [1], cases[0].expected),
            score_hits("Incepton", "typo", [2], cases[1].expected),
        ]
    }

    write_report(tmp_path, results, cases)

    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "- queries: 2" in report
    assert "## title" in report
    assert "## typo" in report
    assert "| lexical |" in report
    payload = json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))
    assert payload["queries"] == 2
    assert payload["categories"] == {"title": 1, "typo": 1}
    assert len(payload["results"]["lexical"]) == 2


async def test_lexical_hits_use_tmdb_ids(db_session: AsyncSession, movie_factory) -> None:
    movie_factory(title="Inception", tmdb_id=999999, vote_count=100, release_date=date(2010, 7, 16))

    hits = await lexical_hits(db_session, "Inception", 10)

    assert hits == [999999]


async def test_naive_hits_exclude_adult_and_missing_tmdb_ids(db_session: AsyncSession, movie_factory) -> None:
    movie_factory(title="Inception", tmdb_id=111, vote_count=100)
    movie_factory(title="Inception", adult=True, tmdb_id=222, vote_count=5000)
    movie_factory(title="Inception", tmdb_id=None, vote_count=5000)

    assert await naive_hits(db_session, "Inception", 10) == [111]


def _vector() -> list[float]:
    return [1.0] + [0.0] * (EMBED_DIMENSIONS - 1)


async def _add_embedding(db_session: AsyncSession, movie_id: int) -> None:
    db_session.add(
        MovieEmbedding(
            movie_id=movie_id,
            model=Settings(_env_file=None).embedding_model,
            model_digest=DEFAULT_MODEL_DIGEST,
            dimensions=EMBED_DIMENSIONS,
            source_digest="test",
            embedding=_vector(),
        )
    )
    await db_session.commit()


async def test_evaluate_dispatches_vector_and_hybrid(monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession) -> None:
    calls: list[tuple[str, str]] = []

    async def fake_vector(session, client, query, limit, settings):
        calls.append(("vector", query))
        return []

    async def fake_hybrid(session, client, query, limit, settings):
        calls.append(("hybrid", query))
        return []

    monkeypatch.setattr("scripts.eval_retrieval.vector_hits", fake_vector)
    monkeypatch.setattr("scripts.eval_retrieval.hybrid_hits", fake_hybrid)
    cases = [QueryCase("Inception", frozenset({1}), "title")]
    settings = Settings(_env_file=None)

    await evaluate(db_session, "vector", cases, 10, None, settings)
    await evaluate(db_session, "hybrid", cases, 10, None, settings)

    assert calls == [("vector", "Inception"), ("hybrid", "Inception")]


async def test_vector_hits_use_the_query_vector(
    monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession, movie_factory
) -> None:
    movie_id = movie_factory(title="Inception", tmdb_id=999, vote_count=100)
    await _add_embedding(db_session, movie_id)
    monkeypatch.setattr("scripts.eval_retrieval._query_vector", lambda client, query, settings: _vector())

    hits = await vector_hits(db_session, None, "Inception", 10, Settings(_env_file=None))

    assert hits == [999]


async def test_hybrid_hits_pass_the_query_text(
    monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession, movie_factory
) -> None:
    movie_id = movie_factory(title="Inception", tmdb_id=999, vote_count=100)
    await _add_embedding(db_session, movie_id)
    monkeypatch.setattr("scripts.eval_retrieval._query_vector", lambda client, query, settings: _vector())

    hits = await hybrid_hits(db_session, None, "Inception", 10, Settings(_env_file=None))

    assert hits == [999]


async def test_eval_cli_rejects_unknown_strategy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["eval_retrieval.py", "--strategies", "dense"])

    with pytest.raises(SystemExit) as excinfo:
        await main()

    assert excinfo.value.code == 2


async def test_eval_cli_rejects_non_positive_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["eval_retrieval.py", "--limit", "0"])

    with pytest.raises(SystemExit) as excinfo:
        await main()

    assert excinfo.value.code == 2


async def test_eval_cli_reports_missing_queries_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        ["eval_retrieval.py", "--queries", str(tmp_path / "missing.json"), "--strategies", "lexical"],
    )

    with pytest.raises(SystemExit) as excinfo:
        await main()

    assert excinfo.value.code == 2
