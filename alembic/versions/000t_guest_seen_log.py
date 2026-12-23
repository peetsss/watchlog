"""guest seen log

Revision ID: 000t_guest_seen_log
Revises: 000s_group_comments
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "000t_guest_seen_log"
down_revision: str | None = "000s_group_comments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "guest_seen_entries",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("guest_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("movie_id", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["guest_id"],
            ["guests.id"],
            name=op.f("fk_guest_seen_entries_guest_id_guests"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["movie_id"],
            ["movies.id"],
            name=op.f("fk_guest_seen_entries_movie_id_movies"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_guest_seen_entries")),
        sa.UniqueConstraint("guest_id", "movie_id", name="uq_guest_seen_entries_guest_movie"),
    )
    op.create_index("ix_guest_seen_entries_movie_id", "guest_seen_entries", ["movie_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_guest_seen_entries_movie_id", table_name="guest_seen_entries")
    op.drop_table("guest_seen_entries")
