from fastapi import APIRouter, Depends, Response

from app.api.deps import CurrentUser
from app.core.db import SessionDep
from app.core.rate_limit import rate_limit
from app.schemas.auth import AccountEnvelope, AccountExport
from app.services.account_export import build_export

router = APIRouter(prefix="/api/account", tags=["account"])


@router.get("", response_model=AccountEnvelope)
async def get_account(user: CurrentUser) -> AccountEnvelope:
    return AccountEnvelope(
        username=user.username,
        email=user.email,
        email_verified=user.email_verified_at is not None,
        pending_email=user.pending_email,
        region=user.region,
    )


@router.get(
    "/export",
    response_model=AccountExport,
    dependencies=[Depends(rate_limit("account.export", 5, 3600, scope="viewer"))],
)
async def export_account(user: CurrentUser, db: SessionDep, response: Response) -> AccountExport:
    export = await build_export(db, user)
    response.headers["Content-Disposition"] = 'attachment; filename="watchlog-export.json"'
    response.headers["Cache-Control"] = "no-store"
    return export
