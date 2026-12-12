"""lobby ideas

Revision ID: 000i_lobby_ideas
Revises: 000h_lobby_pool_strategy
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "000i_lobby_ideas"
down_revision: str | None = "000h_lobby_pool_strategy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "lobby_ideas",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("lobby_id", sa.Uuid(), nullable=False),
        sa.Column("participant_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("value", sa.String(length=80), nullable=False),
        sa.Column("normalized_value", sa.String(length=120), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("kind IN ('genre', 'decade', 'title')", name=op.f("ck_lobby_ideas_kind")),
        sa.ForeignKeyConstraint(
            ["lobby_id"],
            ["lobbies.id"],
            name=op.f("fk_lobby_ideas_lobby_id_lobbies"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["participant_id"],
            ["lobby_participants.id"],
            name=op.f("fk_lobby_ideas_participant_id_lobby_participants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lobby_ideas")),
        sa.UniqueConstraint(
            "lobby_id",
            "participant_id",
            "normalized_value",
            name="uq_lobby_ideas_participant_value",
        ),
    )
    op.create_index("ix_lobby_ideas_lobby_id", "lobby_ideas", ["lobby_id"])
    op.create_index("ix_lobby_ideas_participant_id", "lobby_ideas", ["participant_id"])


def downgrade() -> None:
    op.drop_index("ix_lobby_ideas_participant_id", table_name="lobby_ideas")
    op.drop_index("ix_lobby_ideas_lobby_id", table_name="lobby_ideas")
    op.drop_table("lobby_ideas")
