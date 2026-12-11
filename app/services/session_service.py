from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from app.core.config import Settings
from app.core.sessions import SessionData, SessionKind, SessionStore, new_session, ttl_for


@dataclass(frozen=True)
class SessionRefresh:
    data: SessionData
    refreshed: bool


@dataclass(frozen=True)
class SessionRevocation:
    user_id: int


class SessionService:
    def __init__(self, store: SessionStore, settings: Settings) -> None:
        self._store = store
        self._settings = settings

    async def issue(
        self,
        kind: SessionKind,
        *,
        user_id: int | None = None,
        guest_id: UUID | None = None,
        session_epoch: int | None = None,
    ) -> tuple[str, SessionData]:
        data = new_session(
            kind,
            user_id=user_id,
            guest_id=guest_id,
            session_epoch=session_epoch,
        )
        return await self._store.create(data, ttl_for(kind, self._settings)), data

    async def load(self, session_id: str) -> SessionData | None:
        return await self._store.get(session_id)

    async def refresh(
        self,
        session_id: str,
        data: SessionData,
        *,
        now: datetime | None = None,
    ) -> SessionRefresh | None:
        ttl = ttl_for(data.kind, self._settings)
        moment = now or datetime.now(UTC)
        if (moment - data.last_seen).total_seconds() >= self._settings.session_touch_interval_seconds:
            refreshed = data.model_copy(update={"last_seen": moment})
            if not await self._store.refresh(session_id, refreshed, ttl):
                return None
            return SessionRefresh(refreshed, True)
        await self._store.touch(session_id, ttl)
        return SessionRefresh(data, False)

    async def rotate_or_create(self, old_session_id: str | None, data: SessionData) -> str:
        ttl = ttl_for(data.kind, self._settings)
        if old_session_id is not None:
            return await self._store.rotate(old_session_id, data, ttl)
        return await self._store.create(data, ttl)

    async def revoke_user(self, user_id: int) -> None:
        await self._store.revoke_user_sessions(user_id)


async def refresh_session(
    store: SessionStore,
    session_id: str,
    data: SessionData,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> SessionRefresh | None:
    return await SessionService(store, settings).refresh(session_id, data, now=now)
