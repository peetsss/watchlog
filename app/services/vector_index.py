from sqlalchemy import ColumnElement, Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.models.embedding import MovieEmbedding


def embedding_matches(model: str, model_digest: str, dimensions: int) -> tuple[ColumnElement[bool], ...]:
    return (
        MovieEmbedding.model == model,
        MovieEmbedding.model_digest == model_digest,
        MovieEmbedding.dimensions == dimensions,
    )


def hnsw_configuration_statements(depth: int) -> tuple[Select[tuple[str]], Select[tuple[str]]]:
    return (
        select(func.set_config("hnsw.ef_search", str(depth), True)),
        select(func.set_config("hnsw.iterative_scan", "strict_order", True)),
    )


async def configure_hnsw(db: AsyncSession, depth: int) -> None:
    for statement in hnsw_configuration_statements(depth):
        await db.execute(statement)


def configure_hnsw_sync(session: Session, depth: int) -> None:
    for statement in hnsw_configuration_statements(depth):
        session.execute(statement)
