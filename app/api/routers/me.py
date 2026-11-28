from fastapi import APIRouter

from app.api.deps import CurrentUser
from app.core.db import SessionDep
from app.schemas.auth import MeEnvelope
from app.services.viewer import viewer_for, viewer_stats

router = APIRouter(prefix="/api", tags=["auth"])


@router.get("/me", response_model=MeEnvelope)
async def me(user: CurrentUser, db: SessionDep) -> MeEnvelope:
    return MeEnvelope(
        viewer=viewer_for(user),
        stats=await viewer_stats(db, user.id),
        email=user.email,
    )
