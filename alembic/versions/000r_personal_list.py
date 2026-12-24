"""personal list

Revision ID: 000r_personal_list
Revises: 000q_drop_lobby_winner_movie_id
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "000r_personal_list"
down_revision: str | None = "000q_drop_lobby_winner_movie_id"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "personal_entries",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("movie_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("score", sa.Numeric(precision=3, scale=1), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('want_to_watch', 'seen', 'watched')", name=op.f("ck_personal_entries_status")),
        sa.CheckConstraint(
            "score IS NULL OR (score >= 1 AND score <= 10)",
            name=op.f("ck_personal_entries_score_range"),
        ),
        sa.CheckConstraint(
            "(status = 'watched' AND score IS NOT NULL) OR (status <> 'watched' AND score IS NULL)",
            name=op.f("ck_personal_entries_status_score"),
        ),
        sa.ForeignKeyConstraint(
            ["movie_id"],
            ["movies.id"],
            name=op.f("fk_personal_entries_movie_id_movies"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_personal_entries_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_personal_entries")),
        sa.UniqueConstraint("user_id", "movie_id", name="uq_personal_entries_user_movie"),
    )
    op.create_index("ix_personal_entries_movie_id", "personal_entries", ["movie_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_personal_entries_movie_id", table_name="personal_entries")
    op.drop_table("personal_entries")
