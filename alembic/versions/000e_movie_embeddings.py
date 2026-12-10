"""movie embeddings table

Revision ID: 000e_movie_embeddings
Revises: 000d_movies_retrieval
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "000e_movie_embeddings"
down_revision: str | None = "000d_movies_retrieval"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "movie_embeddings",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("movie_id", sa.BigInteger(), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("model_digest", sa.String(length=128), nullable=False),
        sa.Column("dimensions", sa.SmallInteger(), nullable=False),
        sa.Column("source_digest", sa.String(length=64), nullable=False),
        sa.Column("embedding", Vector(1024), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("dimensions > 0", name=op.f("ck_movie_embeddings_dimensions_positive")),
        sa.ForeignKeyConstraint(["movie_id"], ["movies.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("movie_id", "model", "model_digest", name="uq_movie_embeddings_movie_model_digest"),
    )
    op.create_index(
        "ix_movie_embeddings_hnsw",
        "movie_embeddings",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.create_index(
        "ix_movie_embeddings_model_digest",
        "movie_embeddings",
        ["model", "model_digest"],
    )


def downgrade() -> None:
    op.drop_index("ix_movie_embeddings_model_digest", table_name="movie_embeddings")
    op.drop_index("ix_movie_embeddings_hnsw", table_name="movie_embeddings")
    op.drop_table("movie_embeddings")
