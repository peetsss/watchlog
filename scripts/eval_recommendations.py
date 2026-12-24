from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import Settings  # noqa: E402
from app.core.db import create_engine, create_sessionmaker  # noqa: E402
from app.models.embedding import MovieEmbedding  # noqa: E402
from app.models.group import Group, GroupMovie  # noqa: E402
from app.models.movie import Movie  # noqa: E402
from app.services import group_status  # noqa: E402
from app.services.embeddings import EMBED_DIMENSIONS  # noqa: E402
from app.services.recommendations import (  # noqa: E402
    HNSW_DEPTH_MULTIPLIER,
    HNSW_MIN_DEPTH,
    MIN_TASTE_SCORE,
    PoolOptions,
    centroid_for_movie_ids,
    deck_eligible_conditions,
    diverse_popular_pool,
    genre_diversity,
    group_lobby_excluded_movie_ids,
    popular_pool,
    random_pool,
    rank_by_centroid,
    taste_movie_ids,
)
from app.services.vector_index import configure_hnsw, embedding_matches  # noqa: E402

TOP_K: Final[int] = 25
DEFAULT_OUT: Final[Path] = Path("/tmp/watchlog-recommendation-eval")
STRATEGIES: Final[tuple[str, ...]] = ("taste", "popularity", "fallback", "evergreen", "blended", "random")
MEMBER_TOP_AFFINITIES: Final[int] = 25
FAIRNESS_MEAN_WEIGHT: Final[float] = 0.7
FAIRNESS_LEAST_WEIGHT: Final[float] = 0.3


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
    member_coverages: list[float] = field(default_factory=list)
    fairness_scores: list[float] = field(default_factory=list)
    repeat_overlaps: list[float] = field(default_factory=list)
    leakages: list[int] = field(default_factory=list)
    _last_pool_by_group: dict[UUID, set[int]] = field(default_factory=dict)
    _last_case: tuple[UUID, int] | None = None

    def add(
        self,
        held_out_movie_id: int,
        hits: Sequence[int],
        genres: Sequence[Sequence[str] | None],
        *,
        group_id: UUID | None = None,
        leakage: int = 0,
        member_coverage: float | None = None,
        fairness: float | None = None,
    ) -> None:
        self.hits.append(held_out_movie_id in hits)
        self.diversity.append(genre_diversity(genres))
        self.leakages.append(leakage)
        if group_id is not None:
            case_key = (group_id, held_out_movie_id)
            if case_key != self._last_case:
                current = set(hits)
                previous = self._last_pool_by_group.get(group_id)
                if previous is not None:
                    union = previous | current
                    self.repeat_overlaps.append(len(previous & current) / len(union) if union else 0.0)
                self._last_pool_by_group[group_id] = current
                self._last_case = case_key
        if member_coverage is not None:
            self.member_coverages.append(member_coverage)
        if fairness is not None:
            self.fairness_scores.append(fairness)

    @property
    def hit_rate(self) -> float:
        return sum(self.hits) / len(self.hits) if self.hits else 0.0

    @property
    def mean_diversity(self) -> float:
        return sum(self.diversity) / len(self.diversity) if self.diversity else 0.0

    @property
    def mean_member_coverage(self) -> float:
        return sum(self.member_coverages) / len(self.member_coverages) if self.member_coverages else 0.0

    @property
    def mean_fairness(self) -> float:
        return sum(self.fairness_scores) / len(self.fairness_scores) if self.fairness_scores else 0.0

    @property
    def mean_repeat_overlap(self) -> float:
        return sum(self.repeat_overlaps) / len(self.repeat_overlaps) if self.repeat_overlaps else 0.0

    @property
    def leakage_count(self) -> int:
        return sum(self.leakages)


def parse_args() -> tuple[argparse.ArgumentParser, argparse.Namespace]:
    parser = argparse.ArgumentParser(description="Evaluate group recommendation pools.")
    parser.add_argument("--source", choices=("auto", "groups", "synthetic"), default="auto")
    parser.add_argument("--limit", type=int, default=TOP_K)
    parser.add_argument("--min-signals", type=int, default=2)
    parser.add_argument("--synthetic-groups", type=int, default=10)
    parser.add_argument("--synthetic-likes", type=int, default=5)
    parser.add_argument("--random-trials", type=int, default=20)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--blend-weight", type=float, default=None)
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
        excluded = await group_lobby_excluded_movie_ids(session, group_id)
        for held_out in signals:
            cases.append(
                EvaluationCase(
                    group_id=group_id,
                    held_out_movie_id=held_out,
                    signal_movie_ids=tuple(movie_id for movie_id in signals if movie_id != held_out),
                    excluded_movie_ids=frozenset(excluded - {held_out}),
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


@dataclass(frozen=True)
class GroupMemberMetrics:
    profiles: dict[int, list[float]]
    top_affinities: dict[int, frozenset[int]]


def _mean_vector(vectors: Sequence[Sequence[float]]) -> list[float]:
    count = len(vectors)
    return [math.fsum(vector[index] for vector in vectors) / count for index in range(EMBED_DIMENSIONS)]


def _normalized_cosine(left: Sequence[float], right: Sequence[float]) -> float:
    dot = math.fsum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(math.fsum(a * a for a in left))
    right_norm = math.sqrt(math.fsum(b * b for b in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    cosine = max(-1.0, min(1.0, dot / (left_norm * right_norm)))
    return (cosine + 1.0) / 2.0


async def load_group_member_metrics(
    session: AsyncSession,
    settings: Settings,
    group_id: UUID,
) -> GroupMemberMetrics | None:
    active_scores = group_status.active_score_rows(group_id=group_id).subquery()
    rows = await session.execute(
        select(active_scores.c.user_id, MovieEmbedding.embedding)
        .join(GroupMovie, GroupMovie.id == active_scores.c.group_movie_id)
        .join(MovieEmbedding, MovieEmbedding.movie_id == GroupMovie.movie_id)
        .where(
            active_scores.c.score >= MIN_TASTE_SCORE,
            *embedding_matches(settings.embedding_model, settings.embedding_model_digest, EMBED_DIMENSIONS),
        )
    )
    by_member: dict[int, list[list[float]]] = {}
    for user_id, embedding in rows:
        by_member.setdefault(int(user_id), []).append([float(value) for value in embedding])
    if not by_member:
        return None
    profiles = {member_id: _mean_vector(vectors) for member_id, vectors in by_member.items()}
    await configure_hnsw(session, max(MEMBER_TOP_AFFINITIES * HNSW_DEPTH_MULTIPLIER, HNSW_MIN_DEPTH))
    top_affinities: dict[int, frozenset[int]] = {}
    for member_id, profile in profiles.items():
        matches = await session.scalars(
            select(MovieEmbedding.movie_id)
            .where(*embedding_matches(settings.embedding_model, settings.embedding_model_digest, EMBED_DIMENSIONS))
            .order_by(MovieEmbedding.embedding.cosine_distance(profile))
            .limit(MEMBER_TOP_AFFINITIES)
        )
        top_affinities[member_id] = frozenset(int(movie_id) for movie_id in matches)
    return GroupMemberMetrics(profiles=profiles, top_affinities=top_affinities)


async def pool_member_metrics(
    session: AsyncSession,
    settings: Settings,
    pool: Sequence[int],
    metrics: GroupMemberMetrics | None,
) -> tuple[float | None, float | None]:
    if metrics is None or not pool or not metrics.profiles:
        return None, None
    covered = sum(1 for top in metrics.top_affinities.values() if top.intersection(pool))
    coverage = covered / len(metrics.top_affinities)
    rows = await session.execute(
        select(MovieEmbedding.movie_id, MovieEmbedding.embedding).where(
            MovieEmbedding.movie_id.in_(pool),
            *embedding_matches(settings.embedding_model, settings.embedding_model_digest, EMBED_DIMENSIONS),
        )
    )
    vectors = [[float(value) for value in embedding] for _, embedding in rows]
    if not vectors:
        return coverage, None
    fairness_scores: list[float] = []
    for vector in vectors:
        affinities = [_normalized_cosine(vector, profile) for profile in metrics.profiles.values()]
        fairness_scores.append(
            FAIRNESS_MEAN_WEIGHT * (math.fsum(affinities) / len(affinities)) + FAIRNESS_LEAST_WEIGHT * min(affinities)
        )
    return coverage, math.fsum(fairness_scores) / len(fairness_scores)


async def validate_evaluation_data(
    session: AsyncSession,
    settings: Settings,
    *,
    blend_weight: float,
) -> None:
    embedded = await session.scalar(
        select(func.count())
        .select_from(MovieEmbedding)
        .where(*embedding_matches(settings.embedding_model, settings.embedding_model_digest, EMBED_DIMENSIONS))
    )
    if not embedded:
        raise ValueError("evaluation requires movie embeddings for the configured model and digest")
    signals = await session.scalar(select(func.count()).select_from(Movie).where(*deck_eligible_conditions()))
    if not signals:
        raise ValueError(
            "evaluation requires ranking signals: no deck-eligible movies with votes, score, poster and Released status"
        )
    if blend_weight > 0:
        external = await session.scalar(
            select(func.count()).select_from(Movie).where(Movie.external_score.is_not(None))
        )
        if not external:
            raise ValueError("blended evaluation requires external scores; run the MDBList fill first")


async def _record_strategy(
    session: AsyncSession,
    settings: Settings,
    results: dict[str, StrategyResult],
    strategy: str,
    case: EvaluationCase,
    hits: Sequence[int],
    *,
    eligible_ids: set[int],
    metrics: GroupMemberMetrics | None,
) -> None:
    genres = await movie_genres(session, hits)
    coverage, fairness = await pool_member_metrics(session, settings, hits, metrics)
    results[strategy].add(
        case.held_out_movie_id,
        hits,
        genres,
        group_id=case.group_id,
        leakage=sum(1 for movie_id in hits if movie_id not in eligible_ids),
        member_coverage=coverage,
        fairness=fairness,
    )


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
    blend_weight: float | None = None,
) -> dict[str, StrategyResult]:
    resolved_weight = settings.external_blend_weight if blend_weight is None else blend_weight
    if not 0.0 <= resolved_weight <= 1.0:
        raise ValueError(f"blend_weight must be between 0 and 1, got {resolved_weight}")
    await validate_evaluation_data(session, settings, blend_weight=resolved_weight)
    eligible_ids = set(await session.scalars(select(Movie.id).where(*deck_eligible_conditions())))
    member_metrics: dict[UUID, GroupMemberMetrics | None] = {}
    results = {strategy: StrategyResult() for strategy in STRATEGIES}
    for case in cases:
        embedded_signals = set(
            await session.scalars(
                select(MovieEmbedding.movie_id).where(
                    MovieEmbedding.movie_id.in_(case.signal_movie_ids),
                    *embedding_matches(
                        settings.embedding_model,
                        settings.embedding_model_digest,
                        EMBED_DIMENSIONS,
                    ),
                )
            )
        )
        if embedded_signals != set(case.signal_movie_ids):
            raise ValueError(
                f"evaluation case is missing embeddings for the signal movies of held-out {case.held_out_movie_id}"
            )
        centroid = await centroid_for_movie_ids(
            session,
            case.signal_movie_ids,
            model=settings.embedding_model,
            model_digest=settings.embedding_model_digest,
        )
        if centroid is None:
            raise ValueError(
                f"evaluation case is missing embeddings for the signal movies of held-out {case.held_out_movie_id}"
            )
        if case.group_id not in member_metrics:
            member_metrics[case.group_id] = await load_group_member_metrics(session, settings, case.group_id)
        metrics = member_metrics[case.group_id]

        taste_hits = await rank_by_centroid(
            session,
            centroid,
            exclude_movie_ids=case.excluded_movie_ids,
            size=limit,
            model=settings.embedding_model,
            model_digest=settings.embedding_model_digest,
        )
        await _record_strategy(
            session, settings, results, "taste", case, taste_hits, eligible_ids=eligible_ids, metrics=metrics
        )

        popularity_hits = await popular_pool(
            session,
            exclude_movie_ids=case.excluded_movie_ids,
            size=limit,
        )
        await _record_strategy(
            session,
            settings,
            results,
            "popularity",
            case,
            popularity_hits,
            eligible_ids=eligible_ids,
            metrics=metrics,
        )

        fallback_hits = await diverse_popular_pool(
            session,
            exclude_movie_ids=case.excluded_movie_ids,
            size=limit,
        )
        await _record_strategy(
            session,
            settings,
            results,
            "fallback",
            case,
            fallback_hits,
            eligible_ids=eligible_ids,
            metrics=metrics,
        )

        evergreen_hits = await diverse_popular_pool(
            session,
            exclude_movie_ids=case.excluded_movie_ids,
            size=limit,
            pool_options=PoolOptions(deck_tier_enabled=True),
        )
        await _record_strategy(
            session,
            settings,
            results,
            "evergreen",
            case,
            evergreen_hits,
            eligible_ids=eligible_ids,
            metrics=metrics,
        )

        blended_hits = await diverse_popular_pool(
            session,
            exclude_movie_ids=case.excluded_movie_ids,
            size=limit,
            pool_options=PoolOptions(deck_tier_enabled=True, external_blend_weight=resolved_weight),
        )
        await _record_strategy(
            session,
            settings,
            results,
            "blended",
            case,
            blended_hits,
            eligible_ids=eligible_ids,
            metrics=metrics,
        )

        for trial in range(random_trials):
            random_hits = await random_pool(
                session,
                exclude_movie_ids=case.excluded_movie_ids,
                size=limit,
                seed=seed + case.held_out_movie_id * random_trials + trial,
            )
            await _record_strategy(
                session,
                settings,
                results,
                "random",
                case,
                random_hits,
                eligible_ids=eligible_ids,
                metrics=metrics,
            )
    return results


def write_report(
    out_dir: Path,
    *,
    source: str,
    cases: Sequence[EvaluationCase],
    results: dict[str, StrategyResult],
    limit: int,
    blend_weight: float,
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Recommendation evaluation",
        "",
        f"- Source: {source}",
        f"- Cases: {len(cases)}",
        f"- K: {limit}",
        f"- Blend weight: {blend_weight}",
        "",
        "| strategy | hit rate@K | genre diversity | member coverage | fairness | repeat overlap | leakage |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for strategy in STRATEGIES:
        result = results[strategy]
        lines.append(
            f"| {strategy} | {result.hit_rate:.3f} | {result.mean_diversity:.3f} | "
            f"{result.mean_member_coverage:.3f} | {result.mean_fairness:.3f} | "
            f"{result.mean_repeat_overlap:.3f} | {result.leakage_count} |"
        )
    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    payload = {
        "source": source,
        "cases": len(cases),
        "limit": limit,
        "blend_weight": blend_weight,
        "results": {
            strategy: {
                "hit_rate": results[strategy].hit_rate,
                "genre_diversity": results[strategy].mean_diversity,
                "member_coverage": results[strategy].mean_member_coverage,
                "fairness": results[strategy].mean_fairness,
                "repeat_overlap": results[strategy].mean_repeat_overlap,
                "leakage_count": results[strategy].leakage_count,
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
    if args.blend_weight is not None and not 0.0 <= args.blend_weight <= 1.0:
        parser.error("--blend-weight must be between 0 and 1")

    settings = Settings()
    blend_weight = settings.external_blend_weight if args.blend_weight is None else args.blend_weight
    engine = create_engine(settings)
    sessionmaker = create_sessionmaker(engine)
    try:
        async with sessionmaker() as session:
            try:
                await validate_evaluation_data(session, settings, blend_weight=blend_weight)
            except ValueError as exc:
                parser.error(str(exc))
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
                blend_weight=blend_weight,
            )
    finally:
        await engine.dispose()

    write_report(
        args.out_dir,
        source=source,
        cases=cases,
        results=results,
        limit=args.limit,
        blend_weight=blend_weight,
    )
    print(f"source: {source}, cases: {len(cases)}")
    for strategy in STRATEGIES:
        result = results[strategy]
        print(
            f"{strategy}: hit@{args.limit}={result.hit_rate:.3f} diversity={result.mean_diversity:.3f} "
            f"coverage={result.mean_member_coverage:.3f} fairness={result.mean_fairness:.3f} "
            f"repeat={result.mean_repeat_overlap:.3f} leakage={result.leakage_count}"
        )
    print(f"report written to {args.out_dir / 'report.md'}")


if __name__ == "__main__":
    asyncio.run(main())
