"""lobby winner movie id list

Revision ID: 000p_lobby_winners
Revises: 000o_lobby_picks_multi
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "000p_lobby_winners"
down_revision: str | None = "000o_lobby_picks_multi"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BACKFILL_WINNER_IDS_SQL = """
UPDATE lobbies
SET winner_movie_ids = jsonb_build_array(winner_movie_id)
WHERE winner_movie_id IS NOT NULL
  AND winner_movie_ids = '[]'::jsonb
"""


def upgrade() -> None:
    op.add_column(
        "lobbies",
        sa.Column(
            "winner_movie_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.execute(BACKFILL_WINNER_IDS_SQL)


def downgrade() -> None:
    op.drop_column("lobbies", "winner_movie_ids")
