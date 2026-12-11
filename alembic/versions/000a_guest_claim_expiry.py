# expire claimed guest rows
#
# Revision ID: 000a_guest_claim_expiry
# Revises: 2b0db47cfe7b
# Create Date: 2026-11-29 00:00:00.000000

from collections.abc import Sequence

from alembic import op


revision: str = "000a_guest_claim_expiry"
down_revision: str | None = "2b0db47cfe7b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Before this migration, claimed guests kept expires_at = NULL. After the
    # claimed_by FK is set null by a user delete, those rows would look active.
    op.execute("UPDATE guests SET expires_at = now() WHERE claimed_by_user_id IS NOT NULL AND expires_at IS NULL")


def downgrade() -> None:
    # Irreversible: the backfill only expires existing rows, and the original
    # NULL values cannot be distinguished from rows that were already expired.
    pass
