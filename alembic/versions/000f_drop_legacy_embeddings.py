"""drop legacy movie embeddings

Revision ID: 000f_drop_legacy_embeddings
Revises: 000e_movie_embeddings
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "000f_drop_legacy_embeddings"
down_revision: str | None = "000e_movie_embeddings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index("ix_movies_embeddings_hnsw", table_name="movies")
    op.drop_column("movies", "embeddings")


def downgrade() -> None:
    op.add_column("movies", sa.Column("embeddings", Vector(1024), nullable=True))
    op.create_index(
        "ix_movies_embeddings_hnsw",
        "movies",
        ["embeddings"],
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embeddings": "vector_cosine_ops"},
    )
