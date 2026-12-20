from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domain.lobby import rules
from app.models.lobby import Lobby, LobbyParticipant
from app.realtime.events import LobbyChanged
from app.services import group_access
from app.services.lobby_roster import RosterPolicy, plan_removal
from app.services.lobby_store import (
    participants,
    participants_sync,
    remove_participants,
    remove_participants_sync,
)
from app.services.recommendations import PoolConfig, PoolOptions, coerce_pool_config, sync_pool_config


@dataclass(frozen=True)
class EvictionTarget:
    lobby: Lobby
    participants: list[LobbyParticipant]
    removed_ids: set[UUID]


@dataclass(frozen=True)
class LobbyRemoval:
    lobby: Lobby
    participant_ids: frozenset[UUID]
    host_replacement_id: UUID | None


@dataclass(frozen=True)
class LobbyEvictionPlan:
    deleted: tuple[Lobby, ...]
    removals: tuple[LobbyRemoval, ...]


def plan_eviction(
    targets: Iterable[EvictionTarget],
    policy: RosterPolicy,
    session: Session | None = None,
) -> LobbyEvictionPlan:
    deleted: list[Lobby] = []
    removals: list[LobbyRemoval] = []
    for target in targets:
        removed = target.removed_ids & {participant.id for participant in target.participants}
        if not removed:
            continue
        plan = plan_removal(target.lobby, target.participants, removed, policy, session)
        if plan.delete_lobby:
            deleted.append(target.lobby)
            continue
        removals.append(
            LobbyRemoval(
                lobby=target.lobby,
                participant_ids=frozenset(removed),
                host_replacement_id=plan.host_replacement_id,
            )
        )
    return LobbyEvictionPlan(deleted=tuple(deleted), removals=tuple(removals))


async def apply_eviction(
    db: AsyncSession,
    plan: LobbyEvictionPlan,
    reason: str,
    *,
    pool_config: PoolConfig | None = None,
    embedding_model: str | None = None,
    embedding_model_digest: str | None = None,
    pool_options: PoolOptions | None = None,
) -> list[LobbyChanged]:
    config = coerce_pool_config(
        pool_config,
        embedding_model=embedding_model,
        embedding_model_digest=embedding_model_digest,
        pool_options=pool_options,
    )
    events: list[LobbyChanged] = []
    for lobby in plan.deleted:
        events.append(LobbyChanged.deleted(lobby.id, lobby.version))
        await db.delete(lobby)
    for removal in plan.removals:
        outcome = await remove_participants(
            db,
            removal.lobby,
            set(removal.participant_ids),
            reason,
            host_replacement_id=removal.host_replacement_id,
            pool_config=config,
        )
        if outcome.event is not None:
            events.append(outcome.event)
    return events


def apply_eviction_sync(
    session: Session,
    plan: LobbyEvictionPlan,
    reason: str,
    *,
    pool_config: PoolConfig | None = None,
    embedding_model: str | None = None,
    embedding_model_digest: str | None = None,
    pool_options: PoolOptions | None = None,
) -> list[LobbyChanged]:
    config = sync_pool_config(
        pool_config,
        settings=get_settings,
        embedding_model=embedding_model,
        embedding_model_digest=embedding_model_digest,
        pool_options=pool_options,
    )
    events: list[LobbyChanged] = []
    for lobby in plan.deleted:
        events.append(LobbyChanged.deleted(lobby.id, lobby.version))
        session.delete(lobby)
    for removal in plan.removals:
        event = remove_participants_sync(
            session,
            removal.lobby,
            set(removal.participant_ids),
            reason,
            host_replacement_id=removal.host_replacement_id,
            pool_config=config,
        )
        if event is not None:
            events.append(event)
    return events


async def remove_group_member_from_lobbies(
    db: AsyncSession,
    group_id: UUID,
    user_id: int,
    *,
    pool_config: PoolConfig | None = None,
    embedding_model: str | None = None,
    embedding_model_digest: str | None = None,
    pool_options: PoolOptions | None = None,
) -> list[LobbyChanged]:
    config = coerce_pool_config(
        pool_config,
        embedding_model=embedding_model,
        embedding_model_digest=embedding_model_digest,
        pool_options=pool_options,
    )
    lobbies = list(
        await db.scalars(
            select(Lobby)
            .where(
                Lobby.group_id == group_id,
                Lobby.status.in_(list(rules.ACTIVE_STATUSES)),
            )
            .order_by(Lobby.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    active_user_ids = await group_access.active_member_ids(db, group_id)
    targets: list[EvictionTarget] = []
    for lobby in lobbies:
        current = await participants(db, lobby.id)
        targets.append(
            EvictionTarget(
                lobby=lobby,
                participants=current,
                removed_ids={row.id for row in current if row.user_id == user_id},
            )
        )
    plan = plan_eviction(targets, RosterPolicy(live_member_ids=frozenset(active_user_ids)))
    return await apply_eviction(db, plan, "member_left", pool_config=config)


def remove_user_from_lobbies_sync(
    session: Session,
    user_id: int,
    reason: str = "member_disabled",
    *,
    pool_config: PoolConfig | None = None,
    embedding_model: str | None = None,
    embedding_model_digest: str | None = None,
    pool_options: PoolOptions | None = None,
) -> list[LobbyChanged]:
    config = sync_pool_config(
        pool_config,
        settings=get_settings,
        embedding_model=embedding_model,
        embedding_model_digest=embedding_model_digest,
        pool_options=pool_options,
    )
    lobby_ids = list(
        session.scalars(
            select(LobbyParticipant.lobby_id)
            .join(Lobby, Lobby.id == LobbyParticipant.lobby_id)
            .where(
                LobbyParticipant.user_id == user_id,
                Lobby.status.in_(list(rules.ACTIVE_STATUSES)),
            )
        )
    )
    if not lobby_ids:
        return []
    lobbies = list(
        session.scalars(
            select(Lobby)
            .where(Lobby.id.in_(lobby_ids))
            .order_by(Lobby.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    targets: list[EvictionTarget] = []
    for lobby in lobbies:
        current = participants_sync(session, lobby.id)
        targets.append(
            EvictionTarget(
                lobby=lobby,
                participants=current,
                removed_ids={row.id for row in current if row.user_id == user_id},
            )
        )
    plan = plan_eviction(targets, RosterPolicy(now=datetime.now(UTC)), session)
    return apply_eviction_sync(session, plan, reason, pool_config=config)
