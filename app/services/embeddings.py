import hashlib
import html
import logging
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Final

import httpx
from sqlalchemy import ColumnElement, and_, delete, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.embedding import EMBED_DIMENSIONS, EMBEDDING_HNSW_INDEX, MovieEmbedding
from app.models.movie import Movie
from app.services.batch import BatchWriter
from app.services.recommendations import deck_eligible_conditions, embedded_tier_conditions
from app.services.vector_index import embedding_matches

logger = logging.getLogger(__name__)

DEFAULT_OLLAMA_URL: Final[str] = "http://127.0.0.1:11434"
DEFAULT_MODEL: Final[str] = "harrier-0.6b:f16"
DEFAULT_MODEL_DIGEST: Final[str] = "harrier-0.6b-f16"

MAX_OVERVIEW_CHARS: Final[int] = 1500
MAX_KEYWORDS: Final[int] = 30
MAX_CAST: Final[int] = 8
MAX_DOC_CHARS: Final[int] = 2500

DEFAULT_QUERY_TASK: Final[str] = "Given a movie search query, retrieve relevant movies that match the query"


def normalize_text(raw: str | None) -> str:
    if not raw:
        return ""
    return re.sub(r"\s+", " ", html.unescape(raw)).strip()


def truncate_text(text: str, max_chars: int) -> str:
    if len(text) <= max_chars or max_chars <= 3:
        return text[:max_chars]
    prefix = text[: max_chars - 3]
    last_space = prefix.rfind(" ")
    if last_space > 0:
        prefix = prefix[:last_space]
    truncated = prefix.rstrip()
    if not truncated:
        return text[:max_chars]
    return truncated + "..."


def clean_names(value: str | None, limit: int | None = None) -> list[str]:
    items: list[str] = []
    seen: set[str] = set()
    for chunk in (value or "").split(","):
        item = chunk.strip()
        if not item or item.lower() in seen:
            continue
        seen.add(item.lower())
        items.append(item)
        if limit is not None and len(items) >= limit:
            break
    return items


def build_movie_document(movie: Movie) -> str:
    title = normalize_text(movie.title)
    tagline = normalize_text(movie.tagline)
    overview = truncate_text(normalize_text(movie.description), MAX_OVERVIEW_CHARS)
    genres = clean_names(movie.genres)
    keywords = clean_names(movie.keywords, limit=MAX_KEYWORDS)
    director = normalize_text(movie.director)
    cast = clean_names(movie.actors, limit=MAX_CAST)

    parts = [f"Title: {title}"]
    if tagline:
        parts.append(f"Tagline: {tagline}")
    if overview:
        parts.append(f"Overview: {overview}")
    if genres:
        parts.append(f"Genres: {', '.join(genres)}")
    if keywords:
        parts.append(f"Keywords: {', '.join(keywords)}")
    credits: list[str] = []
    if director:
        credits.append(f"Directed by: {director}")
    if cast:
        credits.append(f"Cast: {', '.join(cast)}")
    if credits:
        parts.append(" | ".join(credits))

    document = "\n".join(parts)
    if len(document) > MAX_DOC_CHARS:
        overflow = len(document) - MAX_DOC_CHARS
        shorter_overview = truncate_text(overview, max(len(overview) - overflow, 0))
        parts = [part for part in parts if not part.startswith("Overview: ")]
        if shorter_overview:
            parts.append(f"Overview: {shorter_overview}")
        document = "\n".join(parts)
    return document


def movie_source_digest(movie: Movie) -> str:
    return hashlib.sha256(build_movie_document(movie).encode("utf-8")).hexdigest()


def format_query_for_embedding(query: str, task: str = DEFAULT_QUERY_TASK) -> str:
    cleaned_query = normalize_text(query)
    if not cleaned_query:
        raise ValueError("query must not be empty")
    cleaned_task = normalize_text(task)
    if not cleaned_task:
        raise ValueError("task must not be empty")
    return f"Instruct: {cleaned_task}\nQuery:{cleaned_query}"


def validate_dimensions(vector: list[float], expected: int = EMBED_DIMENSIONS) -> None:
    if len(vector) != expected:
        raise ValueError(f"Embedding dimension mismatch: expected {expected}, got {len(vector)}")


def _parse_embeddings(payload: object, expected_count: int, dimensions: int) -> list[list[float]]:
    if not isinstance(payload, dict) or "embeddings" not in payload:
        keys = sorted(payload.keys()) if isinstance(payload, dict) else []
        raise ValueError(f"Ollama response missing 'embeddings' field. Keys: {keys}")
    embeddings = payload["embeddings"]
    if not isinstance(embeddings, list) or len(embeddings) != expected_count:
        raise ValueError(f"Embedding count mismatch: requested {expected_count}, received {len(embeddings)}")

    validated: list[list[float]] = []
    for index, embedding in enumerate(embeddings):
        if not isinstance(embedding, list):
            raise TypeError(f"Embedding at index {index} is not a list: {type(embedding)}")
        vector = [float(value) for value in embedding]
        validate_dimensions(vector, dimensions)
        validated.append(vector)
    return validated


def request_embeddings(
    client: httpx.Client,
    texts: list[str],
    model: str = DEFAULT_MODEL,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    dimensions: int = EMBED_DIMENSIONS,
    timeout: float = 600.0,
) -> list[list[float]]:
    if not texts:
        return []
    response = client.post(
        f"{ollama_url}/api/embed",
        json={"model": model, "input": texts},
        timeout=timeout,
    )
    response.raise_for_status()
    return _parse_embeddings(response.json(), len(texts), dimensions)


def request_query_vector(
    client: httpx.Client,
    query: str,
    model: str = DEFAULT_MODEL,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    dimensions: int = EMBED_DIMENSIONS,
    timeout: float = 600.0,
) -> list[float]:
    wrapped = format_query_for_embedding(query)
    vectors = request_embeddings(client, [wrapped], model, ollama_url, dimensions, timeout)
    if len(vectors) != 1:
        raise ValueError(f"Expected 1 embedding, got {len(vectors)}")
    return vectors[0]


async def request_query_vector_async(
    client: httpx.AsyncClient,
    query: str,
    model: str = DEFAULT_MODEL,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    dimensions: int = EMBED_DIMENSIONS,
    timeout: float = 2.0,
) -> list[float]:
    wrapped = format_query_for_embedding(query)
    response = await client.post(
        f"{ollama_url}/api/embed",
        json={"model": model, "input": [wrapped]},
        timeout=timeout,
    )
    response.raise_for_status()
    vectors = _parse_embeddings(response.json(), 1, dimensions)
    return vectors[0]


def _iter_movie_batches(
    session: Session,
    movie_ids: Sequence[int] | None,
    batch_size: int,
    *,
    tier_enabled: bool = False,
) -> Iterator[list[Movie]]:
    votes = func.coalesce(Movie.vote_count, 0)
    if movie_ids is not None:
        statement = select(Movie).where(Movie.id.in_(movie_ids))
        if tier_enabled:
            statement = statement.where(*embedded_tier_conditions())
            statement = statement.order_by(votes.desc(), Movie.id)
        else:
            statement = statement.order_by(Movie.id)
        movies = list(session.scalars(statement))
        for index in range(0, len(movies), batch_size):
            yield movies[index : index + batch_size]
        return

    if not tier_enabled:
        cursor = 0
        while True:
            movies = list(session.scalars(select(Movie).where(Movie.id > cursor).order_by(Movie.id).limit(batch_size)))
            if not movies:
                return
            cursor = movies[-1].id
            yield movies
    else:
        cursor_votes: int | None = None
        cursor_id = 0
        while True:
            statement = (
                select(Movie).where(*embedded_tier_conditions()).order_by(votes.desc(), Movie.id).limit(batch_size)
            )
            if cursor_votes is not None:
                statement = statement.where(
                    or_(votes < cursor_votes, and_(votes == cursor_votes, Movie.id > cursor_id))
                )
            movies = list(session.scalars(statement))
            if not movies:
                return
            last = movies[-1]
            next_cursor_votes = int(last.vote_count or 0)
            next_cursor_id = last.id
            yield movies
            cursor_votes = next_cursor_votes
            cursor_id = next_cursor_id


def _embedding_stats(*, scanned: int, stale: int, embedded: int, unchanged: int, failed: int) -> dict[str, int]:
    return {
        "scanned": scanned,
        "stale": stale,
        "embedded": embedded,
        "unchanged": unchanged,
        "failed": failed,
    }


def empty_embedding_stats() -> dict[str, int]:
    return _embedding_stats(scanned=0, stale=0, embedded=0, unchanged=0, failed=0)


def backfill_embeddings(
    session: Session,
    client: httpx.Client,
    *,
    model: str = DEFAULT_MODEL,
    model_digest: str = DEFAULT_MODEL_DIGEST,
    dimensions: int = EMBED_DIMENSIONS,
    movie_ids: Sequence[int] | None = None,
    batch_size: int = 250,
    limit: int | None = None,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    timeout: float = 600.0,
    progress: Callable[[int], None] | None = None,
    fail_fast: bool = False,
    tier_enabled: bool = False,
) -> dict[str, int]:
    if batch_size <= 0:
        raise ValueError(f"batch_size must be positive, got {batch_size}")
    if dimensions != EMBED_DIMENSIONS:
        raise ValueError(f"dimensions ({dimensions}) must match the embeddings column ({EMBED_DIMENSIONS})")
    if limit is not None and limit < 0:
        raise ValueError(f"limit must not be negative, got {limit}")

    scanned = 0
    stale_count = 0
    embedded = 0
    unchanged = 0
    failed = 0
    writer = BatchWriter(session, commit_every=batch_size)
    for movies in _iter_movie_batches(session, movie_ids, batch_size, tier_enabled=tier_enabled):
        if limit is not None and embedded >= limit:
            break
        scanned += len(movies)
        stale: list[tuple[Movie, str]] = []
        detected: list[tuple[Movie, str]] = []
        batch_unchanged = 0
        stale_complete = False
        try:
            existing = {
                row.movie_id: row
                for row in session.scalars(
                    select(MovieEmbedding).where(
                        MovieEmbedding.movie_id.in_([movie.id for movie in movies]),
                        MovieEmbedding.model == model,
                        MovieEmbedding.model_digest == model_digest,
                    )
                )
            }
            for movie in movies:
                source_digest = movie_source_digest(movie)
                current = existing.get(movie.id)
                if current is None or current.source_digest != source_digest:
                    detected.append((movie, source_digest))
                else:
                    batch_unchanged += 1
            stale = detected
            if limit is not None:
                stale = stale[: limit - embedded]
            stale_complete = True
            unchanged += batch_unchanged
            stale_count += len(detected)
            if not stale:
                continue
            vectors = request_embeddings(
                client,
                [build_movie_document(movie) for movie, _ in stale],
                model,
                ollama_url,
                dimensions,
                timeout,
            )
            for (movie, source_digest), vector in zip(stale, vectors, strict=True):
                statement = pg_insert(MovieEmbedding).values(
                    movie_id=movie.id,
                    model=model,
                    model_digest=model_digest,
                    dimensions=dimensions,
                    source_digest=source_digest,
                    embedding=vector,
                )
                statement = statement.on_conflict_do_update(
                    constraint="uq_movie_embeddings_movie_model_digest",
                    set_={
                        "dimensions": statement.excluded.dimensions,
                        "source_digest": statement.excluded.source_digest,
                        "embedding": statement.excluded.embedding,
                        "updated_at": func.now(),
                    },
                )
                session.execute(statement)
            writer.advance(len(stale))
        except Exception:
            session.rollback()
            if fail_fast:
                raise
            failed += len(stale) if stale_complete else len(movies)
            logger.exception(
                "embedding batch failed",
                extra={"batch_movies": len(movies), "stale_movies": len(stale), "model": model},
            )
            continue
        embedded += len(stale)
        if progress is not None:
            progress(embedded)
    writer.finish()
    return _embedding_stats(
        scanned=scanned,
        stale=stale_count,
        embedded=embedded,
        unchanged=unchanged,
        failed=failed,
    )


COVERAGE_VOTE_BUCKETS: Final[tuple[tuple[str, int, int | None], ...]] = (
    ("0", 0, 0),
    ("1-99", 1, 99),
    ("100-499", 100, 499),
    ("500-1999", 500, 1999),
    ("2000-9999", 2000, 9999),
    ("10000+", 10000, None),
)


@dataclass(frozen=True)
class EmbeddingCoverageRow:
    tier: str
    vote_bucket: str
    movies: int
    embedded: int
    coverage: float


def _vote_bucket_conditions(low: int, high: int | None) -> tuple[ColumnElement[bool], ...]:
    votes = func.coalesce(Movie.vote_count, 0)
    if high is None:
        return (votes >= low,)
    if low == high:
        return (votes == low,)
    return (votes >= low, votes <= high)


def _coverage_row(
    session: Session,
    tier: str,
    vote_bucket: str,
    conditions: tuple[ColumnElement[bool], ...],
    embedding_filters: tuple[ColumnElement[bool], ...],
) -> EmbeddingCoverageRow:
    movies = int(session.scalar(select(func.count()).select_from(Movie).where(*conditions)) or 0)
    embedded = int(
        session.scalar(
            select(func.count())
            .select_from(MovieEmbedding)
            .join(Movie, Movie.id == MovieEmbedding.movie_id)
            .where(*conditions, *embedding_filters)
        )
        or 0
    )
    return EmbeddingCoverageRow(
        tier=tier,
        vote_bucket=vote_bucket,
        movies=movies,
        embedded=embedded,
        coverage=embedded / movies if movies else 0.0,
    )


def embedding_coverage(
    session: Session,
    *,
    model: str,
    model_digest: str,
) -> list[EmbeddingCoverageRow]:
    tiers: tuple[tuple[str, tuple[ColumnElement[bool], ...]], ...] = (
        ("tier_0", ()),
        ("tier_1", deck_eligible_conditions()),
        ("tier_2", embedded_tier_conditions()),
    )
    embedding_filters = embedding_matches(model, model_digest, EMBED_DIMENSIONS)
    rows: list[EmbeddingCoverageRow] = []
    for tier, tier_conditions in tiers:
        for bucket, low, high in COVERAGE_VOTE_BUCKETS:
            conditions = (*tier_conditions, *_vote_bucket_conditions(low, high))
            rows.append(_coverage_row(session, tier, bucket, conditions, embedding_filters))
        rows.append(_coverage_row(session, tier, "all", tier_conditions, embedding_filters))
    return rows


def prune_out_of_tier_embeddings(session: Session, *, dry_run: bool = False, reindex: bool = False) -> dict[str, int]:
    keep = select(Movie.id).where(*embedded_tier_conditions())
    total = int(session.scalar(select(func.count()).select_from(MovieEmbedding)) or 0)
    pruned = int(
        session.scalar(select(func.count()).select_from(MovieEmbedding).where(MovieEmbedding.movie_id.not_in(keep)))
        or 0
    )
    kept = total - pruned
    if dry_run:
        return {"pruned": pruned, "kept": kept}
    if pruned > 0:
        session.execute(delete(MovieEmbedding).where(MovieEmbedding.movie_id.not_in(keep)))
        session.commit()
    if pruned > 0 or reindex:
        session.execute(text(f"REINDEX INDEX {EMBEDDING_HNSW_INDEX}"))
        session.commit()
    return {"pruned": pruned, "kept": kept}
