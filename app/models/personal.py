from decimal import Decimal
from typing import Final
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

PERSONAL_WANT_TO_WATCH: Final[str] = "want_to_watch"
PERSONAL_SEEN: Final[str] = "seen"
PERSONAL_WATCHED: Final[str] = "watched"


class PersonalEntry(TimestampMixin, Base):
    __tablename__ = "personal_entries"
    __table_args__ = (
        UniqueConstraint("user_id", "movie_id", name="uq_personal_entries_user_movie"),
        CheckConstraint("status IN ('want_to_watch', 'seen', 'watched')", name="status"),
        CheckConstraint("score IS NULL OR (score >= 1 AND score <= 10)", name="score_range"),
        CheckConstraint(
            "(status = 'watched' AND score IS NOT NULL) OR (status <> 'watched' AND score IS NULL)",
            name="status_score",
        ),
        Index("ix_personal_entries_movie_id", "movie_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    movie_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("movies.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    score: Mapped[Decimal | None] = mapped_column(Numeric(3, 1))


class GuestSeenEntry(TimestampMixin, Base):
    __tablename__ = "guest_seen_entries"
    __table_args__ = (
        UniqueConstraint("guest_id", "movie_id", name="uq_guest_seen_entries_guest_movie"),
        Index("ix_guest_seen_entries_movie_id", "movie_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    guest_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("guests.id", ondelete="CASCADE"),
        nullable=False,
    )
    movie_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("movies.id", ondelete="CASCADE"),
        nullable=False,
    )
