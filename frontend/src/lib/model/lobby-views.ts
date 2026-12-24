import type { components } from "../api-types";
import type { Person } from "../person";
import { type LobbyVote, VOTE_FROM_API } from "./lobby";
import {
  type MovieSummaryView,
  movieSummaryToView,
  type WatchAvailabilityView,
  watchToView,
} from "./movie-views";

type ApiLobbyState = components["schemas"]["LobbyState"];
type ApiLobbySummary = components["schemas"]["LobbySummary"];
type ApiLobbyPreview = components["schemas"]["JoinPreview"];

export type LobbyStatus = "ready" | "playing" | "final_round" | "finished";
export type LobbyStage = "waiting" | "playing" | "final" | "winner";
export type LobbyIdeaKind = "genre" | "decade" | "title";

export type LobbyIdeaView = {
  kind: LobbyIdeaKind;
  value: string;
  normalized: string;
};

export type WordCloudEntryView = {
  kind: LobbyIdeaKind;
  label: string;
  normalized: string;
  count: number;
};

export type LobbyPlayerView = Person & {
  isHost: boolean;
  isGuest: boolean;
  isReady: boolean;
};

export type LobbyBallotEntryView = {
  person: Person;
  choice: LobbyVote;
};

export type LobbyFinalistView = {
  movie: MovieSummaryView;
  pickCount: number | null;
  viewerPicked: boolean;
  watch: WatchAvailabilityView | null;
};

export type LobbyWinnerView = {
  movie: MovieSummaryView;
  pickCount: number;
  watch: WatchAvailabilityView | null;
};

export type LobbyCapabilitiesView = {
  canStart: boolean;
  canUnready: boolean;
  canAdvance: boolean;
  canNextRound: boolean;
  canFinalize: boolean;
  canEnd: boolean;
  canLeave: boolean;
  canRestart: boolean;
  canChangeTaste: boolean;
};

export type LobbyView = {
  uuid: string;
  type: "group" | "open";
  status: LobbyStatus;
  stage: LobbyStage;
  version: number;
  hostId: string | null;
  groupId: string | null;
  groupName: string | null;
  viewerId: string;
  viewerIsHost: boolean;
  viewerReady: boolean;
  players: LobbyPlayerView[];
  playerCount: number;
  readyCount: number;
  poolStrategy: "random" | "taste" | "popular";
  useGroupTaste: boolean;
  useMemberTaste: boolean;
  viewerIdeas: LobbyIdeaView[];
  wordCloud: WordCloudEntryView[];
  ideaCount: number;
  poolSize: number;
  poolIndex: number;
  roundNumber: number;
  remainingCount: number;
  currentMovie: MovieSummaryView | null;
  submittedCount: number;
  viewerVote: LobbyVote | null;
  revealed: boolean;
  voteTally: {
    interested: number;
    watched: number;
    notInterested: number;
    total: number;
  } | null;
  ballot: LobbyBallotEntryView[];
  finalists: LobbyFinalistView[];
  picksRevealed: boolean;
  viewerPicks: number[];
  winners: LobbyWinnerView[];
  shortlisted: boolean;
  capabilities: LobbyCapabilitiesView;
};

export type LobbySummaryView = {
  uuid: string;
  type: "group" | "open";
  status: LobbyStatus;
  groupName: string | null;
  hostUsername: string | null;
  playerCount: number;
  currentMovieTitle: string | null;
};

export type LobbyPreviewView = {
  uuid: string;
  type: "group" | "open";
  status: LobbyStatus;
  groupId: string | null;
  groupName: string | null;
  hostUsername: string | null;
  playerCount: number;
  canJoin: boolean;
  isParticipant: boolean;
  isGroupMember: boolean;
};

function statusToStage(status: LobbyStatus): LobbyStage {
  if (status === "ready") return "waiting";
  if (status === "playing") return "playing";
  if (status === "final_round") return "final";
  return "winner";
}

export function lobbySummaryToView(summary: ApiLobbySummary): LobbySummaryView {
  return {
    uuid: summary.uuid,
    type: summary.type,
    status: summary.status as LobbyStatus,
    groupName: summary.group_name,
    hostUsername: summary.host_username,
    playerCount: summary.player_count,
    currentMovieTitle: summary.current_movie_title,
  };
}

export function lobbyPreviewToView(preview: ApiLobbyPreview): LobbyPreviewView {
  return {
    uuid: preview.uuid,
    type: preview.type,
    status: preview.status as LobbyStatus,
    groupId: preview.group_uuid ?? null,
    groupName: preview.group_name,
    hostUsername: preview.host_username,
    playerCount: preview.player_count,
    canJoin: preview.can_join,
    isParticipant: preview.is_participant,
    isGroupMember: preview.is_group_member,
  };
}

export function lobbyToView(state: ApiLobbyState): LobbyView {
  const status = state.status as LobbyStatus;
  const players: LobbyPlayerView[] = state.players.map((player) => ({
    id: player.id,
    name: player.name,
    short: player.initials,
    color: player.color,
    isHost: player.is_host,
    isGuest: player.is_guest,
    isReady: player.is_ready,
  }));
  const playerById = new Map(players.map((player) => [player.id, player]));
  const currentMovie = state.current_movie ? movieSummaryToView(state.current_movie) : null;
  const finalists: LobbyFinalistView[] = state.finalists.map((finalist) => ({
    movie: movieSummaryToView(finalist.movie),
    pickCount: finalist.pick_count,
    viewerPicked: finalist.viewer_picked,
    watch: watchToView(finalist.watch),
  }));
  const winners: LobbyWinnerView[] = state.winners.map((winner) => ({
    movie: movieSummaryToView(winner.movie),
    pickCount: winner.pick_count,
    watch: watchToView(winner.watch),
  }));
  const ballot: LobbyBallotEntryView[] = state.ballot.map((entry) => {
    const player = playerById.get(entry.participant_id);
    return {
      person: player ?? {
        id: entry.participant_id,
        name: entry.name,
        short: entry.name.slice(0, 2).toUpperCase(),
        color: "#8d8880",
      },
      choice: VOTE_FROM_API[entry.choice] ?? "out",
    };
  });

  return {
    uuid: state.uuid,
    type: state.type === "group" ? "group" : "open",
    status,
    stage: statusToStage(status),
    version: state.version,
    hostId: state.host_id,
    groupId: state.group_uuid ?? null,
    groupName: state.group_name,
    viewerId: state.viewer_id,
    viewerIsHost: state.viewer_is_host,
    viewerReady: state.viewer_ready,
    players,
    playerCount: state.player_count,
    readyCount: state.ready_count,
    poolStrategy: state.pool_strategy,
    useGroupTaste: state.use_group_taste,
    useMemberTaste: state.use_member_taste,
    viewerIdeas: state.viewer_ideas.map((idea) => ({
      kind: idea.kind,
      value: idea.value,
      normalized: idea.normalized,
    })),
    wordCloud: state.word_cloud.map((idea) => ({
      kind: idea.kind,
      label: idea.label,
      normalized: idea.normalized,
      count: idea.count,
    })),
    ideaCount: state.idea_count,
    poolSize: state.pool_size,
    poolIndex: state.pool_index,
    roundNumber: state.round_number,
    remainingCount: state.remaining_count,
    currentMovie,
    submittedCount: state.submitted_count,
    viewerVote: state.viewer_vote ? (VOTE_FROM_API[state.viewer_vote] ?? null) : null,
    revealed: state.revealed,
    voteTally: state.vote_tally
      ? {
          interested: state.vote_tally.interested,
          watched: state.vote_tally.watched,
          notInterested: state.vote_tally.not_interested,
          total: state.vote_tally.total,
        }
      : null,
    ballot,
    finalists,
    picksRevealed: state.picks_revealed,
    viewerPicks: state.viewer_picks,
    winners,
    shortlisted: state.shortlisted,
    capabilities: {
      canStart: state.capabilities.can_start,
      canUnready: state.capabilities.can_unready,
      canAdvance: state.capabilities.can_advance,
      canNextRound: state.capabilities.can_next_round,
      canFinalize: state.capabilities.can_finalize,
      canEnd: state.capabilities.can_end,
      canLeave: state.capabilities.can_leave,
      canRestart: state.capabilities.can_restart,
      canChangeTaste: state.capabilities.can_change_taste,
    },
  };
}
