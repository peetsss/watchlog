"""movie signals refreshed at

Revision ID: 000k_movie_signals_refreshed_at
Revises: 000j_group_movie_source
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "000k_movie_signals_refreshed_at"
down_revision: str | None = "000j_group_movie_source"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "movies",
        sa.Column("signals_refreshed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("movies", "signals_refreshed_at")
