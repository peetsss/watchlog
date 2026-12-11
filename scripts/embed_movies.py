import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402
from sqlalchemy import create_engine, func, select, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.models.embedding import MovieEmbedding  # noqa: E402
from app.models.movie import Movie  # noqa: E402
from app.services.embeddings import (  # noqa: E402
    EMBED_DIMENSIONS,
    backfill_embeddings,
    build_movie_document,
)

ANCHOR_TMDB_ID = 27205


def run_dry_run(session: Session, limit: int) -> None:
    movies = list(session.scalars(select(Movie).order_by(Movie.tmdb_id).limit(limit)))
    if not movies:
        print("dry run: no movies in database")
        return
    for movie in movies[:3]:
        document = build_movie_document(movie)
        print(f"--- tmdb_id={movie.tmdb_id} chars={len(document)} ---")
        print(document)
    print(f"dry run: built {len(movies)} documents, called nothing")


def run_verify(session: Session, model: str, model_digest: str) -> None:
    total = session.scalar(select(func.count()).select_from(Movie)) or 0
    embedded = (
        session.scalar(
            select(func.count())
            .select_from(MovieEmbedding)
            .where(MovieEmbedding.model == model, MovieEmbedding.model_digest == model_digest)
        )
        or 0
    )
    print(f"verify: {embedded}/{total} movies embedded for {model} ({model_digest})")
    if embedded == 0:
        raise SystemExit(f"verify: no embeddings for {model} ({model_digest})")

    first = session.scalars(
        select(MovieEmbedding)
        .where(MovieEmbedding.model == model, MovieEmbedding.model_digest == model_digest)
        .order_by(MovieEmbedding.movie_id)
    ).first()
    if first is not None:
        print(f"verify: sample movie_id={first.movie_id} dims={len(first.embedding)}")

    anchor = session.scalars(
        select(MovieEmbedding)
        .join(Movie, Movie.id == MovieEmbedding.movie_id)
        .where(
            Movie.tmdb_id == ANCHOR_TMDB_ID,
            MovieEmbedding.model == model,
            MovieEmbedding.model_digest == model_digest,
        )
    ).first()
    if anchor is None:
        print(f"verify: tmdb_id {ANCHOR_TMDB_ID} is not embedded, skipping neighbor check")
        return

    vector = [float(value) for value in anchor.embedding]
    neighbors = session.execute(
        text(
            """
            SELECT m.tmdb_id, m.title, round((e.embedding <=> CAST(:vector AS vector))::numeric, 4) AS distance
            FROM movie_embeddings e
            JOIN movies m ON m.id = e.movie_id
            WHERE e.model = :model AND e.model_digest = :digest AND e.movie_id <> :id
            ORDER BY e.embedding <=> CAST(:vector AS vector)
            LIMIT 5
            """
        ),
        {
            "vector": str(vector),
            "model": model,
            "digest": model_digest,
            "id": anchor.movie_id,
        },
    ).fetchall()
    print(f"verify: nearest neighbors of tmdb_id {ANCHOR_TMDB_ID}:")
    for neighbor in neighbors:
        print(f"  {neighbor.title} ({neighbor.tmdb_id}) distance={neighbor.distance}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill movie embeddings from Ollama.")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--ollama-url", default=None)
    parser.add_argument("--model", default=None)
    parser.add_argument("--model-digest", default=None)
    parser.add_argument("--dimensions", type=int, default=None)
    parser.add_argument("--ollama-timeout", type=float, default=None)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dry-run", action="store_true")
    modes.add_argument("--verify", action="store_true")
    args = parser.parse_args()

    settings = Settings()
    model = args.model if args.model is not None else settings.embedding_model
    model_digest = args.model_digest if args.model_digest is not None else settings.embedding_model_digest
    dimensions = args.dimensions if args.dimensions is not None else settings.embedding_dimensions
    batch_size = args.batch_size if args.batch_size is not None else settings.embedding_batch_size
    ollama_url = args.ollama_url if args.ollama_url is not None else settings.ollama_url
    timeout = args.ollama_timeout if args.ollama_timeout is not None else settings.embedding_timeout_seconds
    if dimensions != EMBED_DIMENSIONS:
        raise SystemExit(f"--dimensions ({dimensions}) must match the embeddings column ({EMBED_DIMENSIONS})")
    if batch_size <= 0:
        raise SystemExit("--batch-size must be positive")
    if timeout <= 0:
        raise SystemExit("--ollama-timeout must be positive")
    if args.limit is not None and args.limit < 0:
        raise SystemExit("--limit must not be negative")

    engine = create_engine(settings.sqlalchemy_url, pool_pre_ping=True)
    try:
        with Session(engine) as session:
            if args.dry_run:
                run_dry_run(session, args.limit or 5)
                return
            if args.verify:
                run_verify(session, model, model_digest)
                return

            with httpx.Client() as client:
                stats = backfill_embeddings(
                    session,
                    client,
                    model=model,
                    model_digest=model_digest,
                    dimensions=dimensions,
                    batch_size=batch_size,
                    limit=args.limit,
                    ollama_url=ollama_url,
                    timeout=timeout,
                    progress=lambda count: print(f"embedded {count} movies...", flush=True),
                )
        print(f"done: processed={stats['processed']} embedded={stats['embedded']}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
