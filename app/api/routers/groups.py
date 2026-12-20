from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Request, status

from app.api.deps import (
    CurrentUser,
    GroupContextDep,
    LobbyHubDep,
    LobbyUnitDep,
    SessionUnitDep,
    SettingsDep,
    TMDBDep,
    VerifiedUser,
)
from app.core.db import SessionDep
from app.core.errors import AppError
from app.core.rate_limit import rate_limit
from app.schemas.groups import (
    AddFilmRequest,
    CreateGroupRequest,
    FilmStatusRequest,
    GroupDetail,
    GroupFilm,
    GroupFilmList,
    GroupFilmScores,
    GroupList,
    GroupPreview,
    InviteLinkResponse,
    ScoreRequest,
)
from app.schemas.lobby import LobbyStateEnvelope, LobbyTasteFlagsRequest
from app.services import groups as group_service
from app.services import invites as invite_service
from app.services import lobby_intents
from app.services.identity import Viewer
from app.services.recommendations import pool_options_from_settings

router = APIRouter(prefix="/api/groups", tags=["groups"])


@router.get("", response_model=GroupList)
async def list_groups(user: CurrentUser, db: SessionDep) -> GroupList:
    return await group_service.list_groups(db, user)


@router.post(
    "",
    response_model=GroupDetail,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("groups.create", 20, 3600, scope="viewer"))],
)
async def create_group(
    payload: CreateGroupRequest,
    user: VerifiedUser,
    unit: SessionUnitDep,
) -> GroupDetail:
    async with unit.transaction():
        return await group_service.create_group(unit.db, user, payload.name, payload.description)


@router.get("/{group_id}/preview", response_model=GroupPreview)
async def preview_group(group_id: UUID, user: CurrentUser, db: SessionDep) -> GroupPreview:
    return await group_service.get_group_preview(db, user, group_id)


@router.get("/{group_id}", response_model=GroupDetail)
async def get_group(group_id: UUID, context: GroupContextDep, db: SessionDep) -> GroupDetail:
    return await group_service.get_group_detail(db, context.group, context.user)


@router.post(
    "/{group_id}/lobbies",
    response_model=LobbyStateEnvelope,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("groups.lobby_create", 60, 3600, scope="viewer"))],
)
async def create_group_lobby(
    context: GroupContextDep,
    db: SessionDep,
    settings: SettingsDep,
    hub: LobbyHubDep,
    payload: LobbyTasteFlagsRequest | None = None,
) -> LobbyStateEnvelope:
    viewer = Viewer.for_user(context.user)
    state = await lobby_intents.create_lobby(
        db,
        viewer,
        settings,
        group=context.group,
        use_group_taste=payload.use_group_taste if payload is not None else None,
        use_member_taste=payload.use_member_taste if payload is not None else None,
        publisher=hub.publish,
    )
    return LobbyStateEnvelope(lobby=state)


@router.get("/{group_id}/watchlist", response_model=GroupFilmList)
async def get_watchlist(context: GroupContextDep, db: SessionDep) -> GroupFilmList:
    return await group_service.get_watchlist(db, context.group, context.user)


@router.post(
    "/{group_id}/films",
    response_model=GroupFilm,
    dependencies=[Depends(rate_limit("groups.add_film", 60, 3600, scope="viewer"))],
)
async def add_film(
    payload: AddFilmRequest,
    context: GroupContextDep,
    unit: SessionUnitDep,
    tmdb: TMDBDep,
) -> GroupFilm:
    async with unit.transaction():
        return await group_service.add_film(
            unit.db,
            context.user,
            context.group,
            payload.tmdb_id,
            payload.media_type,
            tmdb,
        )


@router.patch("/{group_id}/films/{film_id}", response_model=GroupFilm)
async def update_film_status(
    film_id: Annotated[int, Path(ge=1)],
    payload: FilmStatusRequest,
    context: GroupContextDep,
    unit: SessionUnitDep,
) -> GroupFilm:
    async with unit.transaction():
        return await group_service.set_film_status(unit.db, context.group, context.user, film_id, payload.status)


@router.put("/{group_id}/films/{film_id}/score", response_model=GroupFilm)
async def set_film_score(
    film_id: Annotated[int, Path(ge=1)],
    payload: ScoreRequest,
    context: GroupContextDep,
    unit: SessionUnitDep,
) -> GroupFilm:
    async with unit.transaction():
        return await group_service.set_score(unit.db, context.group, context.user, film_id, payload.score)


@router.get("/{group_id}/films/{film_id}/scores", response_model=GroupFilmScores)
async def get_film_scores(
    film_id: Annotated[int, Path(ge=1)],
    context: GroupContextDep,
    db: SessionDep,
) -> GroupFilmScores:
    return await group_service.get_film_scores(db, context.group, film_id)


@router.post(
    "/{group_id}/invite",
    response_model=InviteLinkResponse,
    dependencies=[Depends(rate_limit("groups.invite", 10, 3600, scope="viewer"))],
)
async def create_invite_link(
    request: Request,
    context: GroupContextDep,
    _user: VerifiedUser,
    unit: SessionUnitDep,
    settings: SettingsDep,
) -> InviteLinkResponse:
    async with unit.transaction():
        raw_token = await invite_service.create_invite(unit.db, context.group, context.user)
    base_url = (settings.public_url or str(request.base_url)).rstrip("/")
    return InviteLinkResponse(invite_link=f"{base_url}/join/group/{raw_token}")


@router.delete(
    "/{group_id}/invite",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(rate_limit("groups.invite_revoke", 10, 3600, scope="viewer"))],
)
async def revoke_invite_link(
    context: GroupContextDep,
    _user: VerifiedUser,
    unit: SessionUnitDep,
) -> None:
    async with unit.transaction():
        await invite_service.revoke_invites(unit.db, context.group)


@router.post(
    "/{group_id}/members",
    response_model=GroupDetail,
    dependencies=[Depends(rate_limit("groups.legacy_join", 20, 3600, scope="viewer"))],
)
async def join_group(
    group_id: UUID,
    user: VerifiedUser,
    unit: SessionUnitDep,
    settings: SettingsDep,
) -> GroupDetail:
    if not settings.legacy_group_join_enabled:
        raise AppError(
            "Group invites must use a current invite link.",
            code="legacy_join_disabled",
            status_code=403,
        )
    async with unit.transaction():
        return await group_service.join_group(
            unit.db,
            user,
            group_id,
            require_verified=settings.require_verified_email,
        )


@router.delete("/{group_id}/members/me", status_code=status.HTTP_204_NO_CONTENT)
async def leave_group(
    context: GroupContextDep,
    unit: LobbyUnitDep,
    settings: SettingsDep,
) -> None:
    async with unit.transaction():
        for event in await group_service.leave_group(
            unit.db,
            context.group,
            context.user,
            embedding_model=settings.embedding_model,
            embedding_model_digest=settings.embedding_model_digest,
            pool_options=pool_options_from_settings(settings),
        ):
            unit.record_event(event)
