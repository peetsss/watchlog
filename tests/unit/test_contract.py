import json
from pathlib import Path

from app.core.errors import ErrorBody, ErrorEnvelope
from app.schemas.auth import (
    AccountExport,
    AccountExportGroup,
    AccountExportGroupComment,
    AccountExportPersonalEntry,
    CSRFResponse,
    LoginRequest,
    RegisterRequest,
    SessionEnvelope,
    SessionViewer,
)
from app.schemas.groups import (
    AddFilmRequest,
    CreateGroupRequest,
    FilmStatusRequest,
    GroupDetail,
    GroupFilm,
    GroupFilmList,
    GroupFilmScores,
    GroupList,
    GroupMember,
    GroupPreview,
    MemberScore,
    MovieSummary,
    ScoreRequest,
)
from app.schemas.home import HomeCrews, HomeFeaturedGroup, HomeLogEntry, HomeResponse
from app.schemas.lobby import (
    ActiveEnvelope,
    BallotEntry,
    Capabilities,
    CreateLobbyRequest,
    FinalistRef,
    IdeaVocabulary,
    JoinPreview,
    JoinPreviewEnvelope,
    LobbyActionRequest,
    LobbyIdeaIn,
    LobbyIdeaRef,
    LobbyIdeasRequest,
    LobbyState,
    LobbyStateEnvelope,
    LobbySummary,
    PlayerRef,
    VoteTally,
    WinnerRef,
    WordCloudEntry,
)
from app.schemas.movies import MovieDetail, MovieSearchEnvelope, MovieSearchResult, SearchInteractionIn
from app.schemas.personal_list import PersonalEntry, PersonalEntryList, PersonalEntryWrite

EXPECTED_PATHS = {
    "/",
    "/api/account",
    "/api/account/export",
    "/api/auth/change-email",
    "/api/auth/change-password",
    "/api/auth/csrf",
    "/api/auth/forgot-password",
    "/api/auth/guest",
    "/api/auth/login",
    "/api/auth/logout",
    "/api/auth/register",
    "/api/auth/resend-verification",
    "/api/auth/reset-password",
    "/api/auth/session",
    "/api/auth/verify-email",
    "/api/groups",
    "/api/groups/{group_id}",
    "/api/groups/{group_id}/films",
    "/api/groups/{group_id}/films/{film_id}",
    "/api/groups/{group_id}/films/{film_id}/score",
    "/api/groups/{group_id}/films/{film_id}/scores",
    "/api/groups/{group_id}/invite",
    "/api/groups/{group_id}/lobbies",
    "/api/groups/{group_id}/members",
    "/api/groups/{group_id}/members/me",
    "/api/groups/{group_id}/preview",
    "/api/groups/{group_id}/watchlist",
    "/api/group-invites/{token}",
    "/api/group-invites/{token}/join",
    "/api/home",
    "/api/lobby/",
    "/api/lobby/active/",
    "/api/lobby/ideas/vocabulary/",
    "/api/lobby/{lobby_uuid}/",
    "/api/lobby/{lobby_uuid}/ideas/",
    "/api/lobby/{lobby_uuid}/join/",
    "/api/lobby/{lobby_uuid}/preview/",
    "/api/lobby/{lobby_uuid}/{action}/",
    "/api/me",
    "/api/me/list",
    "/api/me/list/{movie_id}",
    "/api/me/list/by-tmdb/{media_type}/{tmdb_id}",
    "/api/movies/search",
    "/api/movies/search/events",
    "/api/movies/{movie_id}",
}


def _fields(model: type) -> set[str]:
    return set(model.model_fields)


ROOT = Path(__file__).resolve().parents[2]


def test_documented_paths_are_frozen() -> None:
    from app.main import app

    assert set(app.openapi()["paths"]) == EXPECTED_PATHS


def test_openapi_snapshot_matches_the_app() -> None:
    from app.main import app

    snapshot = json.loads((ROOT / "docs/openapi.json").read_text(encoding="utf-8"))

    assert snapshot == app.openapi()


def test_openapi_carries_no_external_score_fields() -> None:
    from app.main import app

    document = json.dumps(app.openapi()).lower()

    for forbidden in ("external_score", "external_synced", "mdblist"):
        assert forbidden not in document


def test_openapi_has_no_session_stats() -> None:
    from app.main import app

    schemas = app.openapi()["components"]["schemas"]

    assert "ViewerStats" not in schemas
    assert set(schemas["SessionEnvelope"]["properties"]) == {"mode", "viewer", "email"}


def test_auth_contract_fields() -> None:
    assert _fields(SessionViewer) == {
        "mode",
        "id",
        "name",
        "initials",
        "color",
        "is_guest",
        "email_verified",
    }
    assert _fields(SessionEnvelope) == {"mode", "viewer", "email"}
    assert _fields(AccountExport) == {
        "exported_at",
        "profile",
        "groups",
        "personal_entries",
        "group_comments",
    }
    assert _fields(CSRFResponse) == {"csrf_token"}
    assert CSRFResponse.model_fields["csrf_token"].serialization_alias == "csrfToken"
    assert _fields(RegisterRequest) == {"username", "email", "password"}
    assert _fields(LoginRequest) == {"identifier", "password"}


def test_account_export_group_has_no_role() -> None:
    assert _fields(AccountExportGroup) == {"id", "name", "joined_at"}


def test_account_export_personal_and_comment_fields() -> None:
    assert _fields(AccountExportPersonalEntry) == {
        "movie_id",
        "movie_title",
        "status",
        "score",
        "created_at",
        "updated_at",
    }
    assert _fields(AccountExportGroupComment) == {
        "group_id",
        "group_name",
        "film_id",
        "movie_title",
        "comment",
        "contains_spoilers",
        "created_at",
        "updated_at",
    }


def test_group_contract_fields() -> None:
    assert _fields(GroupMember) == {"id", "username", "initials", "color"}
    assert _fields(GroupDetail) == {
        "id",
        "name",
        "description",
        "member_count",
        "film_count",
        "members",
        "active_lobby",
        "created_at",
    }
    assert _fields(GroupList) == {"groups"}
    assert _fields(GroupPreview) == {
        "id",
        "name",
        "description",
        "member_count",
        "film_count",
        "is_member",
    }
    assert _fields(MovieSummary) == {
        "id",
        "tmdb_id",
        "title",
        "media_type",
        "release_date",
        "runtime",
        "genres",
        "director",
        "description",
        "poster_path",
        "backdrop_path",
    }
    assert _fields(GroupFilm) == {
        "id",
        "movie",
        "status",
        "source",
        "added_at",
        "added_by",
        "club_score",
        "score_count",
        "your_score",
        "also_in_groups",
    }
    assert _fields(GroupFilmScores) == {"film_id", "scores"}
    assert _fields(MemberScore) == {"user_id", "username", "initials", "color", "score"}
    assert _fields(GroupFilmList) == {"films", "average_score"}
    assert _fields(CreateGroupRequest) == {"name", "description"}
    assert _fields(AddFilmRequest) == {"tmdb_id", "media_type"}
    assert _fields(ScoreRequest) == {"score"}
    assert _fields(FilmStatusRequest) == {"status"}


def test_home_contract_fields() -> None:
    assert _fields(HomeCrews) == {"count", "film_count", "watched_count"}
    assert _fields(HomeLogEntry) == {
        "film_id",
        "group_id",
        "group_name",
        "movie",
        "watched_at",
        "club_score",
        "score_count",
    }
    assert _fields(HomeFeaturedGroup) == {
        "id",
        "name",
        "description",
        "member_count",
        "film_count",
        "members",
        "active_lobby",
        "up_next_count",
        "up_next",
        "last_watched",
    }
    assert _fields(HomeResponse) == {
        "active_lobby",
        "crews",
        "featured_group",
        "log",
    }


def test_lobby_contract_fields() -> None:
    assert _fields(PlayerRef) == {"id", "name", "initials", "color", "is_host", "is_guest", "is_ready"}
    assert _fields(BallotEntry) == {"participant_id", "name", "choice"}
    assert _fields(VoteTally) == {"interested", "watched", "not_interested", "total"}
    assert _fields(LobbyIdeaIn) == {"kind", "value"}
    assert _fields(LobbyIdeaRef) == {"kind", "value", "normalized"}
    assert _fields(WordCloudEntry) == {"kind", "label", "normalized", "count"}
    assert _fields(LobbyIdeasRequest) == {"ideas"}
    assert _fields(IdeaVocabulary) == {"genres", "decades"}
    assert _fields(FinalistRef) == {"movie", "pick_count", "viewer_picked", "watch"}
    assert _fields(WinnerRef) == {"movie", "pick_count", "watch"}
    assert _fields(LobbyActionRequest) == {
        "movie_id",
        "movie_ids",
        "choice",
        "use_group_taste",
        "use_member_taste",
    }
    assert _fields(Capabilities) == {
        "can_start",
        "can_unready",
        "can_advance",
        "can_next_round",
        "can_finalize",
        "can_end",
        "can_leave",
        "can_restart",
        "can_change_taste",
    }
    assert _fields(LobbyState) == {
        "uuid",
        "type",
        "status",
        "version",
        "host_id",
        "group_uuid",
        "group_name",
        "created_at",
        "started_at",
        "finished_at",
        "viewer_id",
        "viewer_is_host",
        "viewer_ready",
        "players",
        "player_count",
        "ready_count",
        "pool_strategy",
        "use_group_taste",
        "use_member_taste",
        "viewer_ideas",
        "word_cloud",
        "idea_count",
        "pool_size",
        "pool_index",
        "round_number",
        "remaining_count",
        "current_movie",
        "submitted_count",
        "viewer_vote",
        "revealed",
        "shortlisted",
        "vote_tally",
        "ballot",
        "finalists",
        "picks_revealed",
        "viewer_picks",
        "winners",
        "capabilities",
    }
    assert _fields(LobbyStateEnvelope) == {"lobby", "previous_uuid"}
    assert _fields(JoinPreview) == {
        "uuid",
        "type",
        "status",
        "group_uuid",
        "group_name",
        "host_username",
        "player_count",
        "can_join",
        "is_participant",
        "is_group_member",
    }
    assert _fields(JoinPreviewEnvelope) == {"preview"}
    assert _fields(LobbySummary) == {
        "uuid",
        "type",
        "status",
        "group_uuid",
        "group_name",
        "host_username",
        "player_count",
        "current_movie_title",
        "created_at",
    }
    assert _fields(ActiveEnvelope) == {"active"}
    assert _fields(CreateLobbyRequest) == {"group_uuid", "use_group_taste", "use_member_taste"}


def test_personal_list_contract_fields() -> None:
    assert _fields(PersonalEntryWrite) == {"status", "score"}
    assert _fields(PersonalEntry) == {"id", "movie", "status", "score", "created_at", "updated_at"}
    assert _fields(PersonalEntryList) == {"entries"}


def test_movie_contract_fields() -> None:
    assert _fields(MovieSearchResult) == {
        "tmdb_id",
        "title",
        "year",
        "poster_url",
        "media_type",
        "movie_id",
        "overview",
        "tmdb_score",
        "source",
    }
    assert _fields(MovieSearchEnvelope) == {"movies"}
    assert _fields(SearchInteractionIn) == {
        "event_type",
        "query",
        "movie_id",
        "tmdb_id",
        "media_type",
        "position",
    }
    assert _fields(MovieDetail) == {
        "id",
        "tmdb_id",
        "imdb_id",
        "title",
        "original_title",
        "media_type",
        "description",
        "tagline",
        "status",
        "runtime",
        "release_date",
        "adult",
        "genres",
        "keywords",
        "director",
        "writers",
        "actors",
        "country",
        "original_language",
        "spoken_languages",
        "production_companies",
        "poster_path",
        "backdrop_path",
        "awards",
        "revenue",
        "budget",
        "tmdb_score",
        "vote_count",
        "popularity",
        "imdb_score",
        "rottentomato_score",
        "metacritic_score",
        "filmweb_score",
        "imdb_url",
        "rottentomato_url",
        "metacritic_url",
        "filmweb_url",
        "homepage",
        "created_at",
        "updated_at",
        "watch",
    }


def test_error_contract_fields() -> None:
    assert _fields(ErrorEnvelope) == {"error"}
    assert _fields(ErrorBody) == {"code", "message"}
