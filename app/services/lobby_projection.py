from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.domain.lobby import actions as action_specs
from app.domain.lobby import ideas as idea_rules
from app.domain.lobby import rules
from app.models.group import Group
from app.models.lobby import Lobby, LobbyIdea, LobbyParticipant, LobbyPick, LobbyVote
from app.models.movie import Movie
from app.schemas.lobby import (
    BallotEntry,
    Capabilities,
    FinalistRef,
    JoinPreview,
    LobbyIdeaRef,
    LobbyState,
    LobbySummary,
    PlayerRef,
    VoteTally,
    WinnerRef,
    WordCloudEntry,
)
from app.schemas.movies import MovieSummary
from app.schemas.watch import WatchAvailability
from app.services import group_access
from app.services.identity import Viewer
from app.services.lobby_store import (
    current_movie_id,
    find_participant,
    get_lobby,
    host_participant,
    participant_for_viewer,
)
from app.services.viewer import color_for, initials_for
from app.services.viewer_session import viewer_region
from app.services.watch_providers import load_cached_availability


def _lobby_movie_ids(lobby: Lobby) -> set[int]:
    ids = {int(movie_id) for movie_id in (lobby.winner_movie_ids or [])}
    ids.update(int(movie_id) for movie_id in (lobby.finalists or []))
    return ids


@dataclass(frozen=True)
class LobbySnapshot:
    lobby: Lobby
    participants: list[LobbyParticipant]
    group: Group | None
    votes: list[LobbyVote]
    picks: list[LobbyPick]
    movies: Mapping[int, Movie]
    watch_by_movie: Mapping[int, WatchAvailability]
    ideas: tuple[LobbyIdea, ...]

    @classmethod
    async def load(
        cls,
        db: AsyncSession,
        lobby: Lobby,
        *,
        include_votes: bool = True,
        include_movies: bool = True,
        include_ideas: bool = False,
        watch_region: str | None = None,
        watch_ttl_seconds: int = 0,
    ) -> LobbySnapshot:
        return (
            await cls.load_many(
                db,
                [lobby],
                include_votes=include_votes,
                include_movies=include_movies,
                include_ideas=include_ideas,
                watch_region=watch_region,
                watch_ttl_seconds=watch_ttl_seconds,
            )
        )[lobby.id]

    @classmethod
    async def load_many(
        cls,
        db: AsyncSession,
        lobbies: list[Lobby],
        *,
        include_votes: bool = True,
        include_movies: bool = True,
        include_ideas: bool = False,
        watch_region: str | None = None,
        watch_ttl_seconds: int = 0,
    ) -> dict[UUID, LobbySnapshot]:
        if not lobbies:
            return {}
        lobby_ids = [lobby.id for lobby in lobbies]
        participant_rows = list(
            await db.scalars(
                select(LobbyParticipant)
                .where(LobbyParticipant.lobby_id.in_(lobby_ids))
                .order_by(LobbyParticipant.joined_at, LobbyParticipant.id)
            )
        )
        participants_by_lobby: dict[UUID, list[LobbyParticipant]] = {}
        for participant in participant_rows:
            participants_by_lobby.setdefault(participant.lobby_id, []).append(participant)

        group_ids = {lobby.group_id for lobby in lobbies if lobby.group_id is not None}
        groups = (
            {group.id: group for group in await db.scalars(select(Group).where(Group.id.in_(group_ids)))}
            if group_ids
            else {}
        )
        ideas_by_lobby: dict[UUID, list[LobbyIdea]] = {}
        if include_ideas:
            for idea in await db.scalars(
                select(LobbyIdea)
                .where(LobbyIdea.lobby_id.in_(lobby_ids))
                .order_by(LobbyIdea.position, LobbyIdea.created_at, LobbyIdea.id)
            ):
                ideas_by_lobby.setdefault(idea.lobby_id, []).append(idea)
        votes_by_lobby: dict[UUID, list[LobbyVote]] = {}
        picks_by_lobby: dict[UUID, list[LobbyPick]] = {}
        if include_votes:
            for vote in await db.scalars(select(LobbyVote).where(LobbyVote.lobby_id.in_(lobby_ids))):
                votes_by_lobby.setdefault(vote.lobby_id, []).append(vote)
            for pick in await db.scalars(select(LobbyPick).where(LobbyPick.lobby_id.in_(lobby_ids))):
                picks_by_lobby.setdefault(pick.lobby_id, []).append(pick)

        finalist_movies = {lobby.id: _lobby_movie_ids(lobby) for lobby in lobbies}
        watch_ids: set[int] = set().union(*finalist_movies.values())
        movie_ids = set(watch_ids)
        movie_ids.update(current for lobby in lobbies if (current := current_movie_id(lobby)) is not None)
        movies = (
            {movie.id: movie for movie in await db.scalars(select(Movie).where(Movie.id.in_(movie_ids)))}
            if movie_ids and include_movies
            else {}
        )
        movie_map = MappingProxyType(movies)
        watch = (
            await load_cached_availability(db, watch_ids, watch_region, watch_ttl_seconds)
            if watch_region is not None and watch_ids
            else {}
        )
        watch_by_lobby: dict[UUID, Mapping[int, WatchAvailability]] = {
            lobby.id: MappingProxyType(
                {movie_id: watch[movie_id] for movie_id in finalist_movies[lobby.id] if movie_id in watch}
            )
            for lobby in lobbies
        }
        return {
            lobby.id: cls(
                lobby=lobby,
                participants=participants_by_lobby.get(lobby.id, []),
                group=groups.get(lobby.group_id) if lobby.group_id is not None else None,
                votes=votes_by_lobby.get(lobby.id, []),
                picks=picks_by_lobby.get(lobby.id, []),
                movies=movie_map,
                watch_by_movie=watch_by_lobby[lobby.id],
                ideas=tuple(ideas_by_lobby.get(lobby.id, [])),
            )
            for lobby in lobbies
        }

    def summary(self) -> LobbySummary:
        lobby = self.lobby
        participants = self.participants
        host = host_participant(participants, lobby)
        group = self.group
        current_id = current_movie_id(lobby)
        current_movie = self.movies.get(current_id) if current_id is not None else None
        return LobbySummary(
            uuid=lobby.id,
            type=lobby.type,
            status=lobby.status,
            group_uuid=group.id if group is not None else None,
            group_name=group.name if group is not None else None,
            host_username=host.display_name if host is not None else None,
            player_count=len(participants),
            current_movie_title=current_movie.title if current_movie is not None else None,
            created_at=lobby.created_at,
        )

    def join_preview(self, *, viewer: Viewer | None, is_group_member: bool) -> JoinPreview:
        is_participant = viewer is not None and find_participant(self.participants, viewer) is not None
        host = host_participant(self.participants, self.lobby)
        can_join = (
            not is_participant
            and self.lobby.status == rules.READY
            and (self.lobby.type == rules.OPEN_LOBBY or is_group_member)
        )
        return JoinPreview(
            uuid=self.lobby.id,
            type=self.lobby.type,
            status=self.lobby.status,
            group_uuid=self.group.id if self.group is not None else None,
            group_name=self.group.name if self.group is not None else None,
            host_username=host.display_name if host is not None else None,
            player_count=len(self.participants),
            can_join=can_join,
            is_participant=is_participant,
            is_group_member=is_group_member,
        )

    def state(self, viewer: Viewer) -> LobbyState:
        lobby = self.lobby
        participants = self.participants
        viewer_participant = participant_for_viewer(participants, viewer)
        group = self.group

        picks = _pick_map(participants, self.picks)
        vote_map = _vote_map(participants, self.votes)

        current_id = current_movie_id(lobby)
        current_votes = vote_map.get(current_id, {}) if current_id is not None else {}
        finalist_ids = tuple(int(movie_id) for movie_id in (lobby.finalists or []))
        movies = self.movies

        watch_by_movie = self.watch_by_movie

        ordered = _ordered_participants(lobby, participants)
        players = _player_refs(lobby, ordered)
        viewer_ideas = [
            LobbyIdeaRef(kind=idea.kind, value=idea.value, normalized=idea.normalized_value)
            for idea in self.ideas
            if idea.participant_id == viewer_participant.id
        ]
        word_cloud = [
            WordCloudEntry(kind=idea.kind, label=idea.label, normalized=idea.normalized_value, count=idea.count)
            for idea in idea_rules.aggregate_cloud(
                (idea.kind, idea.value, idea.normalized_value, idea.participant_id) for idea in self.ideas
            )
        ]
        pick_counts = _pick_counts(lobby, picks)
        viewer_participant_id = str(viewer_participant.id)
        viewer_pick_set = picks.get(viewer_participant_id, frozenset())
        viewer_picks = [movie_id for movie_id in finalist_ids if movie_id in viewer_pick_set]
        finalists = _finalist_refs(
            lobby,
            finalist_ids,
            movies,
            watch_by_movie,
            picks,
            pick_counts,
            viewer_participant_id,
        )
        winners = _winner_refs(lobby, movies, watch_by_movie, picks)
        first_winner = winners[0] if winners else None
        total_votes, vote_tally, ballot = _vote_section(lobby, ordered, current_id, current_votes)
        submitted_count = _submitted_count(lobby, current_id, total_votes, picks)
        round_number, remaining_count = _round_progress(lobby)
        viewer_is_host = viewer_participant.id == lobby.host_participant_id
        shortlisted, tie = reveal_flags(
            revealed=lobby.revealed,
            picks_revealed=lobby.picks_revealed,
            current_id=current_id,
            finalist_ids=finalist_ids,
            pick_counts=pick_counts,
        )
        return LobbyState(
            uuid=lobby.id,
            type=lobby.type,
            status=lobby.status,
            version=lobby.version,
            host_id=str(lobby.host_participant_id) if lobby.host_participant_id is not None else None,
            group_uuid=group.id if group is not None else None,
            group_name=group.name if group is not None else None,
            created_at=lobby.created_at,
            started_at=lobby.started_at,
            finished_at=lobby.finished_at,
            viewer_id=str(viewer_participant.id),
            viewer_is_host=viewer_is_host,
            viewer_ready=viewer_participant.is_ready,
            players=players,
            player_count=len(players),
            ready_count=sum(1 for player in players if player.is_ready),
            pool_strategy=lobby.pool_strategy,
            viewer_ideas=viewer_ideas,
            word_cloud=word_cloud,
            idea_count=len(word_cloud),
            pool_size=len(lobby.pool or []),
            pool_index=lobby.pool_index,
            round_number=round_number,
            remaining_count=remaining_count,
            current_movie=_movie_ref(movies.get(current_id)) if current_id is not None else None,
            submitted_count=submitted_count,
            viewer_vote=current_votes.get(str(viewer_participant.id)),
            revealed=lobby.revealed,
            shortlisted=shortlisted,
            vote_tally=vote_tally,
            ballot=ballot,
            finalists=finalists,
            picks_revealed=lobby.picks_revealed,
            tie=tie,
            viewer_picks=viewer_picks,
            winners=winners,
            winner=first_winner.movie if first_winner is not None else None,
            winner_watch=first_winner.watch if first_winner is not None else None,
            capabilities=capabilities(lobby, viewer_is_host, viewer_participant.is_ready),
        )


def _movie_ref(movie: Movie | None) -> MovieSummary | None:
    return MovieSummary.model_validate(movie) if movie is not None else None


def capabilities(lobby: Lobby, viewer_is_host: bool, viewer_ready: bool) -> Capabilities:
    def allowed(spec: action_specs.LobbyActionSpec) -> bool:
        return action_specs.allows_status(spec, lobby.status, viewer_is_host=viewer_is_host)

    return Capabilities(
        can_start=allowed(action_specs.START),
        can_unready=allowed(action_specs.UNREADY) and viewer_ready,
        can_advance=allowed(action_specs.ADVANCE) and not lobby.revealed,
        can_next_round=allowed(action_specs.NEXT_ROUND) and lobby.revealed,
        can_finalize=allowed(action_specs.FINALIZE) and (viewer_is_host or lobby.picks_revealed),
        can_end=allowed(action_specs.END),
        can_leave=allowed(action_specs.LEAVE) and not viewer_is_host,
        can_restart=allowed(action_specs.RESTART),
    )


def _round_progress(lobby: Lobby) -> tuple[int, int]:
    pool_size = len(lobby.pool or [])
    if lobby.status == rules.PLAYING:
        return lobby.pool_index + 1, max(pool_size - lobby.pool_index, 0)
    if lobby.status == rules.FINAL_ROUND:
        return lobby.pool_index + 1, 0
    return 0, 0


def reveal_flags(
    *,
    revealed: bool,
    picks_revealed: bool,
    current_id: int | None,
    finalist_ids: tuple[int, ...],
    pick_counts: dict[int, int] | None,
) -> tuple[bool, bool]:
    shortlisted = revealed and current_id is not None and current_id in finalist_ids
    return shortlisted, False


async def get_summary(db: AsyncSession, lobby: Lobby) -> LobbySummary:
    snapshot = await LobbySnapshot.load(db, lobby, include_votes=False)
    return snapshot.summary()


async def get_active_lobby_for_viewer(db: AsyncSession, viewer: Viewer) -> LobbySummary | None:
    participant_identity = (
        LobbyParticipant.user_id == viewer.user_id
        if viewer.user_id is not None
        else LobbyParticipant.guest_id == viewer.guest_id
    )
    lobby = await db.scalar(
        select(Lobby)
        .join(LobbyParticipant, LobbyParticipant.lobby_id == Lobby.id)
        .where(
            participant_identity,
            Lobby.status.in_(list(rules.ACTIVE_STATUSES)),
        )
        .order_by(Lobby.created_at.desc(), Lobby.id.desc())
        .limit(1)
    )
    if lobby is None:
        return None
    return await get_summary(db, lobby)


async def get_join_preview(db: AsyncSession, lobby_id: UUID, viewer: Viewer | None) -> JoinPreview:
    lobby = await get_lobby(db, lobby_id)
    if viewer is None:
        snapshot = await LobbySnapshot.load(db, lobby, include_votes=False, include_movies=False)
        return snapshot.join_preview(viewer=None, is_group_member=False)
    return (await get_join_previews(db, [lobby], viewer))[lobby.id]


async def get_join_previews(db: AsyncSession, lobbies: list[Lobby], viewer: Viewer) -> dict[UUID, JoinPreview]:
    if not lobbies:
        return {}
    snapshots = await LobbySnapshot.load_many(db, lobbies, include_votes=False, include_movies=False)
    group_ids = {lobby.group_id for lobby in lobbies if lobby.group_id is not None}
    memberships: set[UUID] = set()
    if viewer.user_id is not None and group_ids:
        memberships = await group_access.member_group_ids(db, viewer.user_id, list(group_ids))
    return {
        lobby.id: snapshots[lobby.id].join_preview(
            viewer=viewer,
            is_group_member=lobby.group_id in memberships,
        )
        for lobby in lobbies
    }


def _ordered_participants(lobby: Lobby, participants: list[LobbyParticipant]) -> list[LobbyParticipant]:
    return sorted(
        participants,
        key=lambda participant: (
            participant.id != lobby.host_participant_id,
            participant.joined_at,
            str(participant.id),
        ),
    )


def _player_refs(lobby: Lobby, ordered: list[LobbyParticipant]) -> list[PlayerRef]:
    return [
        PlayerRef(
            id=str(participant.id),
            name=participant.display_name,
            initials=initials_for(participant.display_name),
            color=color_for(participant.user_id if participant.user_id is not None else str(participant.guest_id)),
            is_host=participant.id == lobby.host_participant_id,
            is_guest=participant.guest_id is not None,
            is_ready=participant.is_ready,
        )
        for participant in ordered
    ]


def _pick_map(participants: list[LobbyParticipant], picks: list[LobbyPick]) -> dict[str, frozenset[int]]:
    participant_ids = {participant.id for participant in participants}
    picked_movies: dict[str, set[int]] = {}
    for pick in picks:
        if pick.participant_id in participant_ids:
            picked_movies.setdefault(str(pick.participant_id), set()).add(pick.movie_id)
    return {participant_id: frozenset(movie_ids) for participant_id, movie_ids in picked_movies.items()}


def _vote_map(participants: list[LobbyParticipant], votes: list[LobbyVote]) -> dict[int, dict[str, str]]:
    participant_ids = {participant.id for participant in participants}
    result: dict[int, dict[str, str]] = {}
    for vote in votes:
        if vote.participant_id not in participant_ids:
            continue
        result.setdefault(vote.movie_id, {})[str(vote.participant_id)] = vote.choice
    return result


def _pick_counts(lobby: Lobby, picks: Mapping[str, frozenset[int]]) -> dict[int, int] | None:
    if not lobby.picks_revealed:
        return None
    counts: dict[int, int] = {}
    for movie_ids in picks.values():
        for movie_id in movie_ids:
            counts[movie_id] = counts.get(movie_id, 0) + 1
    return counts


def _vote_section(
    lobby: Lobby,
    ordered: list[LobbyParticipant],
    current_id: int | None,
    current_votes: dict[str, str],
) -> tuple[int, VoteTally | None, list[BallotEntry]]:
    total_votes = len(current_votes)
    vote_tally = None
    ballot: list[BallotEntry] = []
    if lobby.revealed and current_id is not None:
        counts = {rules.INTERESTED: 0, rules.WATCHED: 0, rules.NOT_INTERESTED: 0}
        for choice in current_votes.values():
            if choice in counts:
                counts[choice] += 1
        vote_tally = VoteTally(
            interested=counts[rules.INTERESTED],
            watched=counts[rules.WATCHED],
            not_interested=counts[rules.NOT_INTERESTED],
            total=sum(counts.values()),
        )
        for participant in ordered:
            choice = current_votes.get(str(participant.id))
            if choice is not None:
                ballot.append(
                    BallotEntry(
                        participant_id=str(participant.id),
                        name=participant.display_name,
                        choice=choice,
                    )
                )
    return total_votes, vote_tally, ballot


def _finalist_refs(
    lobby: Lobby,
    finalist_ids: tuple[int, ...],
    movies: Mapping[int, Movie],
    watch_by_movie: Mapping[int, WatchAvailability],
    picks: Mapping[str, frozenset[int]],
    pick_counts: dict[int, int] | None,
    viewer_participant_id: str,
) -> list[FinalistRef]:
    finalists: list[FinalistRef] = []
    viewer_picks = picks.get(viewer_participant_id, frozenset())
    for movie_id in finalist_ids:
        movie = movies.get(movie_id)
        if movie is None:
            continue
        finalists.append(
            FinalistRef(
                movie=MovieSummary.model_validate(movie),
                pick_count=pick_counts.get(movie_id, 0) if pick_counts is not None else None,
                viewer_picked=movie_id in viewer_picks,
                watch=watch_by_movie.get(movie_id),
            )
        )
    return finalists


def _winner_refs(
    lobby: Lobby,
    movies: Mapping[int, Movie],
    watch_by_movie: Mapping[int, WatchAvailability],
    picks: Mapping[str, frozenset[int]],
) -> list[WinnerRef]:
    winners: list[WinnerRef] = []
    for movie_id in lobby.winner_movie_ids or []:
        movie = movies.get(int(movie_id))
        if movie is None:
            continue
        winners.append(
            WinnerRef(
                movie=MovieSummary.model_validate(movie),
                pick_count=sum(1 for movie_ids in picks.values() if int(movie_id) in movie_ids),
                watch=watch_by_movie.get(int(movie_id)),
            )
        )
    return winners


def _submitted_count(
    lobby: Lobby,
    current_id: int | None,
    total_votes: int,
    picks: Mapping[str, frozenset[int]],
) -> int:
    if lobby.status == rules.PLAYING and current_id is not None:
        return total_votes
    if lobby.status == rules.FINAL_ROUND:
        return sum(1 for movie_ids in picks.values() if movie_ids)
    return 0


async def get_state(db: AsyncSession, lobby_id: UUID, viewer: Viewer, settings: Settings) -> LobbyState:
    snapshot = await LobbySnapshot.load(
        db,
        await get_lobby(db, lobby_id),
        include_ideas=True,
        watch_region=viewer_region(viewer, settings),
        watch_ttl_seconds=settings.watch_provider_ttl_seconds,
    )
    return snapshot.state(viewer)
