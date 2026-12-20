export function loadMovieDetailSheet() {
  return import("../components/MovieDetailSheet");
}

export function prefetchMovieDetailSheet(): void {
  void loadMovieDetailSheet().catch(() => undefined);
}
