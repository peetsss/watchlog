"""widen lobby picks key for multiple picks per participant

Revision ID: 000o_lobby_picks_multi
Revises: 000n_drop_rating_index
Create Date: 2026-12-20
"""

from collections.abc import Sequence

from alembic import op

revision: str = "000o_lobby_picks_multi"
down_revision: str | None = "000n_drop_rating_index"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DEDUPLICATE_PICKS_SQL = """
DELETE FROM lobby_picks AS picks
USING (
    SELECT lobby_id, participant_id, movie_id,
           row_number() OVER (PARTITION BY lobby_id, participant_id ORDER BY movie_id) AS position
    FROM lobby_picks
) AS ranked
WHERE picks.lobby_id = ranked.lobby_id
  AND picks.participant_id = ranked.participant_id
  AND picks.movie_id = ranked.movie_id
  AND ranked.position > 1
"""


def upgrade() -> None:
    op.drop_constraint(op.f("pk_lobby_picks"), "lobby_picks", type_="primary")
    op.create_primary_key(
        op.f("pk_lobby_picks"),
        "lobby_picks",
        ["lobby_id", "participant_id", "movie_id"],
    )


def downgrade() -> None:
    op.execute(DEDUPLICATE_PICKS_SQL)
    op.drop_constraint(op.f("pk_lobby_picks"), "lobby_picks", type_="primary")
    op.create_primary_key(
        op.f("pk_lobby_picks"),
        "lobby_picks",
        ["lobby_id", "participant_id"],
    )
