import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select

from app.celery_app import celery_app
from app.core.config import get_settings
from app.domain.lobby import rules
from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyParticipant
from app.realtime.events import LobbyChanged
from app.realtime.hub import SyncLobbyPublisher
from app.services.lobby_eviction import EvictionTarget, apply_eviction_sync, plan_eviction
from app.services.lobby_roster import RosterPolicy
from app.services.recommendations import pool_options_from_settings
from app.workers.runtime import get_worker_runtime

logger = logging.getLogger(__name__)

ABANDONED_LOBBY_HOURS = 24


def _publish(events: list[LobbyChanged]) -> None:
    SyncLobbyPublisher(get_settings().redis_url).publish(events)


@celery_app.task(name="watchlog.guests.cleanup_expired")
def cleanup_expired_guests() -> int:
    sessionmaker_instance = get_worker_runtime().sessionmaker
    settings = get_settings()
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
            targets: list[EvictionTarget] = []
            for participant in participants:
                lobby = session.get(
                    Lobby,
                    participant.lobby_id,
                    with_for_update=True,
                    populate_existing=True,
                )
                if lobby is None:
                    continue
                candidates = list(
                    session.scalars(
                        select(LobbyParticipant)
                        .where(LobbyParticipant.lobby_id == lobby.id)
                        .order_by(LobbyParticipant.joined_at, LobbyParticipant.id)
                    )
                )
                targets.append(
                    EvictionTarget(
                        lobby=lobby,
                        participants=candidates,
                        removed_ids={row.id for row in candidates if row.guest_id == guest.id},
                    )
                )
            policy = RosterPolicy(expired_guest_ids=frozenset(expired_ids), now=now)
            events.extend(
                apply_eviction_sync(
                    session,
                    plan_eviction(targets, policy, session),
                    "guest_cleanup",
                    embedding_model=settings.embedding_model,
                    embedding_model_digest=settings.embedding_model_digest,
                    pool_options=pool_options_from_settings(settings),
                )
            )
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
    _publish([LobbyChanged.deleted(lobby_id, version) for lobby_id, version in stale])
    return len(stale)
