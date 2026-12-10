from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import statistics
import sys
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

import httpx

if TYPE_CHECKING:
    import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TOP_K: Final[int] = 20
EXPECTED_DIMS: Final[int] = 1024
CORPUS_MIN_YEAR: Final[int] = 1960
CORPUS_MIN_VOTES: Final[int] = 5
QUERY_TASK: Final[str] = "Given a movie search query, retrieve relevant movies that match the query"
VALID_CATEGORIES: Final[frozenset[str]] = frozenset({"title", "typo", "actor", "director", "genre", "polish", "vibe"})
SIGN_FLIP_ITERATIONS: Final[int] = 10000
SIGN_FLIP_SEED: Final[int] = 42
CATEGORY_ORDER: Final[tuple[str, ...]] = ("title", "typo", "actor", "director", "genre", "polish", "vibe")

QueryCategory = Literal["title", "typo", "actor", "director", "genre", "polish", "vibe"]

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

PEOPLE: Final[tuple[tuple[str, str], ...]] = tuple((name, "actors") for name in ACTORS) + tuple(
    (name, "directors") for name in DIRECTORS
)


@dataclass(frozen=True)
class ModelSpec:
    tag: str
    instruct: bool


MODELS: Final[dict[str, ModelSpec]] = {
    "qwen3-0.6b-f16": ModelSpec("qwen3-embedding:0.6b-fp16", True),
    "harrier-0.6b-f16": ModelSpec("harrier-0.6b:f16", True),
    "pplx-0.6b": ModelSpec("argus-ai/pplx-embed-v1-0.6b:f16", False),
    "bge-m3": ModelSpec("bge-m3", False),
    "arctic-embed2": ModelSpec("snowflake-arctic-embed2", False),
    "qwen3-0.6b-q8": ModelSpec("qwen3-embedding:0.6b", True),
    "harrier-0.6b-q8": ModelSpec("leoipulsar/harrier-0.6b", True),
}

DEFAULT_MODELS: Final[str] = "qwen3-0.6b-f16,harrier-0.6b-f16,pplx-0.6b,bge-m3,arctic-embed2"


@dataclass(frozen=True)
class QueryCase:
    query: str
    expected: frozenset[int]
    category: QueryCategory


@dataclass
class QueryResult:
    query: str
    category: QueryCategory
    relevant_count: int
    hits: list[int]
    recall10: float
    recall20: float
    mrr10: float
    ndcg10: float


@dataclass
class ModelReport:
    model: str
    tag: str
    dims: int | None
    quant: str | None
    size_gb: float | None
    corpus_size: int
    skipped: int
    docs_per_sec: float | None
    query_p50_ms: float
    query_p95_ms: float
    categories: dict[str, dict[str, float]]
    overall: dict[str, float]
    error: str | None
    results: list[QueryResult] = field(default_factory=list)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Benchmark embedding models on the movie catalogue.")
    parser.add_argument("--export-corpus", type=Path)
    parser.add_argument("--export-queries", type=Path)
    parser.add_argument("--corpus-json", type=Path)
    parser.add_argument("--queries-json", type=Path)
    parser.add_argument("--queries", type=Path, default=Path("scripts/data/embed_bench_queries.json"))
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    parser.add_argument("--out-dir", type=Path, default=Path("/tmp/watchlog-embedbench"))
    parser.add_argument("--sample-size", type=int, default=8000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--smoke", type=int, default=0, help="cap the corpus at N movies during export")
    parser.add_argument(
        "--augment-people", action="store_true", help="add every film of the benchmark actors and directors"
    )
    parser.add_argument(
        "--models",
        default=DEFAULT_MODELS,
        help="comma-separated model keys from: " + ", ".join(MODELS),
    )
    parser.add_argument("--reference", help="model key used as the paired-comparison reference")
    return parser.parse_args()


def load_manual_queries(path: Path) -> list[QueryCase]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("queries"), list):
        raise ValueError(f"invalid queries file: {path}")
    queries: list[QueryCase] = []
    for item in payload["queries"]:
        if not isinstance(item, dict):
            raise ValueError(f"invalid query entry: {item!r}")
        query = item.get("query")
        expected = item.get("expected")
        category = item.get("category")
        if not isinstance(query, str):
            raise ValueError(f"query must be a string: {item!r}")
        if not isinstance(expected, list) or not all(isinstance(value, int) for value in expected):
            raise ValueError(f"expected must be a list of ints: {item!r}")
        if category not in VALID_CATEGORIES:
            raise ValueError(f"unknown category {category!r} in {item!r}")
        queries.append(QueryCase(query=query, expected=frozenset(expected), category=category))
    return queries


def load_query_cases(path: Path) -> list[QueryCase]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError(f"invalid queries file: {path}")
    return [
        QueryCase(query=item["query"], expected=frozenset(item["expected"]), category=item["category"])
        for item in payload
    ]


def normalize(text: str) -> str:
    return " ".join(text.split())


def wrap_query(text: str, spec: ModelSpec) -> str:
    cleaned = normalize(text)
    if spec.instruct:
        return f"Instruct: {QUERY_TASK}\nQuery:{cleaned}"
    return cleaned


def request_vectors(
    client: httpx.Client,
    url: str,
    tag: str,
    texts: list[str],
    timeout: float,
) -> list[list[float]]:
    response = client.post(f"{url}/api/embed", json={"model": tag, "input": texts}, timeout=timeout)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or "embeddings" not in payload:
        raise ValueError(f"unexpected /api/embed payload for {tag}")
    embeddings = payload["embeddings"]
    if not isinstance(embeddings, list) or len(embeddings) != len(texts):
        raise ValueError(f"embedding count mismatch for {tag}: {len(embeddings)} != {len(texts)}")
    return [[float(value) for value in embedding] for embedding in embeddings]


def fetch_model_meta(
    client: httpx.Client, url: str, tag: str, size_by_tag: dict[str, int]
) -> tuple[str | None, float | None]:
    response = client.post(f"{url}/api/show", json={"model": tag}, timeout=60.0)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        return None, None
    quant = None
    details = payload.get("details")
    if isinstance(details, dict):
        raw_quant = details.get("quantization_level")
        if isinstance(raw_quant, str):
            quant = raw_quant
    size_bytes = size_by_tag.get(tag)
    size_gb = round(size_bytes / 1e9, 2) if size_bytes is not None else None
    return quant, size_gb


def fetch_tag_sizes(client: httpx.Client, url: str) -> dict[str, int]:
    response = client.get(f"{url}/api/tags", timeout=60.0)
    response.raise_for_status()
    payload = response.json()
    sizes: dict[str, int] = {}
    if isinstance(payload, dict) and isinstance(payload.get("models"), list):
        for model in payload["models"]:
            if isinstance(model, dict) and isinstance(model.get("name"), str) and isinstance(model.get("size"), int):
                sizes[model["name"]] = model["size"]
    return sizes


def corpus_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def cache_path(out_dir: Path, model: str, corpus_hash_value: str) -> Path:
    slug = model.replace("/", "_").replace(":", "_")
    return out_dir / "cache" / f"{slug}_{corpus_hash_value}.npy"


def embed_documents(
    url: str,
    tag: str,
    texts: list[str],
    batch_size: int,
    workers: int,
) -> np.ndarray:
    import numpy as np

    lock = threading.Lock()
    done = 0
    total = len(texts)

    def run_batch(offset: int) -> list[np.ndarray]:
        nonlocal done
        with httpx.Client(timeout=900.0) as client:
            batch = texts[offset : offset + batch_size]
            vectors = [
                np.asarray(embedding, dtype=np.float32) / np.linalg.norm(embedding)
                for embedding in request_vectors(client, url, tag, batch, timeout=900.0)
            ]
        with lock:
            done += len(vectors)
            if done >= total or done % 512 < batch_size * workers:
                print(f"[{tag}] embedded {done}/{total}", flush=True)
        return vectors

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(run_batch, offset) for offset in range(0, total, batch_size)]
        batches = [future.result() for future in futures]
    return np.stack([vector for batch in batches for vector in batch])


def score_query(
    doc_matrix: np.ndarray,
    ids: list[int],
    expected: frozenset[int],
    query_vector: np.ndarray,
) -> QueryResult | None:
    import numpy as np

    relevant = [tmdb_id for tmdb_id in ids if tmdb_id in expected]
    if not relevant:
        return None
    scores = doc_matrix @ query_vector
    order = np.argsort(-scores)[:TOP_K]
    hits = [ids[index] for index in order]
    relevance = [1 if tmdb_id in expected else 0 for tmdb_id in hits]

    def recall_at(k: int) -> float:
        return sum(relevance[:k]) / len(relevant)

    first_rank = next((index for index, rel in enumerate(relevance[:10]) if rel), None)
    mrr = 1.0 / (first_rank + 1) if first_rank is not None else 0.0
    dcg = sum(rel / math.log2(index + 2) for index, rel in enumerate(relevance[:10]))
    idcg = sum(1.0 / math.log2(index + 2) for index in range(min(len(relevant), 10)))
    return QueryResult(
        query="",
        category="genre",
        relevant_count=len(relevant),
        hits=hits,
        recall10=recall_at(10),
        recall20=recall_at(20),
        mrr10=mrr,
        ndcg10=dcg / idcg if idcg else 0.0,
    )


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(math.ceil(fraction * len(ordered))) - 1))
    return ordered[index]


def sign_flip_p(deltas: np.ndarray, seed: int = SIGN_FLIP_SEED, iterations: int = SIGN_FLIP_ITERATIONS) -> float:
    import numpy as np

    observed = float(np.mean(deltas))
    rng = np.random.default_rng(seed)
    signs = rng.choice(np.array([-1.0, 1.0]), size=(iterations, deltas.size))
    means = signs @ deltas / deltas.size
    return float((int(np.sum(np.abs(means) >= abs(observed))) + 1) / (iterations + 1))


def build_report(
    key: str,
    spec: ModelSpec,
    meta: tuple[str | None, float | None],
    corpus_size: int,
    skipped: int,
    docs_per_sec: float | None,
    latencies: list[float],
    results: list[QueryResult],
    dims: int,
) -> ModelReport:
    categories: dict[str, dict[str, float]] = {}
    for category in {result.category for result in results}:
        subset = [result for result in results if result.category == category]
        categories[category] = {
            "recall10": statistics.mean(result.recall10 for result in subset),
            "recall20": statistics.mean(result.recall20 for result in subset),
            "mrr10": statistics.mean(result.mrr10 for result in subset),
            "ndcg10": statistics.mean(result.ndcg10 for result in subset),
            "count": float(len(subset)),
        }
    return ModelReport(
        model=key,
        tag=spec.tag,
        dims=dims,
        quant=meta[0],
        size_gb=meta[1],
        corpus_size=corpus_size,
        skipped=skipped,
        docs_per_sec=docs_per_sec,
        query_p50_ms=percentile(latencies, 0.5),
        query_p95_ms=percentile(latencies, 0.95),
        categories=categories,
        overall={
            "recall10": statistics.mean(result.recall10 for result in results),
            "recall20": statistics.mean(result.recall20 for result in results),
            "mrr10": statistics.mean(result.mrr10 for result in results),
            "ndcg10": statistics.mean(result.ndcg10 for result in results),
            "count": float(len(results)),
        },
        error=None,
        results=results,
    )


def paired_delta(
    reference: ModelReport,
    candidate: ModelReport,
    metric: str,
) -> tuple[float, float, float, int] | None:
    import numpy as np

    ref_by_query = {result.query: result for result in reference.results}
    cand_by_query = {result.query: result for result in candidate.results}
    common = sorted(set(ref_by_query) & set(cand_by_query))
    if len(common) < 2:
        return None
    deltas = np.asarray(
        [getattr(cand_by_query[query], metric) - getattr(ref_by_query[query], metric) for query in common]
    )
    mean = float(np.mean(deltas))
    se = float(np.std(deltas, ddof=1) / math.sqrt(deltas.size))
    return mean, se, sign_flip_p(deltas), deltas.size


def run_from_files(args: argparse.Namespace) -> None:
    import numpy as np

    corpus_raw = json.loads(args.corpus_json.read_text(encoding="utf-8"))
    if not isinstance(corpus_raw, list):
        raise ValueError(f"invalid corpus file: {args.corpus_json}")
    ids = [int(item["id"]) for item in corpus_raw]
    documents = [str(item["text"]) for item in corpus_raw]
    queries = load_query_cases(args.queries_json)
    model_keys = [key for key in args.models.split(",") if key.strip()]
    reference_key = args.reference or model_keys[0]
    hash_value = corpus_hash(args.corpus_json)
    with httpx.Client(timeout=60.0) as client:
        version_payload = client.get(f"{args.ollama_url}/api/version", timeout=30.0).json()
        size_by_tag = fetch_tag_sizes(client, args.ollama_url)
    ollama_version = version_payload.get("version") if isinstance(version_payload, dict) else "unknown"
    print(f"corpus: {len(ids)} docs (hash {hash_value}), queries: {len(queries)}", flush=True)

    reports: list[ModelReport] = []
    for key in model_keys:
        spec = MODELS[key]
        with httpx.Client(timeout=900.0) as client:
            meta = fetch_model_meta(client, args.ollama_url, spec.tag, size_by_tag)
            probe = request_vectors(client, args.ollama_url, spec.tag, ["warmup probe"], timeout=300.0)
        if len(probe[0]) != EXPECTED_DIMS:
            reports.append(
                ModelReport(
                    model=key,
                    tag=spec.tag,
                    dims=len(probe[0]),
                    quant=meta[0],
                    size_gb=meta[1],
                    corpus_size=len(ids),
                    skipped=0,
                    docs_per_sec=None,
                    query_p50_ms=0.0,
                    query_p95_ms=0.0,
                    categories={},
                    overall={},
                    error=f"unexpected dimension {len(probe[0])}, expected {EXPECTED_DIMS}",
                )
            )
            print(f"[{spec.tag}] SKIPPED: dim {len(probe[0])}", flush=True)
            continue

        path = cache_path(args.out_dir, key, hash_value)
        docs_per_sec: float | None
        if path.exists():
            doc_matrix = np.load(path)
            docs_per_sec = None
            print(f"[{spec.tag}] corpus loaded from cache ({len(documents)} docs)", flush=True)
        else:
            started = time.monotonic()
            doc_matrix = embed_documents(args.ollama_url, spec.tag, documents, args.batch_size, args.workers)
            elapsed = time.monotonic() - started
            docs_per_sec = len(documents) / elapsed if elapsed else 0.0
            path.parent.mkdir(parents=True, exist_ok=True)
            np.save(path, doc_matrix)
            print(f"[{spec.tag}] corpus done in {elapsed:.0f}s ({docs_per_sec:.1f} docs/s)", flush=True)

        latencies: list[float] = []
        results: list[QueryResult] = []
        skipped = 0
        with httpx.Client(timeout=120.0) as client:
            for case in queries:
                query_started = time.monotonic()
                raw = request_vectors(client, args.ollama_url, spec.tag, [wrap_query(case.query, spec)], 120.0)[0]
                latencies.append((time.monotonic() - query_started) * 1000)
                vector = np.asarray(raw, dtype=np.float32)
                vector = vector / np.linalg.norm(vector)
                result = score_query(doc_matrix, ids, case.expected, vector)
                if result is None:
                    skipped += 1
                    continue
                result.query = case.query
                result.category = case.category
                results.append(result)
        print(f"[{spec.tag}] queries done: {len(results)} scored, {skipped} skipped", flush=True)
        report = build_report(key, spec, meta, len(ids), skipped, docs_per_sec, latencies, results, doc_matrix.shape[1])
        reports.append(report)
        write_outputs(args.out_dir, [report], len(ids), write_md=False)
    write_outputs(
        args.out_dir,
        reports,
        len(ids),
        reference_key=reference_key,
        hash_value=hash_value,
        ollama_version=ollama_version,
    )
    print(f"report written to {args.out_dir / 'report.md'}", flush=True)


def write_outputs(
    out_dir: Path,
    reports: list[ModelReport],
    corpus_size: int,
    *,
    write_md: bool = True,
    reference_key: str | None = None,
    hash_value: str = "",
    ollama_version: str = "",
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for report in reports:
        payload = {
            "model": report.model,
            "tag": report.tag,
            "dims": report.dims,
            "quant": report.quant,
            "size_gb": report.size_gb,
            "corpus_size": report.corpus_size,
            "skipped": report.skipped,
            "docs_per_sec": report.docs_per_sec,
            "query_p50_ms": report.query_p50_ms,
            "query_p95_ms": report.query_p95_ms,
            "categories": report.categories,
            "overall": report.overall,
            "error": report.error,
            "results": [
                {
                    "query": result.query,
                    "category": result.category,
                    "relevant_count": result.relevant_count,
                    "hits": result.hits,
                    "recall10": result.recall10,
                    "recall20": result.recall20,
                    "mrr10": result.mrr10,
                    "ndcg10": result.ndcg10,
                }
                for result in report.results
            ],
        }
        slug = report.model.replace("/", "_").replace(":", "_")
        (out_dir / f"{slug}.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    if not write_md:
        return

    lines = [
        "# Embedding model benchmark",
        "",
        f"- run: {datetime.now(UTC).isoformat(timespec='seconds')}Z",
        f"- ollama: {ollama_version}",
        f"- corpus: {corpus_size} movies, hash {hash_value}, top-k: {TOP_K}",
        "",
        "## Models under test",
        "",
        "| key | tag | dims | quant | size | docs/s | q p50 | q p95 | skipped |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for report in reports:
        throughput = "cached" if report.docs_per_sec is None else f"{report.docs_per_sec:.1f}"
        if report.error:
            lines.append(
                f"| {report.model} | {report.tag} | {report.dims} | {report.quant or '-'} | {report.size_gb or '-'} | error: {report.error} ||| |"
            )
            continue
        lines.append(
            f"| {report.model} | {report.tag} | {report.dims} | {report.quant or '-'} | {report.size_gb or '-'} "
            f"| {throughput} | {report.query_p50_ms:.0f} | {report.query_p95_ms:.0f} | {report.skipped} |"
        )
    lines.extend(
        [
            "",
            "## Overall",
            "",
            "| model | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
    )
    for report in reports:
        if report.error:
            continue
        overall = report.overall
        lines.append(
            f"| {report.model} | {overall['recall10']:.3f} | {overall['recall20']:.3f} "
            f"| {overall['mrr10']:.3f} | {overall['ndcg10']:.3f} | {int(overall['count'])} |"
        )
    for category in CATEGORY_ORDER:
        lines.extend(["", f"## {category}", ""])
        lines.append("| model | recall@10 | recall@20 | MRR@10 | nDCG@10 | queries |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for report in reports:
            entry = report.categories.get(category)
            if report.error or entry is None:
                continue
            lines.append(
                f"| {report.model} | {entry['recall10']:.3f} | {entry['recall20']:.3f} "
                f"| {entry['mrr10']:.3f} | {entry['ndcg10']:.3f} | {int(entry['count'])} |"
            )
    if reference_key:
        reference = next((report for report in reports if report.model == reference_key), None)
        if reference is not None and not reference.error:
            lines.extend(
                [
                    "",
                    f"## Paired differences vs {reference_key}",
                    "",
                    "Per-query deltas on shared queries; mean ± SE with a two-sided randomized sign-flip p-value "
                    "(10,000 permutations). * marks p < 0.05.",
                    "",
                    "| model | Δrecall@10 | Δrecall@20 | ΔMRR@10 | ΔnDCG@10 |",
                    "| --- | --- | --- | --- | --- |",
                ]
            )
            for report in reports:
                if report is reference or report.error:
                    continue
                cells: list[str] = []
                for metric in ("recall10", "recall20", "mrr10", "ndcg10"):
                    delta = paired_delta(reference, report, metric)
                    if delta is None:
                        cells.append("-")
                        continue
                    mean, se, p_value, count = delta
                    mark = "*" if p_value < 0.05 else ""
                    cells.append(f"{mean:+.3f} ± {se:.3f} (p={p_value:.3f}){mark}")
                lines.append(f"| {report.model} | " + " | ".join(cells) + " |")
    lines.extend(
        [
            "",
            "## Caveats",
            "",
            "- Vibe and Polish ground truth is hand-curated and editorial; use these categories for relative "
            "comparison, not absolute levels.",
            "- Genre relevant sets are large, so recall@10 is bounded by design; prefer MRR@10 and nDCG@10 there.",
            "- Corpus is a stratified sample of the catalogue, not the full 77k; distractor density is lower than "
            "production. Validate the winner on a larger corpus before the full backfill.",
            "- Title queries dominate the overall average; inspect per-category tables.",
            "",
            "## Reproduction",
            "",
            "```bash",
            "uv run python scripts/benchmark_embeddings.py \\",
            "  --export-corpus corpus.json --export-queries queries.json \\",
            "  --sample-size 3000 --augment-people --seed 42",
            "python benchmark_embeddings.py --corpus-json corpus.json --queries-json queries.json \\",
            "  --ollama-url http://127.0.0.1:11434 --out-dir out \\",
            "  --reference qwen3-0.6b-f16",
            "```",
        ]
    )
    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def export_artifacts(args: argparse.Namespace) -> None:
    from datetime import date

    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session

    from app.core.config import Settings
    from app.models.movie import Movie
    from app.services.embeddings import build_movie_document

    settings = Settings()
    engine = create_engine(settings.sqlalchemy_url, pool_pre_ping=True)
    with Session(engine) as session:
        rows = list(
            session.scalars(
                select(Movie).where(
                    Movie.adult.is_(False),
                    Movie.media_type == "movie",
                    Movie.vote_count >= CORPUS_MIN_VOTES,
                    Movie.release_date >= date(CORPUS_MIN_YEAR, 1, 1),
                )
            )
        )
        manual = load_manual_queries(args.queries)
        extra_ids = {tmdb_id for case in manual for tmdb_id in case.expected}
        rng = random.Random(args.seed)

        by_decade: dict[int, list[Movie]] = defaultdict(list)
        for movie in rows:
            if movie.release_date is not None:
                by_decade[(movie.release_date.year // 10) * 10].append(movie)
        per_decade = max(1, args.sample_size // max(len(by_decade), 1))
        chosen: dict[int, Movie] = {}
        for movies in sorted(by_decade.values(), key=lambda entries: entries[0].release_date.year):
            for movie in rng.sample(movies, min(per_decade, len(movies))):
                chosen[movie.tmdb_id] = movie
        for movie in session.scalars(select(Movie).where(Movie.tmdb_id.in_(extra_ids))):
            chosen[movie.tmdb_id] = movie
        if args.augment_people:
            for name, field_name in PEOPLE:
                column = Movie.actors if field_name == "actors" else Movie.director
                for movie in session.scalars(select(Movie).where(column.ilike(f"%{name}%"))):
                    chosen[movie.tmdb_id] = movie
        corpus = list(chosen.values())
        if args.smoke:
            corpus = rng.sample(corpus, min(args.smoke, len(corpus)))
        corpus.sort(key=lambda movie: movie.tmdb_id)

        queries = list(manual)
        eligible = [movie for movie in corpus if (movie.vote_count or 0) >= 500]
        for movie in rng.sample(eligible, min(10, len(eligible))):
            expected = frozenset(other.tmdb_id for other in corpus if other.title.strip() == movie.title.strip())
            queries.append(QueryCase(query=movie.title, expected=expected, category="title"))
        for actor in ACTORS:
            expected = frozenset(
                movie.tmdb_id for movie in corpus if actor.casefold() in (movie.actors or "").casefold()
            )
            if len(expected) >= 5:
                queries.append(QueryCase(query=actor, expected=expected, category="actor"))
        for director in DIRECTORS:
            expected = frozenset(
                movie.tmdb_id for movie in corpus if director.casefold() in (movie.director or "").casefold()
            )
            if len(expected) >= 3:
                queries.append(QueryCase(query=director, expected=expected, category="director"))

        def has_genres(movie: Movie, genres: Sequence[str]) -> bool:
            names = {name.strip() for name in (movie.genres or "").split(",")}
            return all(genre in names for genre in genres)

        def year_of(movie: Movie) -> int:
            return movie.release_date.year if movie.release_date is not None else 0

        genre_rules: list[tuple[str, Callable[[Movie], bool]]] = [
            ("science fiction movies", lambda movie: has_genres(movie, ["Science Fiction"])),
            ("horror movies", lambda movie: has_genres(movie, ["Horror"])),
            ("romantic comedy movies", lambda movie: has_genres(movie, ["Romance", "Comedy"])),
            ("documentary movies", lambda movie: has_genres(movie, ["Documentary"])),
            ("80s action movies", lambda movie: has_genres(movie, ["Action"]) and 1980 <= year_of(movie) <= 1989),
            ("animated family movies", lambda movie: has_genres(movie, ["Animation", "Family"])),
            ("war movies", lambda movie: has_genres(movie, ["War"])),
            ("western movies", lambda movie: has_genres(movie, ["Western"])),
            ("crime thriller movies", lambda movie: has_genres(movie, ["Crime", "Thriller"])),
            ("space adventure movies", lambda movie: has_genres(movie, ["Science Fiction", "Adventure"])),
        ]
        for text, predicate in genre_rules:
            expected = frozenset(movie.tmdb_id for movie in corpus if predicate(movie))
            if len(expected) >= 20:
                queries.append(QueryCase(query=text, expected=expected, category="genre"))

        corpus_payload = [{"id": movie.tmdb_id, "text": build_movie_document(movie)} for movie in corpus]
        queries_payload = [
            {"query": case.query, "expected": sorted(case.expected), "category": case.category} for case in queries
        ]
        args.export_corpus.write_text(json.dumps(corpus_payload), encoding="utf-8")
        args.export_queries.write_text(json.dumps(queries_payload), encoding="utf-8")
        print(f"exported corpus {len(corpus)} docs to {args.export_corpus}")
        print(f"exported queries {len(queries)} to {args.export_queries}")


def main() -> None:
    args = parse_args()
    if args.export_corpus and args.export_queries:
        export_artifacts(args)
        return
    if args.corpus_json and args.queries_json:
        run_from_files(args)
        return
    print("use --export-corpus/--export-queries to build artifacts, then --corpus-json/--queries-json to run")
    sys.exit(2)


if __name__ == "__main__":
    main()
