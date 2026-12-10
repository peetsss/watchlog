from __future__ import annotations

import argparse
import asyncio
import random
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final

import httpx
from sqlalchemy import ColumnElement, Select, and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import Settings  # noqa: E402
from app.core.db import create_engine, create_sessionmaker  # noqa: E402
from app.models.movie import Movie  # noqa: E402
from app.services.embeddings import request_query_vector  # noqa: E402
from app.services.retrieval import search  # noqa: E402
from app.services.retrieval.evaluation import (  # noqa: E402
    QueryCase,
    QueryScore,
    aggregate,
    load_manual_queries,
    parse_strategies,
    score_hits,
    write_report,
)

TOP_K: Final[int] = 20
DEFAULT_OUT: Final[Path] = Path("/tmp/watchlog-retrieval-eval")
ACTORS: Final[tuple[str, ...]] = (
    "Tom Hanks",
    "Leonardo DiCaprio",
    "Meryl Streep",
    "Denzel Washington",
    "Cate Blanchett",
    "Robin Williams",
    "Natalie Portman",
    "Christian Bale",
)
DIRECTORS: Final[tuple[str, ...]] = (
    "Christopher Nolan",
    "Denis Villeneuve",
    "Quentin Tarantino",
    "Martin Scorsese",
    "Steven Spielberg",
    "Hayao Miyazaki",
    "David Fincher",
    "Stanley Kubrick",
)


def parse_args() -> tuple[argparse.ArgumentParser, argparse.Namespace]:
    parser = argparse.ArgumentParser(description="Compare retrieval strategies on the movie catalogue.")
    parser.add_argument("--queries", type=Path, default=Path("scripts/data/embed_bench_queries.json"))
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--limit", type=int, default=TOP_K)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--strategies", default="naive,lexical")
    parser.add_argument("--titles", type=int, default=10)
    parser.add_argument("--genres", type=int, default=10)
    return parser, parser.parse_args()


async def title_queries(session: AsyncSession, rng: random.Random, count: int) -> list[QueryCase]:
    rows = list(
        await session.execute(
            select(Movie.title)
            .where(Movie.adult.is_(False), Movie.vote_count >= 500)
            .order_by(Movie.vote_count.desc())
            .limit(200)
        )
    )
    titles = [str(row[0]) for row in rows]
    picked = rng.sample(titles, min(count, len(titles)))
    cases: list[QueryCase] = []
    for title in picked:
        ids = list(
            await session.scalars(
                select(Movie.tmdb_id).where(Movie.tmdb_id.is_not(None), func.lower(Movie.title) == func.lower(title))
            )
        )
        if ids:
            cases.append(QueryCase(query=title, expected=frozenset(int(i) for i in ids), category="title"))
    return cases


def genre_rules() -> list[tuple[str, Callable[[], ColumnElement[bool]]]]:
    return [
        ("science fiction movies", lambda: Movie.genres_arr.contains(["Science Fiction"])),
        ("horror movies", lambda: Movie.genres_arr.contains(["Horror"])),
        ("romantic comedy movies", lambda: Movie.genres_arr.contains(["Romance", "Comedy"])),
        ("documentary movies", lambda: Movie.genres_arr.contains(["Documentary"])),
        (
            "80s action movies",
            lambda: and_(
                Movie.genres_arr.contains(["Action"]),
                Movie.release_year.between(1980, 1989),
            ),
        ),
        ("animated family movies", lambda: Movie.genres_arr.contains(["Animation", "Family"])),
        ("war movies", lambda: Movie.genres_arr.contains(["War"])),
        ("western movies", lambda: Movie.genres_arr.contains(["Western"])),
        ("crime thriller movies", lambda: Movie.genres_arr.contains(["Crime", "Thriller"])),
        ("space adventure movies", lambda: Movie.genres_arr.contains(["Science Fiction", "Adventure"])),
    ]


async def genre_queries(session: AsyncSession, limit: int) -> list[QueryCase]:
    if limit <= 0:
        return []
    cases: list[QueryCase] = []
    for text, condition in genre_rules():
        ids = list(
            await session.scalars(
                select(Movie.tmdb_id).where(Movie.adult.is_(False), Movie.tmdb_id.is_not(None), condition())
            )
        )
        if len(ids) >= 20:
            cases.append(QueryCase(query=text, expected=frozenset(int(i) for i in ids), category="genre"))
        if len(cases) >= limit:
            break
    return cases


async def people_queries(session: AsyncSession) -> list[QueryCase]:
    cases: list[QueryCase] = []
    for actor in ACTORS:
        ids = list(
            await session.scalars(
                select(Movie.tmdb_id).where(Movie.tmdb_id.is_not(None), Movie.actors.ilike(f"%{actor}%"))
            )
        )
        if len(ids) >= 5:
            cases.append(QueryCase(query=actor, expected=frozenset(int(i) for i in ids), category="actor"))
    for director in DIRECTORS:
        ids = list(
            await session.scalars(
                select(Movie.tmdb_id).where(Movie.tmdb_id.is_not(None), Movie.director.ilike(f"%{director}%"))
            )
        )
        if len(ids) >= 3:
            cases.append(QueryCase(query=director, expected=frozenset(int(i) for i in ids), category="director"))
    return cases


async def naive_hits(session: AsyncSession, query: str, limit: int) -> list[int]:
    statement: Select = (
        select(Movie.tmdb_id)
        .where(Movie.adult.is_(False), Movie.tmdb_id.is_not(None), Movie.title.ilike(f"%{query}%"))
        .order_by(Movie.vote_count.desc().nullslast(), Movie.id)
        .limit(limit)
    )
    return [int(movie_id) for movie_id in await session.scalars(statement) if movie_id is not None]


async def lexical_hits(session: AsyncSession, query: str, limit: int) -> list[int]:
    hits = await search(session, query, limit=limit)
    return [hit.movie.tmdb_id for hit in hits if hit.movie.tmdb_id is not None]


def _query_vector(client: httpx.Client, query: str, settings: Settings) -> list[float]:
    return request_query_vector(
        client,
        query,
        model=settings.embedding_model,
        ollama_url=settings.ollama_url,
        dimensions=settings.embedding_dimensions,
        timeout=settings.embedding_query_timeout_seconds,
    )


async def vector_hits(
    session: AsyncSession,
    client: httpx.Client,
    query: str,
    limit: int,
    settings: Settings,
) -> list[int]:
    vector = _query_vector(client, query, settings)
    hits = await search(
        session,
        "",
        strategy="vector",
        query_vector=vector,
        model=settings.embedding_model,
        model_digest=settings.embedding_model_digest,
        limit=limit,
    )
    return [hit.movie.tmdb_id for hit in hits if hit.movie.tmdb_id is not None]


async def hybrid_hits(
    session: AsyncSession,
    client: httpx.Client,
    query: str,
    limit: int,
    settings: Settings,
) -> list[int]:
    vector = _query_vector(client, query, settings)
    hits = await search(
        session,
        query,
        strategy="hybrid",
        query_vector=vector,
        model=settings.embedding_model,
        model_digest=settings.embedding_model_digest,
        limit=limit,
    )
    return [hit.movie.tmdb_id for hit in hits if hit.movie.tmdb_id is not None]


async def evaluate(
    session: AsyncSession,
    strategy: str,
    cases: Sequence[QueryCase],
    limit: int,
    client: httpx.Client,
    settings: Settings,
) -> list[QueryScore]:
    scores: list[QueryScore] = []
    for case in cases:
        if strategy == "naive":
            hits = await naive_hits(session, case.query, limit)
        elif strategy == "lexical":
            hits = await lexical_hits(session, case.query, limit)
        elif strategy == "vector":
            hits = await vector_hits(session, client, case.query, limit, settings)
        else:
            hits = await hybrid_hits(session, client, case.query, limit, settings)
        scores.append(score_hits(case.query, case.category, hits, case.expected))
    return scores


async def build_queries(session: AsyncSession, args: argparse.Namespace) -> list[QueryCase]:
    rng = random.Random(args.seed)
    manual = load_manual_queries(args.queries)
    auto = await title_queries(session, rng, args.titles)
    auto.extend(await genre_queries(session, args.genres))
    auto.extend(await people_queries(session))
    return manual + auto


async def main() -> None:
    parser, args = parse_args()
    try:
        strategies = parse_strategies(args.strategies)
    except ValueError as exc:
        parser.error(str(exc))
    if args.limit <= 0:
        parser.error("--limit must be positive")
    if args.titles < 0:
        parser.error("--titles must not be negative")
    if args.genres < 0:
        parser.error("--genres must not be negative")
    settings = Settings()
    engine = create_engine(settings)
    sessionmaker = create_sessionmaker(engine)
    results: dict[str, list[QueryScore]] = {}
    try:
        with httpx.Client() as client:
            async with sessionmaker() as session:
                try:
                    cases = await build_queries(session, args)
                except FileNotFoundError:
                    parser.error(f"queries file not found: {args.queries}")
                except ValueError as exc:
                    parser.error(str(exc))
                print(f"queries: {len(cases)}")
                for strategy in strategies:
                    scores = await evaluate(session, strategy, cases, args.limit, client, settings)
                    results[strategy] = scores
                    overall = aggregate(scores)
                    print(
                        f"{strategy}: recall@10={overall['recall10']:.3f} "
                        f"MRR@10={overall['mrr10']:.3f} nDCG@10={overall['ndcg10']:.3f}"
                    )
    finally:
        await engine.dispose()
    write_report(args.out_dir, results, cases)
    print(f"report written to {args.out_dir / 'report.md'}")


if __name__ == "__main__":
    asyncio.run(main())
