from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.domain.lobby import actions as action_specs
from app.domain.lobby import rules
from app.models.group import Group
from app.models.lobby import Lobby, LobbyParticipant, LobbyPick, LobbyVote
from app.models.movie import Movie
from app.schemas.lobby import (
    BallotEntry,
    Capabilities,
    FinalistRef,
    JoinPreview,
    LobbyState,
    LobbySummary,
    MovieRef,
    PlayerRef,
    VoteTally,
)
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


@dataclass(frozen=True)
class LobbySnapshot:
    lobby: Lobby
    participants: list[LobbyParticipant]
    group: Group | None
    votes: list[LobbyVote]
    picks: list[LobbyPick]
    movies: Mapping[int, Movie]

    @classmethod
    async def load(
        cls,
        db: AsyncSession,
        lobby: Lobby,
        *,
        include_votes: bool = True,
        include_movies: bool = True,
    ) -> LobbySnapshot:
        return (
            await cls.load_many(
                db,
                [lobby],
                include_votes=include_votes,
                include_movies=include_movies,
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
        votes_by_lobby: dict[UUID, list[LobbyVote]] = {}
        picks_by_lobby: dict[UUID, list[LobbyPick]] = {}
        if include_votes:
            for vote in await db.scalars(select(LobbyVote).where(LobbyVote.lobby_id.in_(lobby_ids))):
                votes_by_lobby.setdefault(vote.lobby_id, []).append(vote)
            for pick in await db.scalars(select(LobbyPick).where(LobbyPick.lobby_id.in_(lobby_ids))):
                picks_by_lobby.setdefault(pick.lobby_id, []).append(pick)

        movie_ids: set[int] = set()
        for lobby in lobbies:
            current_id = current_movie_id(lobby)
            if current_id is not None:
                movie_ids.add(current_id)
            movie_ids.update(int(movie_id) for movie_id in (lobby.finalists or []))
            if lobby.winner_movie_id is not None:
                movie_ids.add(lobby.winner_movie_id)
        movies = (
            {movie.id: movie for movie in await db.scalars(select(Movie).where(Movie.id.in_(movie_ids)))}
            if movie_ids and include_movies
            else {}
        )
        movie_map = MappingProxyType(movies)
        return {
            lobby.id: cls(
                lobby=lobby,
                participants=participants_by_lobby.get(lobby.id, []),
                group=groups.get(lobby.group_id) if lobby.group_id is not None else None,
                votes=votes_by_lobby.get(lobby.id, []),
                picks=picks_by_lobby.get(lobby.id, []),
                movies=movie_map,
            )
            for lobby in lobbies
        }


async def load_snapshot(
    db: AsyncSession,
    lobby_id: UUID,
    *,
    include_votes: bool = True,
) -> LobbySnapshot:
    return await LobbySnapshot.load(
        db,
        await get_lobby(db, lobby_id),
        include_votes=include_votes,
    )


def _movie_ref(movie: Movie | None) -> MovieRef | None:
    return MovieRef.model_validate(movie) if movie is not None else None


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
    tie = False
    if picks_revealed and len(finalist_ids) > 1:
        counts = sorted(((pick_counts or {}).get(movie_id, 0) for movie_id in finalist_ids), reverse=True)
        tie = counts[0] > 0 and counts[0] == counts[1]
    return shortlisted, tie


def _join_preview(
    lobby: Lobby,
    participants: list[LobbyParticipant],
    group: Group | None,
    *,
    is_participant: bool,
    is_group_member: bool,
) -> JoinPreview:
    host = host_participant(participants, lobby)
    can_join = (
        not is_participant and lobby.status == rules.READY and (lobby.type == rules.OPEN_LOBBY or is_group_member)
    )
    return JoinPreview(
        uuid=lobby.id,
        type=lobby.type,
        status=lobby.status,
        group_uuid=group.id if group is not None else None,
        group_name=group.name if group is not None else None,
        host_username=host.display_name if host is not None else None,
        player_count=len(participants),
        can_join=can_join,
        is_participant=is_participant,
        is_group_member=is_group_member,
    )


async def get_summary(db: AsyncSession, lobby: Lobby) -> LobbySummary:
    view = await LobbyView.for_lobby(db, lobby, None, None)
    return view.summary()


async def get_join_preview(db: AsyncSession, lobby_id: UUID, viewer: Viewer | None) -> JoinPreview:
    lobby = await get_lobby(db, lobby_id)
    if viewer is None:
        snapshot = await LobbySnapshot.load(db, lobby, include_votes=False, include_movies=False)
        return _join_preview(
            lobby,
            snapshot.participants,
            snapshot.group,
            is_participant=False,
            is_group_member=False,
        )
    return (await get_join_previews(db, [lobby], viewer))[lobby.id]


async def get_join_previews(db: AsyncSession, lobbies: list[Lobby], viewer: Viewer) -> dict[UUID, JoinPreview]:
    if not lobbies:
        return {}
    snapshots = await LobbySnapshot.load_many(db, lobbies, include_votes=False, include_movies=False)
    group_ids = {lobby.group_id for lobby in lobbies if lobby.group_id is not None}
    memberships: set[UUID] = set()
    if viewer.user_id is not None and group_ids:
        memberships = await group_access.member_group_ids(db, viewer.user_id, list(group_ids))

    previews: dict[UUID, JoinPreview] = {}
    for lobby in lobbies:
        snapshot = snapshots[lobby.id]
        previews[lobby.id] = _join_preview(
            lobby,
            snapshot.participants,
            snapshot.group,
            is_participant=find_participant(snapshot.participants, viewer) is not None,
            is_group_member=lobby.group_id in memberships,
        )
    return previews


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


def _pick_map(participants: list[LobbyParticipant], picks: list[LobbyPick]) -> dict[str, int]:
    participant_ids = {participant.id for participant in participants}
    return {str(pick.participant_id): pick.movie_id for pick in picks if pick.participant_id in participant_ids}


def _vote_map(participants: list[LobbyParticipant], votes: list[LobbyVote]) -> dict[int, dict[str, str]]:
    participant_ids = {participant.id for participant in participants}
    result: dict[int, dict[str, str]] = {}
    for vote in votes:
        if vote.participant_id not in participant_ids:
            continue
        result.setdefault(vote.movie_id, {})[str(vote.participant_id)] = vote.choice
    return result


def _pick_counts(lobby: Lobby, picks: dict[str, int]) -> dict[int, int] | None:
    if not lobby.picks_revealed:
        return None
    counts: dict[int, int] = {}
    for movie_id in picks.values():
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
    movies: dict[int, Movie],
    watch_by_movie: dict[int, WatchAvailability],
    picks: dict[str, int],
    pick_counts: dict[int, int] | None,
    viewer_participant_id: str,
) -> list[FinalistRef]:
    finalists: list[FinalistRef] = []
    for movie_id in finalist_ids:
        movie = movies.get(movie_id)
        if movie is None:
            continue
        finalists.append(
            FinalistRef(
                movie=MovieRef.model_validate(movie),
                pick_count=pick_counts.get(movie_id, 0) if pick_counts is not None else None,
                viewer_picked=picks.get(viewer_participant_id) == movie_id,
                watch=watch_by_movie.get(movie_id),
            )
        )
    return finalists


def _submitted_count(lobby: Lobby, current_id: int | None, total_votes: int, picks: dict[str, int]) -> int:
    if lobby.status == rules.PLAYING and current_id is not None:
        return total_votes
    if lobby.status == rules.FINAL_ROUND:
        return len(picks)
    return 0


async def get_state(db: AsyncSession, lobby_id: UUID, viewer: Viewer, settings: Settings) -> LobbyState:
    view = await LobbyView.load(db, lobby_id, viewer, settings)
    return await view.state()


class LobbyView:
    def __init__(
        self,
        db: AsyncSession,
        snapshot: LobbySnapshot,
        viewer: Viewer | None,
        settings: Settings | None,
    ) -> None:
        self.db = db
        self.snapshot = snapshot
        self.viewer = viewer
        self.settings = settings

    @classmethod
    async def load(
        cls,
        db: AsyncSession,
        lobby_id: UUID,
        viewer: Viewer,
        settings: Settings,
    ) -> LobbyView:
        return cls(db, await load_snapshot(db, lobby_id), viewer, settings)

    @classmethod
    async def for_lobby(
        cls,
        db: AsyncSession,
        lobby: Lobby,
        viewer: Viewer | None,
        settings: Settings | None,
    ) -> LobbyView:
        return cls(
            db,
            await LobbySnapshot.load(db, lobby, include_votes=False),
            viewer,
            settings,
        )

    def summary(self) -> LobbySummary:
        lobby = self.snapshot.lobby
        participants = self.snapshot.participants
        host = host_participant(participants, lobby)
        group = self.snapshot.group
        current_id = current_movie_id(lobby)
        current_movie = self.snapshot.movies.get(current_id) if current_id is not None else None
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

    async def state(self) -> LobbyState:
        if self.viewer is None or self.settings is None:
            raise ValueError("Lobby state requires a viewer and settings")
        snapshot = self.snapshot
        lobby = snapshot.lobby
        participants = snapshot.participants
        viewer_participant = participant_for_viewer(participants, self.viewer)
        group = snapshot.group

        picks = _pick_map(participants, snapshot.picks)
        vote_map = _vote_map(participants, snapshot.votes)

        current_id = current_movie_id(lobby)
        current_votes = vote_map.get(current_id, {}) if current_id is not None else {}
        finalist_ids = tuple(int(movie_id) for movie_id in (lobby.finalists or []))
        movies = snapshot.movies

        watch_region = viewer_region(self.viewer, self.settings)
        watch_movie_ids = set(finalist_ids)
        if lobby.winner_movie_id is not None:
            watch_movie_ids.add(lobby.winner_movie_id)
        watch_by_movie = await load_cached_availability(
            self.db,
            watch_movie_ids,
            watch_region,
            self.settings.watch_provider_ttl_seconds,
        )

        ordered = _ordered_participants(lobby, participants)
        players = _player_refs(lobby, ordered)
        pick_counts = _pick_counts(lobby, picks)
        finalists = _finalist_refs(
            lobby,
            finalist_ids,
            movies,
            watch_by_movie,
            picks,
            pick_counts,
            str(viewer_participant.id),
        )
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
            viewer_pick=picks.get(str(viewer_participant.id)),
            winner=_movie_ref(movies.get(lobby.winner_movie_id)) if lobby.winner_movie_id is not None else None,
            winner_watch=watch_by_movie.get(lobby.winner_movie_id) if lobby.winner_movie_id is not None else None,
            capabilities=capabilities(lobby, viewer_is_host, viewer_participant.is_ready),
        )
