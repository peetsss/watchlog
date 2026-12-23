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
