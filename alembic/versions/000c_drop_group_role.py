# drop group membership role
#
# Revision ID: 000c_drop_group_role
# Revises: 000b_users_session_epoch
# Create Date: 2026-12-09 00:00:00.000000

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "000c_drop_group_role"
down_revision: str | None = "000b_users_session_epoch"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("role", "group_memberships", type_="check")
    op.drop_column("group_memberships", "role")


def downgrade() -> None:
    op.add_column(
        "group_memberships",
        sa.Column("role", sa.String(length=10), server_default="member", nullable=False),
    )
    op.create_check_constraint("role", "group_memberships", "role IN ('admin', 'member')")
