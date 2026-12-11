from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.embedding import MovieEmbedding


def embedding_matches(model: str, model_digest: str, dimensions: int) -> tuple[ColumnElement[bool], ...]:
    return (
        MovieEmbedding.model == model,
        MovieEmbedding.model_digest == model_digest,
        MovieEmbedding.dimensions == dimensions,
    )


async def configure_hnsw(db: AsyncSession, depth: int) -> None:
    await db.execute(select(func.set_config("hnsw.ef_search", str(depth), True)))
    await db.execute(select(func.set_config("hnsw.iterative_scan", "strict_order", True)))
