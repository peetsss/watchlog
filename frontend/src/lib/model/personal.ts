import type { components } from "../api-types";
import { type MovieSummaryView, movieSummaryToView } from "./movie-views";

type ApiPersonalEntry = components["schemas"]["PersonalEntry"];

export type PersonalStatus = ApiPersonalEntry["status"];

export type PersonalEntryView = {
  id: number;
  movie: MovieSummaryView;
  status: PersonalStatus;
  score: number | null;
  createdAt: string;
  updatedAt: string;
};

export type PersonalMovieTarget = {
  movieId: number | null;
  tmdbId: number | null;
  mediaType: "movie" | "series";
};

export type PersonalEntryTarget =
  | { movieId: number }
  | { tmdbId: number; mediaType: "movie" | "series" };

export function personalEntryToView(entry: ApiPersonalEntry): PersonalEntryView {
  return {
    id: entry.id,
    movie: movieSummaryToView(entry.movie),
    status: entry.status,
    score: entry.score,
    createdAt: entry.created_at,
    updatedAt: entry.updated_at,
  };
}

export function findPersonalEntry(
  entries: PersonalEntryView[] | undefined,
  target: PersonalMovieTarget,
): PersonalEntryView | null {
  if (!entries?.length) return null;
  return (
    entries.find(
      (entry) =>
        (target.movieId !== null && entry.movie.id === target.movieId) ||
        (target.tmdbId !== null &&
          entry.movie.tmdbId === target.tmdbId &&
          entry.movie.mediaType === target.mediaType),
    ) ?? null
  );
}

export function personalEntryTarget(target: PersonalMovieTarget): PersonalEntryTarget | null {
  if (target.movieId !== null) return { movieId: target.movieId };
  if (target.tmdbId !== null) {
    return { tmdbId: target.tmdbId, mediaType: target.mediaType };
  }
  return null;
}

export type PersonalWantAction = "add" | "active" | "move";
export type PersonalSeenAction = "mark" | "active" | "clear";
export type PersonalScoreAction = "score" | "edit";

export type PersonalStatusActions = {
  want: PersonalWantAction;
  seen: PersonalSeenAction;
  score: PersonalScoreAction;
};

export function personalStatusActions(status: PersonalStatus | null): PersonalStatusActions {
  if (status === "watched") return { want: "move", seen: "clear", score: "edit" };
  if (status === "seen") return { want: "move", seen: "active", score: "score" };
  if (status === "want_to_watch") return { want: "active", seen: "mark", score: "score" };
  return { want: "add", seen: "mark", score: "score" };
}

export type PersonalActionSurface = "panel" | "card" | "list";

export function personalWantLabel(
  title: string,
  action: PersonalWantAction,
  surface: PersonalActionSurface = "panel",
): string {
  if (surface === "list") {
    if (action === "active") return `In Want to watch: ${title}`;
    if (action === "move") return `Move to Want to watch: ${title}`;
    return `Add to Want to watch: ${title}`;
  }
  if (action === "active") return `${title} is in Want to watch`;
  if (action === "move") return `Move ${title} to Want to watch`;
  return `Add ${title} to Want to watch`;
}

export function personalSeenLabel(
  title: string,
  action: PersonalSeenAction,
  surface: PersonalActionSurface = "panel",
): string {
  if (action === "active") return `${title} is marked seen`;
  if (action === "clear") return `Clear score for ${title} and mark seen`;
  if (surface === "card" || surface === "list") return `Mark seen: ${title}`;
  return `Mark ${title} as seen`;
}

export function personalScoreLabel(
  title: string,
  action: PersonalScoreAction,
  score: number | null = null,
): string {
  if (action === "edit") {
    return score !== null
      ? `Edit score for ${title}: ${score.toFixed(1)}`
      : `Edit score for ${title}`;
  }
  return `Score ${title}`;
}
