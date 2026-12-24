from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.movies import MovieSummary

PersonalStatus = Literal["want_to_watch", "seen", "watched"]


class PersonalEntryWrite(BaseModel):
    status: PersonalStatus
    score: float | None = Field(default=None, ge=1, le=10)

    @model_validator(mode="after")
    def validate_score(self) -> Self:
        if self.status == "watched" and self.score is None:
            raise ValueError("Watched entries require a score between 1 and 10.")
        if self.status != "watched" and self.score is not None:
            raise ValueError("Only watched entries can have a score.")
        return self


class PersonalEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    movie: MovieSummary
    status: PersonalStatus
    score: float | None
    created_at: datetime
    updated_at: datetime


class PersonalEntryList(BaseModel):
    entries: list[PersonalEntry]
