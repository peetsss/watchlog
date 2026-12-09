import type { components } from "../api-types";
import type { Person } from "../person";
import { type LobbyPreviewView, lobbyPreviewToView } from "./lobby-views";
import { type MovieSummaryView, movieSummaryToView } from "./movie-views";

type ApiGroupMember = components["schemas"]["GroupMember"];
type ApiGroupSummary = Pick<
  components["schemas"]["GroupDetail"],
  "id" | "name" | "description" | "member_count" | "film_count" | "members" | "active_lobby"
>;
type ApiGroupCard = components["schemas"]["GroupCard"];
type ApiGroupFilm = components["schemas"]["GroupFilm"];
type ApiPersonRef = components["schemas"]["PersonRef"];
type ApiGroupPreview = components["schemas"]["GroupPreview"];
type ApiGroupStats = components["schemas"]["GroupStats"];
type ApiMemberScore = components["schemas"]["MemberScore"];

export type GroupMemberView = Person & {
  role: "admin" | "member";
};

export type GroupSummaryView = {
  id: string;
  name: string;
  description: string;
  members: GroupMemberView[];
  memberCount: number;
  filmCount: number;
  activeLobby: LobbyPreviewView | null;
};

export type GroupCardView = GroupSummaryView & {
  posters: MovieSummaryView[];
  lastWatched: MovieSummaryView | null;
};

export type GroupPreviewView = {
  id: string;
  name: string;
  description: string;
  memberCount: number;
  filmCount: number;
  isMember: boolean;
};

export type GroupRefView = {
  id: string;
  name: string;
  status: "up_next" | "watched";
};

export type GroupFilmView = {
  id: number;
  movie: MovieSummaryView;
  status: "up_next" | "watched";
  addedAt: string;
  addedBy: Person | null;
  clubScore: number | null;
  scoreCount: number;
  yourScore: number | null;
  alsoInGroups: GroupRefView[];
};

export type MemberScoreView = {
  person: Person;
  score: number;
};

export type GroupStatsView = {
  filmCount: number;
  watchedCount: number;
  upNextCount: number;
  memberCount: number;
  averageScore: number | null;
};

function personRefToView(ref: ApiPersonRef): Person {
  return {
    id: String(ref.id),
    name: ref.username,
    short: ref.initials,
    color: ref.color,
  };
}

function memberToPerson(member: ApiGroupMember): GroupMemberView {
  return {
    id: String(member.id),
    name: member.username,
    short: member.initials,
    color: member.color,
    role: member.role,
  };
}

export function scoreToPerson(score: ApiMemberScore): Person {
  return {
    id: String(score.user_id),
    name: score.username,
    short: score.initials,
    color: score.color,
  };
}

export function groupSummaryToView(group: ApiGroupSummary): GroupSummaryView {
  return {
    id: group.id,
    name: group.name,
    description: group.description ?? "",
    members: group.members.map(memberToPerson),
    memberCount: group.member_count,
    filmCount: group.film_count,
    activeLobby: group.active_lobby ? lobbyPreviewToView(group.active_lobby) : null,
  };
}

export function groupCardToView(group: ApiGroupCard): GroupCardView {
  return {
    ...groupSummaryToView(group),
    posters: group.posters.map(movieSummaryToView),
    lastWatched: group.last_watched ? movieSummaryToView(group.last_watched) : null,
  };
}

export function groupPreviewToView(preview: ApiGroupPreview): GroupPreviewView {
  return {
    id: preview.id,
    name: preview.name,
    description: preview.description ?? "",
    memberCount: preview.member_count,
    filmCount: preview.film_count,
    isMember: preview.is_member,
  };
}

export function groupFilmToView(film: ApiGroupFilm): GroupFilmView {
  return {
    id: film.id,
    movie: movieSummaryToView(film.movie),
    status: film.status,
    addedAt: film.added_at,
    addedBy: film.added_by ? personRefToView(film.added_by) : null,
    clubScore: film.club_score,
    scoreCount: film.score_count,
    yourScore: film.your_score,
    alsoInGroups: (film.also_in_groups ?? []).map((group) => ({
      id: group.id,
      name: group.name,
      status: group.status,
    })),
  };
}

export function groupStatsToView(stats: ApiGroupStats): GroupStatsView {
  return {
    filmCount: stats.film_count,
    watchedCount: stats.watched_count,
    upNextCount: stats.up_next_count,
    memberCount: stats.member_count,
    averageScore: stats.average_score,
  };
}
