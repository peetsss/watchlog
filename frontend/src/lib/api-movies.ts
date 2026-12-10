import { useQuery } from "@tanstack/react-query";
import {
  type MovieDetailView,
  type MovieSearchView,
  movieDetailToView,
  movieSearchToView,
} from "./adapters";
import { api, unwrap } from "./api";
import type { components } from "./api-types";
import { movieKeys } from "./query-keys";
import { retryUnlessUnavailable } from "./query-policy";
import { requiredValue } from "./required";

export type SearchEventInput = {
  event_type: "click" | "add";
  query?: string;
  movie_id?: number | null;
  tmdb_id?: number | null;
  media_type?: "movie" | "series" | null;
  position?: number | null;
};

async function fetchMovieSearch(query: string, year: number | null): Promise<MovieSearchView[]> {
  const payload = await unwrap<components["schemas"]["MovieSearchEnvelope"]>(
    api.GET("/api/movies/search", {
      params: { query: { q: query, year: year ?? undefined } },
    }),
  );
  return payload.movies.map(movieSearchToView);
}

async function fetchMovieDetail(movieId: number): Promise<MovieDetailView> {
  const payload = await unwrap<components["schemas"]["MovieDetail"]>(
    api.GET("/api/movies/{movie_id}", { params: { path: { movie_id: movieId } } }),
  );
  return movieDetailToView(payload);
}

export function useMovieSearch(query: string, year: number | null = null) {
  return useQuery({
    queryKey: movieKeys.search(query, year),
    queryFn: () => fetchMovieSearch(query, year),
    enabled: query.trim().length > 0,
    staleTime: 60_000,
    retry: retryUnlessUnavailable,
  });
}

export function useMovieDetail(movieId: number | null) {
  return useQuery({
    queryKey: movieKeys.detail(movieId),
    queryFn: () => fetchMovieDetail(requiredValue(movieId)),
    enabled: movieId !== null,
    staleTime: 5 * 60_000,
    retry: retryUnlessUnavailable,
  });
}

export async function recordSearchEvent(event: SearchEventInput): Promise<void> {
  await unwrap(api.POST("/api/movies/search/events", { body: event }));
}
