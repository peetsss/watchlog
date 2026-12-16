"""drop redundant external rating movie index

Revision ID: 000n_drop_rating_index
Revises: 000m_external_rating_source
Create Date: 2026-12-15
"""

from collections.abc import Sequence

from alembic import op

revision: str = "000n_drop_rating_index"
down_revision: str | None = "000m_external_rating_source"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index("ix_movie_external_ratings_movie", table_name="movie_external_ratings")


def downgrade() -> None:
    op.create_index("ix_movie_external_ratings_movie", "movie_external_ratings", ["movie_id"])
