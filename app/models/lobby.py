import uuid
from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    false,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine.interfaces import ExecutionContext
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


def _default_group_taste(context: ExecutionContext) -> bool:
    return context.get_current_parameters().get("type") == "group"


class Lobby(TimestampMixin, Base):
    __tablename__ = "lobbies"
    __table_args__ = (
        CheckConstraint("type IN ('group', 'open')", name="type"),
        CheckConstraint("status IN ('ready', 'playing', 'final_round', 'finished')", name="status"),
        CheckConstraint("pool_strategy IN ('random', 'taste', 'popular')", name="pool_strategy"),
        CheckConstraint(
            "(type = 'group' AND group_id IS NOT NULL) OR (type = 'open' AND group_id IS NULL)",
            name="group_matches_type",
        ),
        CheckConstraint("type = 'group' OR use_group_taste = false", name="open_group_taste"),
        Index(
            "uq_lobbies_active_group",
            "group_id",
            unique=True,
            postgresql_where=text("status IN ('ready', 'playing', 'final_round')"),
        ),
        Index("ix_lobbies_status", "status"),
        Index("ix_lobbies_group_status", "group_id", "status"),
        Index("ix_lobbies_host_participant_id", "host_participant_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    group_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("groups.id", ondelete="CASCADE"),
    )
    type: Mapped[str] = mapped_column(String(8), default="open", server_default="open", nullable=False)
    host_participant_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True))
    status: Mapped[str] = mapped_column(String(12), default="ready", server_default="ready", nullable=False)
    pool_strategy: Mapped[str] = mapped_column(
        String(10),
        default="random",
        server_default="random",
        nullable=False,
    )
    use_group_taste: Mapped[bool] = mapped_column(
        Boolean,
        default=_default_group_taste,
        server_default=false(),
        nullable=False,
    )
    use_member_taste: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=true(),
        nullable=False,
    )
    pool: Mapped[list[int]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False)
    pool_index: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    finalists: Mapped[list[int]] = mapped_column(
        JSONB,
        default=list,
        server_default=text("'[]'::jsonb"),
        nullable=False,
    )
    winner_movie_ids: Mapped[list[int]] = mapped_column(
        JSONB,
        default=list,
        server_default=text("'[]'::jsonb"),
        nullable=False,
    )
    revealed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    picks_revealed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LobbyParticipant(Base):
    __tablename__ = "lobby_participants"
    __table_args__ = (
        Index(
            "uq_lobby_participants_user",
            "lobby_id",
            "user_id",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL"),
        ),
        Index(
            "uq_lobby_participants_guest",
            "lobby_id",
            "guest_id",
            unique=True,
            postgresql_where=text("guest_id IS NOT NULL"),
        ),
        CheckConstraint("num_nonnulls(user_id, guest_id) = 1", name="identity"),
        Index("ix_lobby_participants_lobby_id", "lobby_id"),
        Index("ix_lobby_participants_user_id", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    lobby_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("lobbies.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
    )
    guest_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("guests.id", ondelete="CASCADE"),
    )
    display_name: Mapped[str] = mapped_column(String(150), nullable=False)
    is_ready: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class LobbyIdea(Base):
    __tablename__ = "lobby_ideas"
    __table_args__ = (
        CheckConstraint("kind IN ('genre', 'decade', 'title')", name="kind"),
        UniqueConstraint(
            "lobby_id",
            "participant_id",
            "normalized_value",
            name="uq_lobby_ideas_participant_value",
        ),
        Index("ix_lobby_ideas_participant_id", "participant_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    lobby_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("lobbies.id", ondelete="CASCADE"),
        nullable=False,
    )
    participant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("lobby_participants.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    value: Mapped[str] = mapped_column(String(80), nullable=False)
    normalized_value: Mapped[str] = mapped_column(String(256), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class LobbyVote(Base):
    __tablename__ = "lobby_votes"
    __table_args__ = (
        CheckConstraint("choice IN ('interested', 'watched', 'not_interested')", name="choice"),
        Index("ix_lobby_votes_participant_id", "participant_id"),
    )

    lobby_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("lobbies.id", ondelete="CASCADE"),
        primary_key=True,
    )
    movie_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("movies.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    participant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("lobby_participants.id", ondelete="CASCADE"),
        primary_key=True,
    )
    choice: Mapped[str] = mapped_column(String(15), nullable=False)


class LobbyPick(Base):
    __tablename__ = "lobby_picks"
    __table_args__ = (Index("ix_lobby_picks_participant_id", "participant_id"),)

    lobby_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("lobbies.id", ondelete="CASCADE"),
        primary_key=True,
    )
    participant_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("lobby_participants.id", ondelete="CASCADE"),
        primary_key=True,
    )
    movie_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("movies.id", ondelete="RESTRICT"),
        primary_key=True,
    )
