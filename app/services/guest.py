import logging
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.domain.lobby import engine
from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyParticipant
from app.models.personal import GuestSeenEntry
from app.models.user import User
from app.services import lobby_pool, lobby_store, locks, personal_list
from app.services.moderation import is_allowed_name
from app.services.recommendations import PoolConfig

logger = logging.getLogger(__name__)

GUEST_CLAIM_RETRY_LIMIT: Final[int] = 5


async def create_guest(db: AsyncSession, display_name: str, ttl_seconds: int) -> Guest:
    cleaned_name = display_name.strip()
    if not is_allowed_name(cleaned_name):
        raise AppError(
            "That display name isn't allowed. Pick another one.",
            code="display_name_not_allowed",
            status_code=400,
        )
    guest = Guest(
        display_name=cleaned_name,
        expires_at=datetime.now(UTC) + timedelta(seconds=ttl_seconds),
    )
    db.add(guest)
    await db.flush()
    return guest


class _GuestSeenLogChanged(Exception):
    pass


async def _lock_guest_and_seen_movies(db: AsyncSession, guest_id: UUID) -> Guest | None:
    for _ in range(GUEST_CLAIM_RETRY_LIMIT):
        try:
            async with db.begin_nested():
                guest_movie_ids = list(
                    await db.scalars(
                        select(GuestSeenEntry.movie_id)
                        .where(GuestSeenEntry.guest_id == guest_id)
                        .order_by(GuestSeenEntry.movie_id)
                    )
                )
                locked_movie_ids = set(await locks.lock_movies(db, guest_movie_ids))
                guest = await db.scalar(
                    select(Guest)
                    .where(Guest.id == guest_id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
                if guest is None or guest.claimed_by_user_id is not None:
                    return guest
                current_movie_ids = set(
                    await db.scalars(select(GuestSeenEntry.movie_id).where(GuestSeenEntry.guest_id == guest_id))
                )
                if not current_movie_ids <= locked_movie_ids:
                    raise _GuestSeenLogChanged
                return guest
        except _GuestSeenLogChanged:
            continue
    raise GuestClaimError()


async def claim_guest(
    db: AsyncSession,
    guest_id: UUID,
    user: User,
    *,
    pool_config: PoolConfig,
) -> tuple[Guest | None, list[lobby_store.SaveOutcome]]:
    await locks.lock_user(db, user.id)
    guest = await _lock_guest_and_seen_movies(db, guest_id)
    now = datetime.now(UTC)
    if guest is None or guest.claimed_by_user_id is not None:
        return None, []
    if guest.expires_at is not None and guest.expires_at <= now:
        return None, []

    participants = list(await db.scalars(select(LobbyParticipant).where(LobbyParticipant.guest_id == guest.id)))
    lobby_ids = sorted({participant.lobby_id for participant in participants}, key=str)
    lobbies = (
        list(
            await db.scalars(
                select(Lobby)
                .where(Lobby.id.in_(lobby_ids))
                .order_by(Lobby.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        if lobby_ids
        else []
    )
    lobbies_by_id = {lobby.id: lobby for lobby in lobbies}
    await personal_list.merge_guest_seen_entries_locked(db, guest.id, user.id)
    outcomes: list[lobby_store.SaveOutcome] = []
    for lobby_id in lobby_ids:
        lobby = lobbies_by_id.get(lobby_id)
        if lobby is None:
            continue
        participant = await db.scalar(
            select(LobbyParticipant)
            .where(
                LobbyParticipant.lobby_id == lobby_id,
                LobbyParticipant.guest_id == guest.id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if participant is None:
            continue
        before_participants = await lobby_store.participants(db, lobby.id)
        before = await lobby_store.load_game(db, lobby, before_participants)
        existing = await db.scalar(
            select(LobbyParticipant).where(
                LobbyParticipant.lobby_id == participant.lobby_id,
                LobbyParticipant.user_id == user.id,
            )
        )
        if existing is None:
            lobby_store.convert_guest_participant(participant, user)
        else:
            await lobby_store.merge_participant(db, lobby, participant, existing)
        await db.flush()
        remaining = await lobby_store.participants(db, lobby.id)
        await lobby_pool.rebuild_open_lobby_pool(db, lobby, remaining, pool_config=pool_config)
        after = engine.reconcile(await lobby_store.load_game(db, lobby, remaining))
        outcomes.append(
            await lobby_store.save_game(
                db,
                lobby,
                remaining,
                before,
                after,
                "guest_claim",
                force=True,
            )
        )

    guest.claimed_by_user_id = user.id
    guest.expires_at = now
    await db.flush()
    return guest, outcomes


class GuestClaimError(AppError):
    def __init__(self) -> None:
        super().__init__(
            "We couldn't move your guest seat into this account. Try again.",
            code="guest_claim_failed",
            status_code=503,
        )


async def claim_guest_for_session(
    db: AsyncSession,
    guest_id: UUID,
    user: User,
    *,
    pool_config: PoolConfig,
) -> tuple[Guest | None, list[lobby_store.SaveOutcome]]:
    username = user.username
    try:
        return await claim_guest(db, guest_id, user, pool_config=pool_config)
    except Exception as exc:
        logger.exception("Failed to claim guest %s for user %s", guest_id, username)
        raise GuestClaimError from exc
