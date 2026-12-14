"""external scores

Revision ID: 000l_external_scores
Revises: 000k_movie_signals_refreshed_at
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "000l_external_scores"
down_revision: str | None = "000k_movie_signals_refreshed_at"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("movies", sa.Column("external_score", sa.Float(), nullable=True))
    op.add_column("movies", sa.Column("external_synced_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("movies", sa.Column("mdblist_score", sa.Float(), nullable=True))
    op.create_table(
        "movie_external_ratings",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "movie_id",
            sa.BigInteger(),
            sa.ForeignKey("movies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("votes", sa.Integer(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("movie_id", "source", name="uq_movie_external_ratings_movie_source"),
    )
    op.create_index("ix_movie_external_ratings_movie", "movie_external_ratings", ["movie_id"])


def downgrade() -> None:
    op.drop_index("ix_movie_external_ratings_movie", table_name="movie_external_ratings")
    op.drop_table("movie_external_ratings")
    op.drop_column("movies", "mdblist_score")
    op.drop_column("movies", "external_synced_at")
    op.drop_column("movies", "external_score")
