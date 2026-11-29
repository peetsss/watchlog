import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from redis import Redis
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.celery_app import celery_app
from app.core.config import get_settings
from app.domain.lobby import rules
from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyParticipant
from app.models.user import User
from app.realtime.events import LobbyChanged
from app.realtime.hub import LOBBY_CHANNEL_PREFIX, serialize_event
from app.services import lobby_store
from app.workers.runtime import get_worker_runtime

logger = logging.getLogger(__name__)

ABANDONED_LOBBY_HOURS = 24


def _publish(events: list[LobbyChanged]) -> None:
    if not events:
        return
    settings = get_settings()
    try:
        client = Redis.from_url(
            settings.redis_url,
            socket_timeout=2.0,
            socket_connect_timeout=2.0,
        )
        try:
            for event in events:
                client.publish(f"{LOBBY_CHANNEL_PREFIX}{event.lobby_id}", serialize_event(event))
        finally:
            client.close()
    except Exception:
        logger.exception("Failed to publish guest-cleanup lobby events")


def _active_replacement(
    session: Session,
    lobby: Lobby,
    participant: LobbyParticipant,
    expired_ids: set[UUID],
    now: datetime,
) -> LobbyParticipant | None:
    candidates = session.scalars(
        select(LobbyParticipant)
        .where(
            LobbyParticipant.lobby_id == lobby.id,
            LobbyParticipant.id != participant.id,
            or_(
                LobbyParticipant.guest_id.is_(None),
                LobbyParticipant.guest_id.not_in(expired_ids),
            ),
        )
        .order_by(LobbyParticipant.joined_at, LobbyParticipant.id)
    )
    for candidate in candidates:
        if candidate.user_id is not None:
            user = session.get(User, candidate.user_id)
            if user is not None and user.is_active:
                return candidate
        elif candidate.guest_id is not None:
            guest = session.get(Guest, candidate.guest_id)
            if (
                guest is not None
                and guest.claimed_by_user_id is None
                and (guest.expires_at is None or guest.expires_at >= now)
            ):
                return candidate
    return None


@celery_app.task(name="watchlog.guests.cleanup_expired")
def cleanup_expired_guests() -> int:
    sessionmaker_instance = get_worker_runtime().sessionmaker
    now = datetime.now(UTC)
    with sessionmaker_instance() as session:
        guest_ids = list(
            session.scalars(
                select(Guest.id).where(
                    Guest.claimed_by_user_id.is_(None),
                    Guest.expires_at.is_not(None),
                    Guest.expires_at < now,
                )
            )
        )
    expired_ids = set(guest_ids)
    deleted = 0
    for guest_id in guest_ids:
        events: list[LobbyChanged] = []
        with sessionmaker_instance() as session:
            guest = session.get(Guest, guest_id, with_for_update=True, populate_existing=True)
            if (
                guest is None
                or guest.claimed_by_user_id is not None
                or guest.expires_at is None
                or guest.expires_at >= now
            ):
                continue
            participants = sorted(
                session.scalars(select(LobbyParticipant).where(LobbyParticipant.guest_id == guest.id)),
                key=lambda participant: str(participant.lobby_id),
            )
            removals: dict[UUID, list[UUID]] = {}
            replacements: dict[UUID, UUID] = {}
            deleted_lobbies: set[UUID] = set()
            for participant in participants:
                lobby = session.get(
                    Lobby,
                    participant.lobby_id,
                    with_for_update=True,
                    populate_existing=True,
                )
                if lobby is None:
                    continue
                removals.setdefault(lobby.id, []).append(participant.id)
                if lobby.host_participant_id != participant.id:
                    continue
                replacement = _active_replacement(session, lobby, participant, expired_ids, now)
                if replacement is None:
                    deleted_lobbies.add(lobby.id)
                else:
                    replacements[lobby.id] = replacement.id

            for lobby_id in sorted(removals, key=str):
                lobby = session.get(Lobby, lobby_id, with_for_update=True, populate_existing=True)
                if lobby is None:
                    continue
                if lobby_id in deleted_lobbies:
                    events.append(LobbyChanged(lobby.id, lobby.version + 1, "lobby_deleted"))
                    session.delete(lobby)
                    continue
                event = lobby_store.remove_participants_sync(
                    session,
                    lobby,
                    set(removals[lobby_id]),
                    "guest_cleanup",
                    host_replacement_id=replacements.get(lobby_id),
                )
                if event is not None:
                    events.append(event)
            session.delete(guest)
            session.commit()
        _publish(events)
        deleted += 1
    return deleted


@celery_app.task(name="watchlog.guests.cleanup_lobbies")
def cleanup_abandoned_lobbies() -> int:
    sessionmaker_instance = get_worker_runtime().sessionmaker
    cutoff = datetime.now(UTC) - timedelta(hours=ABANDONED_LOBBY_HOURS)
    with sessionmaker_instance() as session:
        stale = list(
            session.execute(
                delete(Lobby)
                .where(
                    Lobby.type == rules.OPEN_LOBBY,
                    Lobby.status.in_(list(rules.ACTIVE_STATUSES)),
                    Lobby.updated_at < cutoff,
                )
                .returning(Lobby.id, Lobby.version)
            )
        )
        session.commit()
    _publish([LobbyChanged(lobby_id, version + 1, "lobby_deleted") for lobby_id, version in stale])
    return len(stale)
