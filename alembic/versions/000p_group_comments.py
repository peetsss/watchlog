"""group comments and canonical personal scores

Revision ID: 000p_group_comments
Revises: 000o_personal_list
Create Date: 2026-12-20

Backfills personal_entries from legacy reviews: one watched entry per
(member, movie), taking the score from the review with the latest updated_at
and breaking ties by the highest review id. Copies every legacy review's
comment, spoiler flag and timestamps into group_comments, then recomputes
group_movies.status from active members' canonical personal scores before
dropping the reviews table.

Downgrade rebuilds reviews only for preserved group_comments rows joined to
the member's current canonical watched personal entry for that film, including
members who have since left the group. It cannot restore a legacy review whose
personal entry was later unscored or deleted, and it does not synthesize a
review for a post-upgrade score on a film with no preserved group comment.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "000p_group_comments"
down_revision: str | None = "000o_personal_list"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BACKFILL_PERSONAL_ENTRIES_SQL = """
INSERT INTO personal_entries (user_id, movie_id, status, score, created_at, updated_at)
SELECT user_id, movie_id, 'watched', score, created_at, updated_at
FROM (
    SELECT
        reviews.user_id,
        group_movies.movie_id,
        reviews.score,
        reviews.created_at,
        reviews.updated_at,
        ROW_NUMBER() OVER (
            PARTITION BY reviews.user_id, group_movies.movie_id
            ORDER BY reviews.updated_at DESC, reviews.id DESC
        ) AS position
    FROM reviews
    JOIN group_movies ON group_movies.id = reviews.group_movie_id
) ranked
WHERE position = 1
ON CONFLICT (user_id, movie_id) DO UPDATE SET
    status = 'watched',
    score = EXCLUDED.score,
    created_at = LEAST(personal_entries.created_at, EXCLUDED.created_at),
    updated_at = GREATEST(personal_entries.updated_at, EXCLUDED.updated_at)
"""

COPY_GROUP_COMMENTS_SQL = """
INSERT INTO group_comments (group_movie_id, user_id, comment, contains_spoilers, created_at, updated_at)
SELECT group_movie_id, user_id, comment, contains_spoilers, created_at, updated_at
FROM reviews
"""

RECOMPUTE_GROUP_STATUSES_SQL = """
WITH member_counts AS (
    SELECT group_memberships.group_id, COUNT(*) AS member_count
    FROM group_memberships
    JOIN users ON users.id = group_memberships.user_id
    WHERE users.is_active
    GROUP BY group_memberships.group_id
),
score_counts AS (
    SELECT group_movies.id AS group_movie_id, COUNT(*) AS score_count
    FROM group_movies
    JOIN personal_entries ON personal_entries.movie_id = group_movies.movie_id
    JOIN group_memberships
        ON group_memberships.group_id = group_movies.group_id
        AND group_memberships.user_id = personal_entries.user_id
    JOIN users ON users.id = personal_entries.user_id
    WHERE personal_entries.status = 'watched'
        AND personal_entries.score IS NOT NULL
        AND users.is_active
    GROUP BY group_movies.id
),
recomputed AS (
    SELECT
        group_movies.id,
        CASE
            WHEN COALESCE(member_counts.member_count, 0) > 0
             AND COALESCE(score_counts.score_count, 0) >= COALESCE(member_counts.member_count, 0) / 2 + 1
            THEN 'watched'
            ELSE 'up_next'
        END AS status
    FROM group_movies
    LEFT JOIN member_counts ON member_counts.group_id = group_movies.group_id
    LEFT JOIN score_counts ON score_counts.group_movie_id = group_movies.id
)
UPDATE group_movies
SET status = recomputed.status
FROM recomputed
WHERE group_movies.id = recomputed.id
"""

RESTORE_REVIEWS_SQL = """
INSERT INTO reviews (group_movie_id, user_id, score, comment, contains_spoilers, created_at, updated_at)
SELECT
    group_comments.group_movie_id,
    group_comments.user_id,
    personal_entries.score,
    group_comments.comment,
    group_comments.contains_spoilers,
    group_comments.created_at,
    group_comments.updated_at
FROM group_comments
JOIN group_movies ON group_movies.id = group_comments.group_movie_id
JOIN personal_entries
    ON personal_entries.user_id = group_comments.user_id
    AND personal_entries.movie_id = group_movies.movie_id
WHERE personal_entries.status = 'watched'
    AND personal_entries.score IS NOT NULL
ON CONFLICT (group_movie_id, user_id) DO NOTHING
"""


def upgrade() -> None:
    op.create_table(
        "group_comments",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("group_movie_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("comment", sa.Text(), server_default="", nullable=False),
        sa.Column("contains_spoilers", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["group_movie_id"],
            ["group_movies.id"],
            name=op.f("fk_group_comments_group_movie_id_group_movies"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_group_comments_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_group_comments")),
        sa.UniqueConstraint("group_movie_id", "user_id", name="uq_group_comments_group_movie_user"),
    )
    op.create_index("ix_group_comments_group_movie_id", "group_comments", ["group_movie_id"], unique=False)
    op.create_index("ix_group_comments_user_id", "group_comments", ["user_id"], unique=False)

    op.execute(BACKFILL_PERSONAL_ENTRIES_SQL)
    op.execute(COPY_GROUP_COMMENTS_SQL)
    op.execute(RECOMPUTE_GROUP_STATUSES_SQL)

    op.drop_index("ix_reviews_user_id", table_name="reviews")
    op.drop_index("ix_reviews_group_movie_id", table_name="reviews")
    op.drop_table("reviews")


def downgrade() -> None:
    op.create_table(
        "reviews",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("group_movie_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("score", sa.Numeric(precision=3, scale=1), nullable=False),
        sa.Column("comment", sa.Text(), server_default="", nullable=False),
        sa.Column("contains_spoilers", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("score >= 1 AND score <= 10", name=op.f("ck_reviews_score_range")),
        sa.ForeignKeyConstraint(
            ["group_movie_id"],
            ["group_movies.id"],
            name=op.f("fk_reviews_group_movie_id_group_movies"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_reviews_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reviews")),
        sa.UniqueConstraint("group_movie_id", "user_id", name="uq_reviews_group_movie_user"),
    )
    op.create_index("ix_reviews_group_movie_id", "reviews", ["group_movie_id"], unique=False)
    op.create_index("ix_reviews_user_id", "reviews", ["user_id"], unique=False)

    op.execute(RESTORE_REVIEWS_SQL)

    op.drop_index("ix_group_comments_user_id", table_name="group_comments")
    op.drop_index("ix_group_comments_group_movie_id", table_name="group_comments")
    op.drop_table("group_comments")
