"""drop legacy lobby winner movie id

Revision ID: 000q_drop_lobby_winner_movie_id
Revises: 000p_lobby_winners
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "000q_drop_lobby_winner_movie_id"
down_revision: str | None = "000p_lobby_winners"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BACKFILL_WINNER_MOVIE_ID_SQL = """
UPDATE lobbies
SET winner_movie_id = (winner_movie_ids->>0)::bigint
WHERE jsonb_array_length(winner_movie_ids) > 0
"""


def upgrade() -> None:
    op.drop_column("lobbies", "winner_movie_id")


def downgrade() -> None:
    op.add_column("lobbies", sa.Column("winner_movie_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_lobbies_winner_movie_id_movies",
        "lobbies",
        "movies",
        ["winner_movie_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.execute(BACKFILL_WINNER_MOVIE_ID_SQL)
