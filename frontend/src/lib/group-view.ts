import type { GroupFilmView, GroupStatsView } from "./adapters";

export type GroupFilter = "all" | "up_next" | "watched";
export type GroupSort = "recent" | "score" | "title";

export type GroupScreenStats = {
  total: number;
  upNext: number;
  watched: number;
  average: number | null;
  scoreCount: number;
};

export function groupStats(
  films: GroupFilmView[],
  apiStats: GroupStatsView | null | undefined,
): GroupScreenStats {
  const upNext = films.filter((film) => film.status === "up_next").length;
  const watched = films.filter((film) => film.status === "watched").length;
  return {
    total: apiStats?.filmCount ?? films.length,
    upNext: apiStats?.upNextCount ?? upNext,
    watched: apiStats?.watchedCount ?? watched,
    average: apiStats?.averageScore ?? null,
    scoreCount: films.reduce((sum, film) => sum + film.scoreCount, 0),
  };
}

export function selectVisibleFilms(
  films: GroupFilmView[],
  {
    filter,
    query,
    sort,
  }: {
    filter: GroupFilter;
    query: string;
    sort: GroupSort;
  },
): GroupFilmView[] {
  const needle = query.trim().toLowerCase();
  const filtered = films.filter((film) => {
    if (filter !== "all" && film.status !== filter) return false;
    if (!needle) return true;
    const haystack = `${film.movie.title} ${film.movie.director ?? ""} ${film.movie.genres.join(" ")}`;
    return haystack.toLowerCase().includes(needle);
  });

  if (sort === "title") {
    return [...filtered].sort((a, b) => a.movie.title.localeCompare(b.movie.title));
  }
  if (sort === "score") {
    return [...filtered].sort((a, b) => {
      if (a.clubScore === null && b.clubScore === null) {
        return a.movie.title.localeCompare(b.movie.title);
      }
      if (a.clubScore === null) return 1;
      if (b.clubScore === null) return -1;
      return b.clubScore - a.clubScore || a.movie.title.localeCompare(b.movie.title);
    });
  }
  return filtered;
}
