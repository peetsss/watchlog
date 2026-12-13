import asyncio
from collections import OrderedDict
from uuid import UUID
from weakref import WeakValueDictionary

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.schemas.lobby import LobbyState
from app.services.identity import Viewer
from app.services.lobby_projection import LobbySnapshot
from app.services.lobby_store import get_lobby
from app.services.viewer_session import viewer_region

SNAPSHOT_LIMIT = 64


class LobbyBroadcast:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._settings = settings
        self._snapshots: OrderedDict[tuple[UUID, str], LobbySnapshot] = OrderedDict()
        self._locks: WeakValueDictionary[tuple[UUID, str], asyncio.Lock] = WeakValueDictionary()

    async def state(
        self,
        lobby_id: UUID,
        viewer: Viewer,
        *,
        version: int | None = None,
    ) -> LobbyState:
        region = viewer_region(viewer, self._settings)
        key = (lobby_id, region)
        if version is not None:
            cached = self._snapshots.get(key)
            if cached is not None and cached.lobby.version >= version:
                return cached.state(viewer)
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[key] = lock
        async with lock:
            if version is not None:
                cached = self._snapshots.get(key)
                if cached is not None and cached.lobby.version >= version:
                    return cached.state(viewer)
            async with self._sessionmaker() as session:
                snapshot = await LobbySnapshot.load(
                    session,
                    await get_lobby(session, lobby_id),
                    include_ideas=True,
                    watch_region=region,
                    watch_ttl_seconds=self._settings.watch_provider_ttl_seconds,
                )
            self._remember(key, snapshot)
            return snapshot.state(viewer)

    def _remember(self, key: tuple[UUID, str], snapshot: LobbySnapshot) -> None:
        self._snapshots[key] = snapshot
        self._snapshots.move_to_end(key)
        while len(self._snapshots) > SNAPSHOT_LIMIT:
            self._snapshots.popitem(last=False)
