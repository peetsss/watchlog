from sqlalchemy.ext.asyncio import AsyncSession

from app.services.lobby_unit import LobbyUnit


class SessionUnit(LobbyUnit):
    def __init__(self, db: AsyncSession) -> None:
        super().__init__(db, publisher=None)
