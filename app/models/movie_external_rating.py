from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.external_ratings import EXTERNAL_RATING_SOURCE_LIST
from app.models.base import Base


class MovieExternalRating(Base):
    __tablename__ = "movie_external_ratings"
    __table_args__ = (
        CheckConstraint(f"source IN ({EXTERNAL_RATING_SOURCE_LIST})", name="source"),
        UniqueConstraint("movie_id", "source", name="uq_movie_external_ratings_movie_source"),
        Index("ix_movie_external_ratings_movie", "movie_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    movie_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("movies.id", ondelete="CASCADE"),
        nullable=False,
    )
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    votes: Mapped[int | None] = mapped_column(Integer)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


__all__ = ["MovieExternalRating"]
