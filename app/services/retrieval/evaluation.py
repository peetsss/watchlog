from __future__ import annotations

import json
import math
import statistics
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

CATEGORY_ORDER: Final[tuple[str, ...]] = ("title", "typo", "actor", "director", "genre", "polish", "vibe")
VALID_CATEGORIES: Final[frozenset[str]] = frozenset(CATEGORY_ORDER)
ALLOWED_STRATEGIES: Final[frozenset[str]] = frozenset({"naive", "lexical"})


@dataclass(frozen=True)
class QueryCase:
    query: str
    expected: frozenset[int]
    category: str


@dataclass
class QueryScore:
    query: str
    category: str
    recall10: float
    recall20: float
    mrr10: float
    ndcg10: float
    hits: list[int]


def parse_strategies(raw: str) -> list[str]:
    strategies = [strategy.strip() for strategy in raw.split(",") if strategy.strip()]
    if not strategies:
        raise ValueError("at least one strategy is required")
    unknown = sorted(set(strategies) - ALLOWED_STRATEGIES)
    if unknown:
        embeddings_only = sorted(set(unknown) & {"vector", "hybrid"})
        if embeddings_only:
            raise ValueError(f"query embeddings are not available for: {', '.join(embeddings_only)}")
        raise ValueError(f"unsupported strategies: {', '.join(unknown)}")
    return strategies


def load_manual_queries(path: Path) -> list[QueryCase]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("queries"), list):
        raise ValueError(f"invalid queries file: {path}")
    cases: list[QueryCase] = []
    for item in payload["queries"]:
        if not isinstance(item, dict):
            raise ValueError(f"invalid query entry: {item!r}")
        query = item.get("query")
        expected = item.get("expected")
        category = item.get("category")
        if not isinstance(query, str) or not query.strip():
            raise ValueError(f"invalid query entry: {item!r}")
        if not isinstance(category, str) or category not in VALID_CATEGORIES:
            raise ValueError(f"invalid query category: {item!r}")
        if not isinstance(expected, list) or not expected or not all(isinstance(value, int) for value in expected):
            raise ValueError(f"invalid expected ids: {item!r}")
        cases.append(QueryCase(query=query, expected=frozenset(expected), category=category))
    return cases


def recall_at(hits: list[int], expected: frozenset[int], k: int) -> float:
    relevant = sum(1 for movie_id in hits[:k] if movie_id in expected)
    return relevant / len(expected) if expected else 0.0


def score_hits(query: str, category: str, hits: list[int], expected: frozenset[int]) -> QueryScore:
    relevance = [1 if movie_id in expected else 0 for movie_id in hits]
    first = next((index for index, rel in enumerate(relevance[:10]) if rel), None)
    dcg = sum(rel / math.log2(index + 2) for index, rel in enumerate(relevance[:10]))
    idcg = sum(1.0 / math.log2(index + 2) for index in range(min(len(expected), 10)))
    return QueryScore(
        query=query,
        category=category,
        recall10=recall_at(hits, expected, 10),
        recall20=recall_at(hits, expected, 20),
        mrr10=1.0 / (first + 1) if first is not None else 0.0,
        ndcg10=dcg / idcg if idcg else 0.0,
        hits=hits,
    )


def aggregate(scores: Sequence[QueryScore]) -> dict[str, float]:
    return {
        "recall10": statistics.mean(score.recall10 for score in scores) if scores else 0.0,
        "recall20": statistics.mean(score.recall20 for score in scores) if scores else 0.0,
        "mrr10": statistics.mean(score.mrr10 for score in scores) if scores else 0.0,
        "ndcg10": statistics.mean(score.ndcg10 for score in scores) if scores else 0.0,
        "count": float(len(scores)),
    }


def write_report(
    out_dir: Path,
    results: dict[str, list[QueryScore]],
    cases: Sequence[QueryCase],
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    category_counts: dict[str, int] = defaultdict(int)
    for case in cases:
        category_counts[case.category] += 1

    payload = {
        "queries": len(cases),
        "categories": dict(category_counts),
        "results": {
            strategy: [
                {
                    "query": score.query,
                    "category": score.category,
                    "recall10": score.recall10,
                    "recall20": score.recall20,
                    "mrr10": score.mrr10,
                    "ndcg10": score.ndcg10,
                    "hits": score.hits,
                }
                for score in scores
            ]
            for strategy, scores in results.items()
        },
    }
    (out_dir / "results.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

    lines = [
        "# Retrieval strategy evaluation",
        "",
        f"- queries: {len(cases)} ({dict(sorted(category_counts.items()))})",
        "",
        "## Overall",
        "",
        "| strategy | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for strategy, scores in results.items():
        overall = aggregate(scores)
        lines.append(
            f"| {strategy} | {overall['recall10']:.3f} | {overall['recall20']:.3f} "
            f"| {overall['mrr10']:.3f} | {overall['ndcg10']:.3f} | {int(overall['count'])} |"
        )
    for category in CATEGORY_ORDER:
        rows = {
            strategy: aggregate([score for score in scores if score.category == category])
            for strategy, scores in results.items()
        }
        if not any(row["count"] > 0 for row in rows.values()):
            continue
        lines.extend(["", f"## {category}", ""])
        lines.append("| strategy | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for strategy, overall in rows.items():
            if overall["count"] == 0:
                continue
            lines.append(
                f"| {strategy} | {overall['recall10']:.3f} | {overall['recall20']:.3f} "
                f"| {overall['mrr10']:.3f} | {overall['ndcg10']:.3f} | {int(overall['count'])} |"
            )
    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
