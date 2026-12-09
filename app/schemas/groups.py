from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.lobby import JoinPreview


class GroupMember(BaseModel):
    id: int
    username: str
    initials: str
    color: str
    role: Literal["admin", "member"]


class GroupSummary(BaseModel):
    id: UUID
    name: str
    description: str | None
    member_count: int
    film_count: int
    members: list[GroupMember]
    active_lobby: JoinPreview | None = None


class GroupPreview(BaseModel):
    id: UUID
    name: str
    description: str | None
    member_count: int
    film_count: int
    is_member: bool


class GroupDetail(GroupSummary):
    created_at: datetime


class MovieSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tmdb_id: int | None
    title: str
    media_type: Literal["movie", "series"]
    release_date: date | None
    runtime: int | None
    genres: str | None
    director: str | None
    description: str | None
    poster_path: str | None
    backdrop_path: str | None


class GroupCard(GroupDetail):
    posters: list[MovieSummary]
    last_watched: MovieSummary | None


class GroupList(BaseModel):
    groups: list[GroupCard]


class GroupRef(BaseModel):
    id: UUID
    name: str
    status: Literal["up_next", "watched"]


class PersonRef(BaseModel):
    id: int
    username: str
    initials: str
    color: str


class GroupFilm(BaseModel):
    id: int
    movie: MovieSummary
    status: Literal["up_next", "watched"]
    added_at: datetime
    added_by: PersonRef | None
    club_score: float | None
    score_count: int
    your_score: float | None
    also_in_groups: list[GroupRef] = Field(default_factory=list)


class GroupFilmList(BaseModel):
    films: list[GroupFilm]


class MemberScore(BaseModel):
    user_id: int
    username: str
    initials: str
    color: str
    score: float


class GroupFilmScores(BaseModel):
    film_id: int
    scores: list[MemberScore]


class MemberScoreStats(BaseModel):
    user_id: int
    username: str
    score_count: int
    average_score: float | None


class GroupStats(BaseModel):
    film_count: int
    watched_count: int
    up_next_count: int
    member_count: int
    average_score: float | None
    member_scores: list[MemberScoreStats]


class CreateGroupRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=2000)


class AddFilmRequest(BaseModel):
    tmdb_id: int = Field(gt=0)
    media_type: Literal["movie", "series"] = "movie"


class ScoreRequest(BaseModel):
    score: float = Field(ge=1, le=10)


class FilmStatusRequest(BaseModel):
    status: Literal["up_next", "watched"]


class InviteLinkResponse(BaseModel):
    invite_link: str
