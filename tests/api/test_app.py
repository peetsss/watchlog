from uuid import UUID

from asgi_lifespan import LifespanManager

from app.core.config import Settings
from app.core.sessions import MemorySessionStore
from app.main import create_app
from app.realtime.hub import MemoryLobbyHub


async def test_create_app_stores_the_injected_prefetch(test_database: Settings) -> None:
    def recorder(_lobby_id: UUID) -> None:
        return None

    app = create_app(
        test_database,
        session_store=MemorySessionStore(),
        hub=MemoryLobbyHub(),
        prefetch_finalists=recorder,
    )

    async with LifespanManager(app):
        assert app.state.prefetch_finalists is recorder
