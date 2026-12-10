import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.retrieval.evaluation import (
    QueryCase,
    aggregate,
    load_manual_queries,
    parse_strategies,
    recall_at,
    score_hits,
    write_report,
)
from scripts.eval_retrieval import lexical_hits


def test_parse_strategies_allows_naive_and_lexical() -> None:
    assert parse_strategies("naive, lexical") == ["naive", "lexical"]


def test_parse_strategies_rejects_vector() -> None:
    with pytest.raises(ValueError, match="query embeddings are not available"):
        parse_strategies("lexical,vector")


def test_parse_strategies_rejects_empty() -> None:
    with pytest.raises(ValueError, match="at least one strategy"):
        parse_strategies(" , ")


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
    assert "## title" in report
    assert "## typo" in report
    assert "| lexical |" in report
    assert (tmp_path / "results.json").exists()


async def test_lexical_hits_use_tmdb_ids(db_session: AsyncSession, movie_factory) -> None:
    movie_factory(title="Inception", tmdb_id=999999, vote_count=100, release_date=date(2010, 7, 16))

    hits = await lexical_hits(db_session, "Inception", 10)

    assert hits == [999999]
