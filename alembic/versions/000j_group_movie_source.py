"""group movie source

Revision ID: 000j_group_movie_source
Revises: 000i_lobby_ideas
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.services.lobby_finished import BACKFILL_MOVIE_NIGHT_SOURCES_SQL

revision: str = "000j_group_movie_source"
down_revision: str | None = "000i_lobby_ideas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "group_movies",
        sa.Column("source", sa.String(length=12), server_default="member", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_group_movies_source"),
        "group_movies",
        "source IN ('member', 'movie_night')",
    )
    op.execute(BACKFILL_MOVIE_NIGHT_SOURCES_SQL)


def downgrade() -> None:
    op.drop_constraint(op.f("ck_group_movies_source"), "group_movies", type_="check")
    op.drop_column("group_movies", "source")
