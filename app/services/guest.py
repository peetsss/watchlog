from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.domain.lobby import engine
from app.models.guest import Guest
from app.models.lobby import Lobby, LobbyParticipant
from app.models.user import User
from app.services import lobby_store
from app.services.lobby_events import LobbyEventPolicy, flush_pending_events
from app.services.moderation import is_allowed_name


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
    await db.commit()
    await db.refresh(guest)
    return guest


async def touch_guest(db: AsyncSession, guest: Guest, ttl_seconds: int) -> None:
    now = datetime.now(UTC)
    if guest.expires_at is not None and guest.expires_at > now + timedelta(seconds=ttl_seconds // 2):
        return
    guest.expires_at = now + timedelta(seconds=ttl_seconds)
    await db.commit()


async def claim_guest(db: AsyncSession, guest_id: UUID, user: User, *, commit: bool = True) -> Guest | None:
    guest = await db.scalar(
        select(Guest).where(Guest.id == guest_id).with_for_update().execution_options(populate_existing=True)
    )
    now = datetime.now(UTC)
    if guest is None or guest.claimed_by_user_id is not None:
        return None
    if guest.expires_at is not None and guest.expires_at <= now:
        return None

    participants = list(await db.scalars(select(LobbyParticipant).where(LobbyParticipant.guest_id == guest.id)))
    lobby_ids = sorted({participant.lobby_id for participant in participants}, key=str)
    for lobby_id in lobby_ids:
        lobby = await db.scalar(
            select(Lobby).where(Lobby.id == lobby_id).with_for_update().execution_options(populate_existing=True)
        )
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
        after = engine.reconcile(await lobby_store.load_game(db, lobby, remaining))
        await lobby_store.save_game(
            db,
            lobby,
            remaining,
            before,
            after,
            "guest_claim",
            force=True,
            policy=LobbyEventPolicy.QUEUE,
        )

    guest.claimed_by_user_id = user.id
    guest.expires_at = now
    if commit:
        await db.commit()
        await flush_pending_events(db)
    else:
        await db.flush()
    return guest
