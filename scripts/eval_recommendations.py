from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import Settings  # noqa: E402
from app.core.db import create_engine, create_sessionmaker  # noqa: E402
from app.models.embedding import MovieEmbedding  # noqa: E402
from app.models.group import Group  # noqa: E402
from app.models.movie import Movie  # noqa: E402
from app.services.embeddings import EMBED_DIMENSIONS  # noqa: E402
from app.services.recommendations import (  # noqa: E402
    centroid_for_movie_ids,
    diverse_popular_pool,
    genre_diversity,
    popular_pool,
    random_pool,
    rank_by_centroid,
    taste_movie_ids,
    watched_movie_ids,
)
from app.services.vector_index import embedding_matches  # noqa: E402

TOP_K: Final[int] = 25
DEFAULT_OUT: Final[Path] = Path("/tmp/watchlog-recommendation-eval")
STRATEGIES: Final[tuple[str, ...]] = ("taste", "popularity", "fallback", "random")


@dataclass(frozen=True)
class EvaluationCase:
    group_id: UUID
    held_out_movie_id: int
    signal_movie_ids: tuple[int, ...]
    excluded_movie_ids: frozenset[int]


@dataclass
class StrategyResult:
    hits: list[bool] = field(default_factory=list)
    diversity: list[float] = field(default_factory=list)

    def add(self, held_out_movie_id: int, hits: Sequence[int], genres: Sequence[Sequence[str] | None]) -> None:
        self.hits.append(held_out_movie_id in hits)
        self.diversity.append(genre_diversity(genres))

    @property
    def hit_rate(self) -> float:
        return sum(self.hits) / len(self.hits) if self.hits else 0.0

    @property
    def mean_diversity(self) -> float:
        return sum(self.diversity) / len(self.diversity) if self.diversity else 0.0


def parse_args() -> tuple[argparse.ArgumentParser, argparse.Namespace]:
    parser = argparse.ArgumentParser(description="Evaluate group recommendation pools.")
    parser.add_argument("--source", choices=("auto", "groups", "synthetic"), default="auto")
    parser.add_argument("--limit", type=int, default=TOP_K)
    parser.add_argument("--min-signals", type=int, default=2)
    parser.add_argument("--synthetic-groups", type=int, default=10)
    parser.add_argument("--synthetic-likes", type=int, default=5)
    parser.add_argument("--random-trials", type=int, default=20)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    return parser, parser.parse_args()


async def build_group_cases(
    session: AsyncSession,
    settings: Settings,
    min_signals: int,
) -> list[EvaluationCase]:
    group_ids = list(await session.scalars(select(Group.id).order_by(Group.name, Group.id)))
    cases: list[EvaluationCase] = []
    for group_id in group_ids:
        signals = await taste_movie_ids(session, group_id)
        embedded = set(
            await session.scalars(
                select(MovieEmbedding.movie_id).where(
                    MovieEmbedding.movie_id.in_(signals),
                    *embedding_matches(
                        settings.embedding_model,
                        settings.embedding_model_digest,
                        EMBED_DIMENSIONS,
                    ),
                )
            )
        )
        signals = [movie_id for movie_id in signals if movie_id in embedded]
        if len(signals) < min_signals:
            continue
        watched = await watched_movie_ids(session, group_id)
        for held_out in signals:
            cases.append(
                EvaluationCase(
                    group_id=group_id,
                    held_out_movie_id=held_out,
                    signal_movie_ids=tuple(movie_id for movie_id in signals if movie_id != held_out),
                    excluded_movie_ids=frozenset(watched - {held_out}),
                )
            )
    return cases


async def build_synthetic_cases(
    session: AsyncSession,
    settings: Settings,
    *,
    group_count: int,
    likes: int,
    seed: int,
) -> list[EvaluationCase]:
    embedded = list(
        await session.scalars(
            select(MovieEmbedding.movie_id)
            .where(
                *embedding_matches(
                    settings.embedding_model,
                    settings.embedding_model_digest,
                    EMBED_DIMENSIONS,
                )
            )
            .order_by(MovieEmbedding.movie_id)
        )
    )
    if not embedded:
        return []
    rng = random.Random(seed)
    seeds = rng.sample(embedded, min(group_count, len(embedded)))
    cases: list[EvaluationCase] = []
    for seed_movie_id in seeds:
        centroid = await centroid_for_movie_ids(
            session,
            [seed_movie_id],
            model=settings.embedding_model,
            model_digest=settings.embedding_model_digest,
        )
        if centroid is None:
            continue
        hits = await rank_by_centroid(
            session,
            centroid,
            exclude_movie_ids=set(),
            size=likes,
            model=settings.embedding_model,
            model_digest=settings.embedding_model_digest,
        )
        if len(hits) < 2:
            continue
        for held_out in hits:
            cases.append(
                EvaluationCase(
                    group_id=uuid5(NAMESPACE_URL, f"recommendation-eval:{seed_movie_id}"),
                    held_out_movie_id=held_out,
                    signal_movie_ids=tuple(movie_id for movie_id in hits if movie_id != held_out),
                    excluded_movie_ids=frozenset(),
                )
            )
    return cases


async def movie_genres(
    session: AsyncSession,
    movie_ids: Sequence[int],
) -> list[Sequence[str] | None]:
    if not movie_ids:
        return []
    rows = await session.execute(select(Movie.id, Movie.genres_arr).where(Movie.id.in_(movie_ids)))
    by_id = {int(movie_id): genres for movie_id, genres in rows}
    return [by_id.get(movie_id) for movie_id in movie_ids]


async def select_cases(
    session: AsyncSession,
    settings: Settings,
    *,
    source: str,
    min_signals: int,
    synthetic_groups: int,
    synthetic_likes: int,
    seed: int,
) -> tuple[str, list[EvaluationCase]]:
    if source in {"auto", "groups"}:
        cases = await build_group_cases(session, settings, min_signals)
        if cases:
            return "groups", cases
    if source in {"auto", "synthetic"}:
        cases = await build_synthetic_cases(
            session,
            settings,
            group_count=synthetic_groups,
            likes=synthetic_likes,
            seed=seed,
        )
        return "synthetic", cases
    return "groups", []


async def evaluate(
    session: AsyncSession,
    cases: Sequence[EvaluationCase],
    settings: Settings,
    *,
    limit: int,
    random_trials: int,
    seed: int,
) -> dict[str, StrategyResult]:
    results = {strategy: StrategyResult() for strategy in STRATEGIES}
    for case in cases:
        centroid = await centroid_for_movie_ids(
            session,
            case.signal_movie_ids,
            model=settings.embedding_model,
            model_digest=settings.embedding_model_digest,
        )
        if centroid is not None:
            taste_hits = await rank_by_centroid(
                session,
                centroid,
                exclude_movie_ids=case.excluded_movie_ids,
                size=limit,
                model=settings.embedding_model,
                model_digest=settings.embedding_model_digest,
            )
            results["taste"].add(
                case.held_out_movie_id,
                taste_hits,
                await movie_genres(session, taste_hits),
            )

        popularity_hits = await popular_pool(
            session,
            exclude_movie_ids=case.excluded_movie_ids,
            size=limit,
        )
        results["popularity"].add(
            case.held_out_movie_id,
            popularity_hits,
            await movie_genres(session, popularity_hits),
        )

        fallback_hits = await diverse_popular_pool(
            session,
            exclude_movie_ids=case.excluded_movie_ids,
            size=limit,
        )
        results["fallback"].add(
            case.held_out_movie_id,
            fallback_hits,
            await movie_genres(session, fallback_hits),
        )

        for trial in range(random_trials):
            random_hits = await random_pool(
                session,
                exclude_movie_ids=case.excluded_movie_ids,
                size=limit,
                seed=seed + case.held_out_movie_id * random_trials + trial,
            )
            results["random"].add(
                case.held_out_movie_id,
                random_hits,
                await movie_genres(session, random_hits),
            )
    return results


def write_report(
    out_dir: Path,
    *,
    source: str,
    cases: Sequence[EvaluationCase],
    results: dict[str, StrategyResult],
    limit: int,
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Recommendation evaluation",
        "",
        f"- Source: {source}",
        f"- Cases: {len(cases)}",
        f"- K: {limit}",
        "",
        "| strategy | hit rate@K | genre diversity |",
        "| --- | --- | --- |",
    ]
    for strategy in STRATEGIES:
        result = results[strategy]
        lines.append(f"| {strategy} | {result.hit_rate:.3f} | {result.mean_diversity:.3f} |")
    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    payload = {
        "source": source,
        "cases": len(cases),
        "limit": limit,
        "results": {
            strategy: {
                "hit_rate": results[strategy].hit_rate,
                "genre_diversity": results[strategy].mean_diversity,
                "samples": len(results[strategy].hits),
            }
            for strategy in STRATEGIES
        },
    }
    (out_dir / "report.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


async def main() -> None:
    parser, args = parse_args()
    if args.limit <= 0:
        parser.error("--limit must be positive")
    if args.min_signals < 2:
        parser.error("--min-signals must be at least 2")
    if args.synthetic_groups < 1:
        parser.error("--synthetic-groups must be positive")
    if args.synthetic_likes < 2:
        parser.error("--synthetic-likes must be at least 2")
    if args.random_trials < 1:
        parser.error("--random-trials must be positive")

    settings = Settings()
    engine = create_engine(settings)
    sessionmaker = create_sessionmaker(engine)
    try:
        async with sessionmaker() as session:
            source, cases = await select_cases(
                session,
                settings,
                source=args.source,
                min_signals=args.min_signals,
                synthetic_groups=args.synthetic_groups,
                synthetic_likes=args.synthetic_likes,
                seed=args.seed,
            )
            if not cases:
                parser.error(
                    "no evaluation cases; add group ratings and movie embeddings, "
                    "or run `just seed-recommendation-eval --reset` and use --source groups"
                )
            results = await evaluate(
                session,
                cases,
                settings,
                limit=args.limit,
                random_trials=args.random_trials,
                seed=args.seed,
            )
    finally:
        await engine.dispose()

    write_report(
        args.out_dir,
        source=source,
        cases=cases,
        results=results,
        limit=args.limit,
    )
    print(f"source: {source}, cases: {len(cases)}")
    for strategy in STRATEGIES:
        result = results[strategy]
        print(f"{strategy}: hit@{args.limit}={result.hit_rate:.3f} diversity={result.mean_diversity:.3f}")
    print(f"report written to {args.out_dir / 'report.md'}")


if __name__ == "__main__":
    asyncio.run(main())
