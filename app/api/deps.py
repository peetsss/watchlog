from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.tmdb import TMDBClient
from app.core.config import Settings
from app.core.db import SessionDep
from app.core.errors import AppError
from app.core.sessions import SessionData, SessionStore
from app.models.group import Group
from app.models.user import User
from app.realtime.hub import LobbyHub
from app.services import group_access
from app.services.identity import Viewer
from app.services.lobby_events import bind_publisher
from app.services.lobby_unit import LobbyUnit
from app.services.session_unit import SessionUnit
from app.services.viewer_session import resolve_member, resolve_viewer


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_session_store(request: Request) -> SessionStore:
    return request.app.state.session_store


def get_session_data(request: Request) -> SessionData | None:
    return getattr(request.state, "session", None)


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
SessionStoreDep = Annotated[SessionStore, Depends(get_session_store)]
SessionDataDep = Annotated[SessionData | None, Depends(get_session_data)]


def get_lobby_hub(request: Request) -> LobbyHub:
    return request.app.state.hub


LobbyHubDep = Annotated[LobbyHub, Depends(get_lobby_hub)]


async def get_lobby_session(
    db: SessionDep,
    hub: LobbyHubDep,
) -> AsyncSession:
    bind_publisher(db, hub.publish)
    return db


LobbySessionDep = Annotated[AsyncSession, Depends(get_lobby_session)]


async def get_session_unit(db: SessionDep) -> SessionUnit:
    return SessionUnit(db)


SessionUnitDep = Annotated[SessionUnit, Depends(get_session_unit)]


def get_lobby_unit(db: LobbySessionDep) -> LobbyUnit:
    return LobbyUnit(db)


LobbyUnitDep = Annotated[LobbyUnit, Depends(get_lobby_unit)]


def get_prefetch_finalists(request: Request) -> Callable[[UUID], None]:
    return request.app.state.prefetch_finalists


PrefetchFinalistsDep = Annotated[Callable[[UUID], None], Depends(get_prefetch_finalists)]


async def get_tmdb_client(settings: SettingsDep) -> AsyncIterator[TMDBClient]:
    async with TMDBClient(
        api_key=settings.tmdb_api_key.get_secret_value(),
        access_token=settings.tmdb_access_token.get_secret_value(),
    ) as client:
        yield client


TMDBDep = Annotated[TMDBClient, Depends(get_tmdb_client)]


async def _revoke_invalid_session(
    request: Request,
    data: SessionData | None,
    store: SessionStore,
    *,
    allow_guest: bool = False,
) -> None:
    allowed_kinds = {"member", "guest"} if allow_guest else {"member"}
    if data is None or data.kind not in allowed_kinds:
        return
    request.state.session_revoked = True
    session_id = getattr(request.state, "session_id", None)
    if session_id is not None:
        await store.delete(session_id)


async def get_current_user(
    request: Request,
    data: SessionDataDep,
    db: SessionDep,
    store: SessionStoreDep,
) -> User:
    user = await resolve_member(db, data)
    if user is None:
        await _revoke_invalid_session(request, data, store)
        raise AppError("Authentication is required.", code="unauthorized", status_code=401)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def get_verified_user(user: CurrentUser, settings: SettingsDep) -> User:
    if settings.require_verified_email and user.email_verified_at is None:
        raise AppError(
            "Verify your email before creating, inviting or joining a group.",
            code="email_unverified",
            status_code=403,
        )
    return user


VerifiedUser = Annotated[User, Depends(get_verified_user)]


async def get_lobby_viewer(
    request: Request,
    data: SessionDataDep,
    db: SessionDep,
    settings: SettingsDep,
    store: SessionStoreDep,
) -> Viewer:
    viewer = await resolve_viewer(db, data, settings, sessionmaker=request.app.state.sessionmaker)
    if viewer is None:
        await _revoke_invalid_session(request, data, store, allow_guest=True)
        raise AppError("Authentication is required.", code="unauthorized", status_code=401)
    return viewer


LobbyViewer = Annotated[Viewer, Depends(get_lobby_viewer)]


async def get_optional_lobby_viewer(
    request: Request,
    data: SessionDataDep,
    db: SessionDep,
    settings: SettingsDep,
    store: SessionStoreDep,
) -> Viewer | None:
    viewer = await resolve_viewer(db, data, settings, sessionmaker=request.app.state.sessionmaker)
    if viewer is None:
        await _revoke_invalid_session(request, data, store, allow_guest=True)
    return viewer


OptionalLobbyViewer = Annotated[Viewer | None, Depends(get_optional_lobby_viewer)]


@dataclass(frozen=True)
class GroupContext:
    access: group_access.Access

    @property
    def group(self) -> Group:
        return self.access.group

    @property
    def user(self) -> User:
        return self.access.user


async def get_group_context(
    group_id: UUID,
    user: CurrentUser,
    db: SessionDep,
) -> GroupContext:
    access = await group_access.require(db, group_id, user)
    return GroupContext(access=access)


GroupContextDep = Annotated[GroupContext, Depends(get_group_context)]
