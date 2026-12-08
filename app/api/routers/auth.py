import logging
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    CurrentUser,
    LobbyHubDep,
    SessionDataDep,
    SessionStoreDep,
    SessionUnitDep,
    SettingsDep,
)
from app.core.config import Settings
from app.core.db import SessionDep
from app.core.errors import AppError, error_payload
from app.core.rate_limit import rate_limit
from app.core.sessions import (
    SessionStore,
    clear_auth_cookies,
    new_session,
    set_auth_cookies,
    set_csrf_cookie,
    set_session_cookie,
)
from app.models.guest import Guest
from app.models.user import User
from app.schemas.auth import (
    ChangeEmailRequest,
    ChangePasswordRequest,
    CSRFResponse,
    EmailRequest,
    GuestCreateRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    SessionEnvelope,
    VerifyEmailRequest,
    ViewerEnvelope,
)
from app.services import account as account_service
from app.services.auth import authenticate, create_user, ensure_session, rotate_session, start_member_session
from app.services.guest import claim_guest_for_session, create_guest
from app.services.lobby_unit import LobbyUnit
from app.services.session_service import SessionService
from app.services.viewer import session_viewer_for, session_viewer_for_guest, viewer_for, viewer_stats
from app.services.viewer_session import guest_is_active, resolve_guest, resolve_member

router = APIRouter(prefix="/api/auth", tags=["auth"])

logger = logging.getLogger(__name__)


def _guest_id_from_request(request: Request) -> UUID | None:
    session = getattr(request.state, "session", None)
    if session is None or session.kind != "guest":
        return None
    return session.guest_id


async def _revoke_after_password_change(
    store: SessionStore,
    settings: Settings,
    user_id: int,
) -> Response | None:
    try:
        await SessionService(store, settings).revoke_user(user_id)
    except Exception:
        logger.exception("Failed to revoke sessions for user %s", user_id)
        failed = JSONResponse(
            error_payload(
                "session_revocation_failed",
                "The password changed, but other sessions could not be revoked.",
            ),
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
        clear_auth_cookies(failed, settings)
        return failed
    return None


async def _member_session(db: AsyncSession, user: User) -> SessionEnvelope:
    return SessionEnvelope(
        mode="member",
        viewer=session_viewer_for(user),
        stats=await viewer_stats(db, user.id),
        email=user.email,
    )


def _guest_session(guest: Guest) -> SessionEnvelope:
    return SessionEnvelope(
        mode="guest",
        viewer=session_viewer_for_guest(guest),
        stats=None,
        email=None,
    )


async def _claim_request_guest(
    db: AsyncSession,
    unit: LobbyUnit,
    request: Request,
    user: User,
) -> None:
    guest_id = _guest_id_from_request(request)
    if guest_id is None:
        return
    _, outcomes = await claim_guest_for_session(db, guest_id, user)
    for outcome in outcomes:
        unit.record(outcome)


async def _finish_member_sign_in(
    request: Request,
    response: Response,
    settings: Settings,
    store: SessionStore,
    user: User,
    *,
    session_epoch: int,
) -> ViewerEnvelope:
    session_id, data = await start_member_session(
        request,
        store,
        settings,
        user,
        session_epoch=session_epoch,
    )
    set_auth_cookies(response, session_id, data, settings)
    return ViewerEnvelope(viewer=viewer_for(user))


@router.get(
    "/csrf",
    response_model=CSRFResponse,
    dependencies=[Depends(rate_limit("auth.csrf", 60, 60, scope="ip"))],
)
async def csrf(
    request: Request,
    response: Response,
    settings: SettingsDep,
    store: SessionStoreDep,
) -> CSRFResponse:
    session_id, data = await ensure_session(request, store, settings)
    set_session_cookie(response, session_id, data, settings)
    set_csrf_cookie(response, data, settings)
    response.headers["Cache-Control"] = "no-store"
    return CSRFResponse(csrf_token=data.csrf)


@router.get("/session", response_model=SessionEnvelope)
async def session(
    request: Request,
    data: SessionDataDep,
    response: Response,
    db: SessionDep,
    settings: SettingsDep,
    store: SessionStoreDep,
) -> SessionEnvelope:
    response.headers["Cache-Control"] = "no-store"
    user = await resolve_member(db, data)
    if user is not None:
        return await _member_session(db, user)
    guest = await resolve_guest(db, data, settings, touch=False)
    if guest is not None:
        return _guest_session(guest)
    if data is not None:
        session_id = getattr(request.state, "session_id", None)
        if session_id is not None:
            await store.delete(session_id)
        clear_auth_cookies(response, settings)
    return SessionEnvelope(mode="anonymous", viewer=None, stats=None, email=None)


@router.post(
    "/guest",
    response_model=SessionEnvelope,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("auth.guest", 10, 3600, scope="ip"))],
)
async def guest(
    payload: GuestCreateRequest,
    request: Request,
    response: Response,
    unit: SessionUnitDep,
    settings: SettingsDep,
    store: SessionStoreDep,
) -> SessionEnvelope:
    current = getattr(request.state, "session", None)
    if current is not None and current.kind == "member":
        raise AppError("You are already signed in.", code="already_member", status_code=409)
    if current is not None and current.kind == "guest" and current.guest_id is not None:
        existing = await unit.db.get(Guest, current.guest_id)
        if guest_is_active(existing):
            return _guest_session(existing)

    async with unit.transaction():
        created = await create_guest(unit.db, payload.display_name, settings.guest_session_ttl_seconds)
    session_id, data = await rotate_session(
        request,
        store,
        settings,
        new_session("guest", guest_id=created.id),
    )
    set_auth_cookies(response, session_id, data, settings)
    return _guest_session(created)


@router.post(
    "/register",
    response_model=ViewerEnvelope,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("auth.register", 5, 3600, scope="ip"))],
)
async def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: SessionDep,
    settings: SettingsDep,
    store: SessionStoreDep,
    hub: LobbyHubDep,
) -> ViewerEnvelope:
    unit = LobbyUnit(db, hub.publish)
    async with unit.transaction():
        user = await create_user(db, payload.username, str(payload.email), payload.password)
        await account_service.queue_verification_email(db, settings, user)
        await _claim_request_guest(db, unit, request, user)
    return await _finish_member_sign_in(
        request,
        response,
        settings,
        store,
        user,
        session_epoch=user.session_epoch,
    )


@router.post(
    "/login",
    response_model=ViewerEnvelope,
    dependencies=[Depends(rate_limit("auth.login", 10, 900, scope="ip"))],
)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: SessionDep,
    settings: SettingsDep,
    store: SessionStoreDep,
    hub: LobbyHubDep,
) -> ViewerEnvelope:
    guest_id = _guest_id_from_request(request)
    authenticated = await authenticate(db, payload.identifier, payload.password)
    if authenticated is None:
        raise AppError("Invalid username or password.", code="invalid_credentials", status_code=401)
    user, session_epoch = authenticated
    if guest_id is not None:
        unit = LobbyUnit(db, hub.publish)
        async with unit.transaction():
            await _claim_request_guest(db, unit, request, user)
    return await _finish_member_sign_in(
        request,
        response,
        settings,
        store,
        user,
        session_epoch=session_epoch,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    response: Response,
    settings: SettingsDep,
    store: SessionStoreDep,
) -> None:
    session_id = getattr(request.state, "session_id", None)
    if session_id is not None:
        await store.delete(session_id)
    clear_auth_cookies(response, settings)


@router.post(
    "/verify-email",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(rate_limit("auth.verify_email", 20, 3600, scope="ip"))],
)
async def verify_email(payload: VerifyEmailRequest, unit: SessionUnitDep) -> Response:
    async with unit.transaction():
        await account_service.verify_email(unit.db, payload.token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/resend-verification",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(rate_limit("auth.resend", 3, 3600, scope="ip"))],
)
async def resend_verification(
    payload: EmailRequest,
    unit: SessionUnitDep,
    settings: SettingsDep,
) -> Response:
    async with unit.transaction():
        await account_service.resend_verification(unit.db, settings, str(payload.email))
    return Response(status_code=status.HTTP_202_ACCEPTED)


@router.post(
    "/forgot-password",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(rate_limit("auth.forgot", 3, 3600, scope="ip"))],
)
async def forgot_password(
    payload: EmailRequest,
    unit: SessionUnitDep,
    settings: SettingsDep,
) -> Response:
    async with unit.transaction():
        await account_service.request_password_reset(unit.db, settings, str(payload.email))
    return Response(status_code=status.HTTP_202_ACCEPTED)


@router.post(
    "/reset-password",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(rate_limit("auth.reset", 10, 3600, scope="ip"))],
)
async def reset_password(
    payload: ResetPasswordRequest,
    response: Response,
    unit: SessionUnitDep,
    settings: SettingsDep,
    store: SessionStoreDep,
) -> Response:
    async with unit.transaction():
        user = await account_service.reset_password(unit.db, payload.token, payload.new_password)
    failed = await _revoke_after_password_change(store, settings, user.id)
    if failed is not None:
        return failed
    clear_auth_cookies(response, settings)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post(
    "/change-password",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(rate_limit("auth.change_password", 5, 3600, scope="viewer"))],
)
async def change_password(
    payload: ChangePasswordRequest,
    response: Response,
    user: CurrentUser,
    unit: SessionUnitDep,
    settings: SettingsDep,
    store: SessionStoreDep,
) -> Response:
    async with unit.transaction():
        await account_service.change_password(unit.db, user, payload.current_password, payload.new_password)
    failed = await _revoke_after_password_change(store, settings, user.id)
    if failed is not None:
        return failed
    clear_auth_cookies(response, settings)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post(
    "/change-email",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(rate_limit("auth.change_email", 5, 3600, scope="viewer"))],
)
async def change_email(
    payload: ChangeEmailRequest,
    user: CurrentUser,
    unit: SessionUnitDep,
    settings: SettingsDep,
) -> Response:
    async with unit.transaction():
        await account_service.change_email(unit.db, settings, user, str(payload.new_email), payload.password)
    return Response(status_code=status.HTTP_202_ACCEPTED)
