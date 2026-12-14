"""external rating source check

Revision ID: 000m_external_rating_source
Revises: 000l_external_scores
Create Date: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "000m_external_rating_source"
down_revision: str | None = "000l_external_scores"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SOURCE_CHECK = "source IN ('imdb', 'letterboxd', 'tomatoes', 'popcorn', 'metacritic', 'trakt')"


def upgrade() -> None:
    op.create_check_constraint(
        op.f("ck_movie_external_ratings_source"),
        "movie_external_ratings",
        SOURCE_CHECK,
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_movie_external_ratings_source"), "movie_external_ratings", type_="check")
