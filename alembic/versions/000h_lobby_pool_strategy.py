"""lobby pool strategy

Revision ID: 000h_lobby_pool_strategy
Revises: 000g_search_events
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "000h_lobby_pool_strategy"
down_revision: str | None = "000g_search_events"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "lobbies",
        sa.Column("pool_strategy", sa.String(length=10), server_default="random", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_lobbies_pool_strategy"),
        "lobbies",
        "pool_strategy IN ('random', 'taste', 'popular')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_lobbies_pool_strategy"), "lobbies", type_="check")
    op.drop_column("lobbies", "pool_strategy")
