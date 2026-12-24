from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, StrictBool

from app.schemas.movies import MovieSummary
from app.schemas.watch import WatchAvailability


class PlayerRef(BaseModel):
    id: str
    name: str
    initials: str
    color: str
    is_host: bool
    is_guest: bool
    is_ready: bool


class BallotEntry(BaseModel):
    participant_id: str
    name: str
    choice: str


class VoteTally(BaseModel):
    interested: int
    watched: int
    not_interested: int
    total: int


class FinalistRef(BaseModel):
    movie: MovieSummary
    pick_count: int | None
    viewer_picked: bool
    watch: WatchAvailability | None = None


class WinnerRef(BaseModel):
    movie: MovieSummary
    pick_count: int
    watch: WatchAvailability | None = None


class LobbyIdeaIn(BaseModel):
    kind: str
    value: str


class LobbyIdeaRef(BaseModel):
    kind: Literal["genre", "decade", "title"]
    value: str
    normalized: str


class WordCloudEntry(BaseModel):
    kind: Literal["genre", "decade", "title"]
    label: str
    normalized: str
    count: int


class LobbyIdeasRequest(BaseModel):
    ideas: list[LobbyIdeaIn] = Field(default_factory=list)


class IdeaVocabulary(BaseModel):
    genres: list[str]
    decades: list[str]


class Capabilities(BaseModel):
    can_start: bool
    can_unready: bool
    can_advance: bool
    can_next_round: bool
    can_finalize: bool
    can_end: bool
    can_leave: bool
    can_restart: bool
    can_change_taste: bool


class LobbyState(BaseModel):
    uuid: UUID
    type: str
    status: str
    version: int
    host_id: str | None
    group_uuid: UUID | None
    group_name: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    viewer_id: str
    viewer_is_host: bool
    viewer_ready: bool
    players: list[PlayerRef]
    player_count: int
    ready_count: int
    pool_strategy: Literal["random", "taste", "popular"]
    use_group_taste: bool
    use_member_taste: bool
    viewer_ideas: list[LobbyIdeaRef]
    word_cloud: list[WordCloudEntry]
    idea_count: int
    pool_size: int
    pool_index: int
    round_number: int
    remaining_count: int
    current_movie: MovieSummary | None
    submitted_count: int
    viewer_vote: str | None
    revealed: bool
    shortlisted: bool
    vote_tally: VoteTally | None
    ballot: list[BallotEntry]
    finalists: list[FinalistRef]
    picks_revealed: bool
    viewer_picks: list[int]
    winners: list[WinnerRef]
    capabilities: Capabilities


class LobbyStateEnvelope(BaseModel):
    lobby: LobbyState
    previous_uuid: UUID | None = None


class LobbyActionRequest(BaseModel):
    movie_id: int | None = None
    movie_ids: list[int] | None = None
    choice: str | None = None
    use_group_taste: StrictBool | None = None
    use_member_taste: StrictBool | None = None


class JoinPreview(BaseModel):
    uuid: UUID
    type: Literal["group", "open"]
    status: str
    group_uuid: UUID | None
    group_name: str | None
    host_username: str | None
    player_count: int
    can_join: bool
    is_participant: bool
    is_group_member: bool = False


class JoinPreviewEnvelope(BaseModel):
    preview: JoinPreview


class LobbySummary(BaseModel):
    uuid: UUID
    type: Literal["group", "open"]
    status: str
    group_uuid: UUID | None
    group_name: str | None
    host_username: str | None
    player_count: int
    current_movie_title: str | None
    created_at: datetime


class ActiveEnvelope(BaseModel):
    active: LobbySummary | None


class LobbyTasteFlagsRequest(BaseModel):
    use_group_taste: StrictBool | None = None
    use_member_taste: StrictBool | None = None


class CreateLobbyRequest(LobbyTasteFlagsRequest):
    group_uuid: str | None = None
