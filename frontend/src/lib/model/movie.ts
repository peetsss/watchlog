type MovieMetaInput = {
  year: number | null;
  runtime: number | null;
  genres: string[];
  director?: string | null;
};

export function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
  }).format(date);
}

export function movieMeta(
  movie: MovieMetaInput,
  {
    genresLimit = 2,
    includeDirector = false,
  }: { genresLimit?: number; includeDirector?: boolean } = {},
): string {
  return [
    movie.year,
    movie.runtime ? `${movie.runtime} min` : null,
    genresLimit > 0 ? movie.genres.slice(0, genresLimit).join(", ") : null,
    includeDirector && movie.director ? `Dir. ${movie.director}` : null,
  ]
    .filter(Boolean)
    .join(" · ");
}
