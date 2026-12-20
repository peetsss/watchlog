import json
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import JSONResponse

from app.api.deps import (
    LobbyHubDep,
    LobbyViewer,
    OptionalLobbyViewer,
    PrefetchFinalistsDep,
    SettingsDep,
)
from app.core.db import SessionDep
from app.core.rate_limit import rate_limit
from app.domain.lobby.exceptions import InvalidActionError, LobbyNotFoundError, NotAMemberError
from app.models.group import Group
from app.schemas.lobby import (
    ActiveEnvelope,
    CreateLobbyRequest,
    IdeaVocabulary,
    JoinPreviewEnvelope,
    LobbyActionRequest,
    LobbyIdeasRequest,
    LobbyState,
    LobbyStateEnvelope,
)
from app.services import lobby_actions, lobby_ideas, lobby_intents, lobby_projection

router = APIRouter(prefix="/api/lobby", tags=["lobby"])


async def _json_body(request: Request) -> dict[str, object]:
    body = await request.body()
    if not body:
        return {}
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise InvalidActionError("Request body must be valid JSON.") from exc
    if not isinstance(payload, dict):
        raise InvalidActionError("Request body must be a JSON object.")
    return payload


def _state_response(state: LobbyState, status_code: int = 200, **extra: object) -> JSONResponse:
    response = JSONResponse(
        {"lobby": state.model_dump(mode="json"), **extra},
        status_code=status_code,
    )
    response.headers["ETag"] = f'"v{state.version}"'
    response.headers["Cache-Control"] = "private, no-cache"
    response.headers["Vary"] = "Cookie"
    return response


def _not_modified(version: int) -> Response:
    response = Response(status_code=status.HTTP_304_NOT_MODIFIED)
    response.headers["ETag"] = f'"v{version}"'
    response.headers["Cache-Control"] = "private, no-cache"
    response.headers["Vary"] = "Cookie"
    return response


@router.get(
    "/active/",
    response_model=ActiveEnvelope,
    dependencies=[Depends(rate_limit("lobby.active", 60, 60, scope="viewer"))],
)
async def active(viewer: LobbyViewer, db: SessionDep) -> ActiveEnvelope:
    summary = await lobby_projection.get_active_lobby_for_viewer(db, viewer)
    return ActiveEnvelope(active=summary)


@router.post(
    "/",
    response_model=LobbyStateEnvelope,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("lobby.create", 60, 3600, scope="viewer"))],
)
async def create(
    viewer: LobbyViewer,
    db: SessionDep,
    settings: SettingsDep,
    hub: LobbyHubDep,
    payload: CreateLobbyRequest | None = None,
) -> Response:
    group_uuid: UUID | None = None
    if payload is not None and payload.group_uuid is not None:
        try:
            group_uuid = UUID(payload.group_uuid)
        except ValueError as exc:
            raise InvalidActionError("group_uuid must be a valid UUID.") from exc
    group = None
    if group_uuid is not None:
        group = await db.get(Group, group_uuid)
        if group is None:
            raise LobbyNotFoundError(f"Group {group_uuid} not found.")
    lobby = await lobby_intents.create_lobby(
        db,
        viewer,
        settings,
        group=group,
        use_group_taste=payload.use_group_taste if payload is not None else None,
        use_member_taste=payload.use_member_taste if payload is not None else None,
        publisher=hub.publish,
    )
    return _state_response(lobby, status_code=status.HTTP_201_CREATED)


@router.get(
    "/ideas/vocabulary/",
    response_model=IdeaVocabulary,
    dependencies=[Depends(rate_limit("lobby.idea_vocabulary", 120, 60, scope="viewer"))],
)
async def idea_vocabulary(viewer: LobbyViewer, db: SessionDep) -> IdeaVocabulary:
    return await lobby_ideas.vocabulary(db)


@router.put(
    "/{lobby_uuid}/ideas/",
    response_model=LobbyStateEnvelope,
    dependencies=[Depends(rate_limit("lobby.ideas", 30, 60, scope="viewer"))],
)
async def replace_ideas(
    lobby_uuid: UUID,
    payload: LobbyIdeasRequest,
    viewer: LobbyViewer,
    db: SessionDep,
    settings: SettingsDep,
    hub: LobbyHubDep,
) -> Response:
    state = await lobby_intents.replace_ideas(db, hub.publish, lobby_uuid, viewer, payload, settings)
    return _state_response(state)


@router.get(
    "/{lobby_uuid}/preview/",
    response_model=JoinPreviewEnvelope,
    dependencies=[Depends(rate_limit("lobby.preview", 60, 60, scope="ip"))],
)
async def preview(lobby_uuid: UUID, viewer: OptionalLobbyViewer, db: SessionDep) -> JoinPreviewEnvelope:
    preview_data = await lobby_projection.get_join_preview(db, lobby_uuid, viewer)
    if not preview_data.is_participant and not preview_data.is_group_member and preview_data.type == "group":
        raise NotAMemberError("This room is private to its group.")
    return JoinPreviewEnvelope(preview=preview_data)


@router.post(
    "/{lobby_uuid}/join/",
    response_model=LobbyStateEnvelope,
    dependencies=[Depends(rate_limit("lobby.join", 60, 3600, scope="viewer"))],
)
async def join(
    lobby_uuid: UUID,
    viewer: LobbyViewer,
    db: SessionDep,
    settings: SettingsDep,
    hub: LobbyHubDep,
) -> Response:
    state = await lobby_intents.join_lobby(db, hub.publish, lobby_uuid, viewer, settings)
    return _state_response(state)


@router.get(
    "/{lobby_uuid}/",
    response_model=LobbyStateEnvelope,
    dependencies=[Depends(rate_limit("lobby.state", 120, 60, scope="viewer"))],
)
async def state(
    lobby_uuid: UUID,
    request: Request,
    viewer: LobbyViewer,
    db: SessionDep,
    settings: SettingsDep,
) -> Response:
    current = await lobby_projection.get_state(db, lobby_uuid, viewer, settings)
    etag = f'"v{current.version}"'
    if request.headers.get("if-none-match") == etag:
        return _not_modified(current.version)
    return _state_response(current)


@router.post(
    "/{lobby_uuid}/{action}/",
    response_model=LobbyStateEnvelope,
    dependencies=[Depends(rate_limit("lobby.action", 120, 60, scope="viewer"))],
    openapi_extra={
        "requestBody": {
            "required": False,
            "content": {"application/json": {"schema": LobbyActionRequest.model_json_schema()}},
        }
    },
)
async def action(
    lobby_uuid: UUID,
    action: str,
    request: Request,
    viewer: LobbyViewer,
    db: SessionDep,
    settings: SettingsDep,
    prefetch_finalists: PrefetchFinalistsDep,
    hub: LobbyHubDep,
) -> Response:
    action_name = lobby_actions.resolve_action(action)
    if action_name is None:
        raise InvalidActionError(f"Unknown lobby action: {action!r}")
    payload = await _json_body(request)
    outcome = await lobby_intents.execute_action(
        db,
        hub.publish,
        lobby_uuid,
        viewer,
        action_name,
        payload,
        settings,
        prefetch=prefetch_finalists,
    )
    if isinstance(outcome, lobby_intents.LeftOutcome):
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    if isinstance(outcome, lobby_intents.RestartedOutcome):
        return _state_response(
            outcome.state,
            status_code=status.HTTP_201_CREATED,
            previous_uuid=str(outcome.previous_lobby_id),
        )
    assert isinstance(outcome, lobby_intents.StateOutcome)
    return _state_response(outcome.state)
