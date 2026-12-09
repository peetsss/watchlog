import type { components } from "../api-types";

type ApiMovieSummary = components["schemas"]["MovieSummary"];
type ApiMovieDetail = components["schemas"]["MovieDetail"];
type ApiMovieSearchResult = components["schemas"]["MovieSearchResult"];
type ApiMovieRef = components["schemas"]["MovieRef"];
type ApiWatchAvailability = components["schemas"]["WatchAvailability"];
type WatchOfferType = "flatrate" | "free" | "ads" | "rent" | "buy";

export type MovieSummaryView = {
  id: number;
  tmdbId: number | null;
  title: string;
  mediaType: "movie" | "series";
  year: number | null;
  releaseDate: string | null;
  runtime: number | null;
  genres: string[];
  director: string | null;
  description: string;
  poster: string | null;
  backdrop: string | null;
};

export type WatchProviderView = {
  id: number;
  name: string;
  logoUrl: string | null;
  priority: number;
};

export type WatchAvailabilityView = {
  region: string;
  link: string | null;
  fetchedAt: string | null;
  stale: boolean;
  offers: Record<WatchOfferType, WatchProviderView[]>;
};

export type MovieDetailView = MovieSummaryView & {
  tagline: string | null;
  writers: string[];
  cast: string[];
  language: string | null;
  tmdbScore: number | null;
  imdbId: string | null;
  imdbScore: number | null;
  rottentomatoScore: string | null;
  metacriticScore: string | null;
  filmwebScore: number | null;
  imdbUrl: string | null;
  rottentomatoUrl: string | null;
  metacriticUrl: string | null;
  filmwebUrl: string | null;
  homepage: string | null;
  voteCount: number | null;
  watch: WatchAvailabilityView | null;
};

export type MovieSearchView = {
  key: string;
  tmdbId: number;
  movieId: number | null;
  title: string;
  year: string | null;
  poster: string | null;
  mediaType: "movie" | "series";
  overview: string;
  tmdbScore: number | null;
};

function splitList(value: string | null | undefined): string[] {
  if (!value) return [];
  return value
    .split(",")
    .map((entry) => entry.trim())
    .filter(Boolean);
}

function yearFromDate(value: string | null | undefined): number | null {
  if (!value) return null;
  const year = Number(value.slice(0, 4));
  return Number.isFinite(year) && year > 0 ? year : null;
}

type MovieFields = {
  id: number;
  tmdb_id: number | null;
  title: string;
  media_type: "movie" | "series";
  release_date: string | null;
  runtime: number | null;
  genres: string | null;
  director: string | null;
  description: string | null;
  poster_path: string | null;
  backdrop_path: string | null;
};

function movieFieldsToView(movie: MovieFields): MovieSummaryView {
  return {
    id: movie.id,
    tmdbId: movie.tmdb_id,
    title: movie.title,
    mediaType: movie.media_type,
    year: yearFromDate(movie.release_date),
    releaseDate: movie.release_date,
    runtime: movie.runtime,
    genres: splitList(movie.genres),
    director: movie.director,
    description: movie.description ?? "",
    poster: movie.poster_path,
    backdrop: movie.backdrop_path,
  };
}

export function movieSummaryToView(movie: ApiMovieSummary): MovieSummaryView {
  return movieFieldsToView(movie);
}

export function watchToView(
  watch: ApiWatchAvailability | null | undefined,
): WatchAvailabilityView | null {
  if (!watch) return null;
  const offers = {} as Record<WatchOfferType, WatchProviderView[]>;
  for (const type of ["flatrate", "free", "ads", "rent", "buy"] as const) {
    offers[type] = (watch.offers[type] ?? []).map((provider) => ({
      id: provider.provider_id,
      name: provider.name,
      logoUrl: provider.logo_url,
      priority: provider.priority,
    }));
  }
  return {
    region: watch.region,
    link: watch.link,
    fetchedAt: watch.fetched_at,
    stale: watch.stale,
    offers,
  };
}

export function movieDetailToView(movie: ApiMovieDetail): MovieDetailView {
  return {
    ...movieSummaryToView(movie),
    tagline: movie.tagline,
    writers: splitList(movie.writers),
    cast: splitList(movie.actors),
    language: movie.spoken_languages ?? movie.original_language,
    tmdbScore: movie.tmdb_score,
    imdbId: movie.imdb_id,
    imdbScore: movie.imdb_score,
    rottentomatoScore: movie.rottentomato_score,
    metacriticScore: movie.metacritic_score,
    filmwebScore: movie.filmweb_score,
    imdbUrl: movie.imdb_url,
    rottentomatoUrl: movie.rottentomato_url,
    metacriticUrl: movie.metacritic_url,
    filmwebUrl: movie.filmweb_url,
    homepage: movie.homepage,
    voteCount: movie.vote_count,
    watch: watchToView(movie.watch),
  };
}

export function movieSearchToView(movie: ApiMovieSearchResult): MovieSearchView {
  return {
    key: `${movie.media_type}:${movie.tmdb_id}`,
    tmdbId: movie.tmdb_id,
    movieId: movie.movie_id ?? null,
    title: movie.title,
    year: movie.year,
    poster: movie.poster_url,
    mediaType: movie.media_type,
    overview: movie.overview ?? "",
    tmdbScore: movie.tmdb_score ?? null,
  };
}

export function movieRefToView(movie: ApiMovieRef): MovieSummaryView {
  return movieFieldsToView(movie);
}
