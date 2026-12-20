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

export function personalStatusLabel(status: PersonalStatus): string {
  switch (status) {
    case "want_to_watch":
      return "Want to watch";
    case "seen":
      return "Seen";
    case "watched":
      return "Watched";
  }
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
