from typing import Final

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

EMBED_DIMENSIONS: Final[int] = 1024
EMBEDDING_HNSW_INDEX: Final[str] = "ix_movie_embeddings_hnsw"


class MovieEmbedding(TimestampMixin, Base):
    __tablename__ = "movie_embeddings"
    __table_args__ = (
        CheckConstraint("dimensions > 0", name="dimensions_positive"),
        UniqueConstraint("movie_id", "model", "model_digest", name="uq_movie_embeddings_movie_model_digest"),
        Index(
            EMBEDDING_HNSW_INDEX,
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_movie_embeddings_model_digest", "model", "model_digest"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    movie_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("movies.id", ondelete="CASCADE"),
        nullable=False,
    )
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    model_digest: Mapped[str] = mapped_column(String(128), nullable=False)
    dimensions: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    source_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBED_DIMENSIONS), nullable=False)
