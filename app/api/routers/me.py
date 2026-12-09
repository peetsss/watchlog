from fastapi import APIRouter

from app.api.deps import CurrentUser
from app.core.db import SessionDep
from app.schemas.auth import SessionEnvelope
from app.services.viewer import session_envelope

router = APIRouter(prefix="/api", tags=["auth"])


@router.get("/me", response_model=SessionEnvelope)
async def me(user: CurrentUser, db: SessionDep) -> SessionEnvelope:
    return await session_envelope(db, user)
