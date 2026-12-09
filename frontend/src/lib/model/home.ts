import type { components } from "../api-types";
import { groupSummaryToView } from "./group";
import type { LobbySummaryView } from "./lobby-views";
import { lobbySummaryToView } from "./lobby-views";
import { movieSummaryToView } from "./movie-views";

type ApiHomeResponse = components["schemas"]["HomeResponse"];
type ApiHomeLogEntry = components["schemas"]["HomeLogEntry"];

export type HomeLogEntryView = {
  filmId: number;
  groupId: string;
  groupName: string;
  movie: ReturnType<typeof movieSummaryToView>;
  watchedAt: string;
  clubScore: number | null;
  scoreCount: number;
};

export type HomeFeaturedGroupView = ReturnType<typeof groupSummaryToView> & {
  upNextCount: number;
  upNext: ReturnType<typeof movieSummaryToView>[];
  lastWatched: HomeLogEntryView | null;
};

export type HomeActiveLobbyView = LobbySummaryView;

export type HomeView = {
  crews: {
    count: number;
    filmCount: number;
    watchedCount: number;
  };
  featuredGroup: HomeFeaturedGroupView | null;
  activeLobby: HomeActiveLobbyView | null;
  log: HomeLogEntryView[];
};

function homeLogToView(entry: ApiHomeLogEntry): HomeLogEntryView {
  return {
    filmId: entry.film_id,
    groupId: entry.group_id,
    groupName: entry.group_name,
    movie: movieSummaryToView(entry.movie),
    watchedAt: entry.watched_at,
    clubScore: entry.club_score,
    scoreCount: entry.score_count,
  };
}

export function homeToView(home: ApiHomeResponse): HomeView {
  const featured = home.featured_group;
  return {
    crews: {
      count: home.crews.count,
      filmCount: home.crews.film_count,
      watchedCount: home.crews.watched_count,
    },
    activeLobby: home.active_lobby ? lobbySummaryToView(home.active_lobby) : null,
    featuredGroup: featured
      ? {
          ...groupSummaryToView(featured),
          upNextCount: featured.up_next_count,
          upNext: featured.up_next.map(movieSummaryToView),
          lastWatched: featured.last_watched ? homeLogToView(featured.last_watched) : null,
        }
      : null,
    log: home.log.map(homeLogToView),
  };
}
