from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    false,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class SearchEvent(TimestampMixin, Base):
    __tablename__ = "search_events"
    __table_args__ = (
        CheckConstraint("event_type IN ('search', 'click', 'add')", name="event_type"),
        Index("ix_search_events_created_at", "created_at"),
        Index("ix_search_events_event_type_created_at", "event_type", "created_at"),
        Index("ix_search_events_viewer_key", "viewer_key"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    viewer_key: Mapped[str] = mapped_column(String(64), nullable=False)
    event_type: Mapped[str] = mapped_column(String(16), nullable=False)
    query: Mapped[str | None] = mapped_column(Text)
    media_type: Mapped[str | None] = mapped_column(String(10))
    year: Mapped[int | None] = mapped_column(SmallInteger)
    strategy: Mapped[str | None] = mapped_column(String(16))
    result_movie_ids: Mapped[list[int] | None] = mapped_column(JSONB)
    result_count: Mapped[int | None] = mapped_column(Integer)
    used_tmdb_fallback: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=false(),
        nullable=False,
    )
    movie_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("movies.id", ondelete="SET NULL"),
    )
    tmdb_id: Mapped[int | None] = mapped_column(Integer)
    position: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
