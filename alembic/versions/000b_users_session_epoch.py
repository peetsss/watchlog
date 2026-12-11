# users session epoch
#
# Revision ID: 000b_users_session_epoch
# Revises: 000a_guest_claim_expiry
# Create Date: 2026-12-04 00:00:00.000000

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "000b_users_session_epoch"
down_revision: str | None = "000a_guest_claim_expiry"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Existing users backfill to 1; member sessions without an epoch are rejected.
    op.add_column("users", sa.Column("session_epoch", sa.Integer(), server_default="1", nullable=False))


def downgrade() -> None:
    op.drop_column("users", "session_epoch")
