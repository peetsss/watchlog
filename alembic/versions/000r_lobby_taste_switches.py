"""lobby taste switches

Revision ID: 000r_lobby_taste_switches
Revises: 000q_guest_seen_log
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "000r_lobby_taste_switches"
down_revision: str | None = "000q_guest_seen_log"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "lobbies",
        sa.Column("use_group_taste", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "lobbies",
        sa.Column("use_member_taste", sa.Boolean(), server_default=sa.true(), nullable=False),
    )
    op.execute("UPDATE lobbies SET use_group_taste = true WHERE type = 'group'")
    op.create_check_constraint(
        op.f("ck_lobbies_open_group_taste"),
        "lobbies",
        "type = 'group' OR use_group_taste = false",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_lobbies_open_group_taste"), "lobbies", type_="check")
    op.drop_column("lobbies", "use_member_taste")
    op.drop_column("lobbies", "use_group_taste")
