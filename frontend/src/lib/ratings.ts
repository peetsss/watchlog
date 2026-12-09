import type { MovieDetailView } from "./adapters";
import { safeExternalUrl } from "./url";

export type RatingSource = {
  label: string;
  value: string | null;
  url: string | null;
};

export function searchUrl(base: string, title: string): string {
  return `${base}${encodeURIComponent(title)}`;
}

export function movieRatingSources(movie: MovieDetailView): RatingSource[] {
  const imdbUrl =
    safeExternalUrl(movie.imdbUrl) ??
    (movie.imdbId
      ? `https://www.imdb.com/title/${movie.imdbId}`
      : searchUrl("https://www.imdb.com/find/?q=", movie.title));

  return [
    {
      label: "TMDB",
      value: movie.tmdbScore?.toFixed(1) ?? null,
      url: movie.tmdbId
        ? `https://www.themoviedb.org/${movie.mediaType === "series" ? "tv" : "movie"}/${movie.tmdbId}`
        : null,
    },
    { label: "IMDb", value: movie.imdbScore?.toFixed(1) ?? null, url: imdbUrl },
    {
      label: "RT",
      value: movie.rottentomatoScore,
      url:
        safeExternalUrl(movie.rottentomatoUrl) ??
        searchUrl("https://www.rottentomatoes.com/search?search=", movie.title),
    },
    {
      label: "Filmweb",
      value: movie.filmwebScore?.toFixed(1) ?? null,
      url:
        safeExternalUrl(movie.filmwebUrl) ??
        searchUrl("https://www.filmweb.pl/search#/all?query=", movie.title),
    },
  ].filter((source) => source.value || source.url);
}
