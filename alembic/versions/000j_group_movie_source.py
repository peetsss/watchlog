"""group movie source

Revision ID: 000j_group_movie_source
Revises: 000i_lobby_ideas
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "000j_group_movie_source"
down_revision: str | None = "000i_lobby_ideas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BACKFILL_MOVIE_NIGHT_SOURCES_SQL = """
UPDATE group_movies AS gm
SET source = 'movie_night'
WHERE gm.source = 'member'
  AND EXISTS (
    SELECT 1
    FROM lobbies AS l
    LEFT JOIN lobby_participants AS host ON host.id = l.host_participant_id
    WHERE l.group_id = gm.group_id
      AND (
        to_jsonb(l)->>'winner_movie_id' = gm.movie_id::text
        OR to_jsonb(l)->'winner_movie_ids' @> jsonb_build_array(gm.movie_id)
      )
      AND l.type = 'group'
      AND l.status = 'finished'
      AND l.finished_at IS NOT NULL
      AND gm.added_at >= l.finished_at - interval '10 seconds'
      AND gm.added_at <= l.finished_at + interval '1 minute'
      AND host.user_id IS NOT DISTINCT FROM gm.suggested_by_id
  )
"""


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
