from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, status

from app.api.deps import CurrentUser, SessionUnitDep, TMDBDep
from app.core.db import SessionDep
from app.core.rate_limit import rate_limit
from app.schemas.personal_list import PersonalEntry, PersonalEntryList, PersonalEntryWrite
from app.services import personal_list as personal_service

router = APIRouter(prefix="/api/me/list", tags=["personal-list"])
MediaType = Literal["movie", "series"]


@router.get("", response_model=PersonalEntryList)
async def list_personal_list(user: CurrentUser, db: SessionDep) -> PersonalEntryList:
    return await personal_service.list_personal_entries(db, user)


@router.put(
    "/by-tmdb/{media_type}/{tmdb_id}",
    response_model=PersonalEntry,
    dependencies=[Depends(rate_limit("personal_list.write", 60, 60, scope="viewer"))],
)
async def set_personal_entry_by_tmdb(
    media_type: Annotated[MediaType, Path()],
    tmdb_id: Annotated[int, Path(gt=0)],
    payload: PersonalEntryWrite,
    user: CurrentUser,
    unit: SessionUnitDep,
    tmdb: TMDBDep,
) -> PersonalEntry:
    async with unit.transaction():
        return await personal_service.set_personal_entry_by_tmdb(
            unit.db,
            user,
            media_type,
            tmdb_id,
            payload.status,
            payload.score,
            tmdb,
        )


@router.put(
    "/{movie_id}",
    response_model=PersonalEntry,
    dependencies=[Depends(rate_limit("personal_list.write", 60, 60, scope="viewer"))],
)
async def set_personal_entry(
    movie_id: Annotated[int, Path(ge=1)],
    payload: PersonalEntryWrite,
    user: CurrentUser,
    unit: SessionUnitDep,
) -> PersonalEntry:
    async with unit.transaction():
        return await personal_service.set_personal_entry(
            unit.db,
            user,
            movie_id,
            payload.status,
            payload.score,
        )


@router.delete(
    "/{movie_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(rate_limit("personal_list.write", 60, 60, scope="viewer"))],
)
async def delete_personal_entry(
    movie_id: Annotated[int, Path(ge=1)],
    user: CurrentUser,
    unit: SessionUnitDep,
) -> None:
    async with unit.transaction():
        await personal_service.delete_personal_entry(unit.db, user, movie_id)
