"""search events

Revision ID: 000g_search_events
Revises: 000f_drop_legacy_embeddings
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "000g_search_events"
down_revision: str | None = "000f_drop_legacy_embeddings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "search_events",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("viewer_key", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=16), nullable=False),
        sa.Column("query", sa.Text(), nullable=True),
        sa.Column("media_type", sa.String(length=10), nullable=True),
        sa.Column("year", sa.SmallInteger(), nullable=True),
        sa.Column("strategy", sa.String(length=16), nullable=True),
        sa.Column("result_movie_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("result_count", sa.Integer(), nullable=True),
        sa.Column("used_tmdb_fallback", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("movie_id", sa.BigInteger(), nullable=True),
        sa.Column("tmdb_id", sa.Integer(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("event_type IN ('search', 'click', 'add')", name=op.f("ck_search_events_event_type")),
        sa.ForeignKeyConstraint(["movie_id"], ["movies.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_search_events_created_at", "search_events", ["created_at"])
    op.create_index(
        "ix_search_events_event_type_created_at",
        "search_events",
        ["event_type", "created_at"],
    )
    op.create_index("ix_search_events_viewer_key", "search_events", ["viewer_key"])


def downgrade() -> None:
    op.drop_index("ix_search_events_viewer_key", table_name="search_events")
    op.drop_index("ix_search_events_event_type_created_at", table_name="search_events")
    op.drop_index("ix_search_events_created_at", table_name="search_events")
    op.drop_table("search_events")
