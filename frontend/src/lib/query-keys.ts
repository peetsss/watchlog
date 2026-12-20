export const groupKeys = {
  all: ["groups"] as const,
  list: () => [...groupKeys.all, "list"] as const,
  detail: (groupId: string | undefined) => [...groupKeys.all, "detail", groupId] as const,
  allWatchlists: () => [...groupKeys.all, "watchlist"] as const,
  watchlist: (groupId: string | undefined) => [...groupKeys.allWatchlists(), groupId] as const,
  preview: (groupId: string | undefined) => [...groupKeys.all, "preview", groupId] as const,
  invite: (groupId: string | undefined) => [...groupKeys.all, "invite", groupId] as const,
  allScores: () => [...groupKeys.all, "scores"] as const,
  scores: (groupId: string | undefined, filmId: number | null) =>
    [...groupKeys.allScores(), groupId, filmId] as const,
};

export const movieKeys = {
  all: ["movies"] as const,
  search: (query: string, year: number | null = null) =>
    [...movieKeys.all, "search", query, year] as const,
  detail: (movieId: number | null) => [...movieKeys.all, "detail", movieId] as const,
};

export const personalKeys = {
  all: ["personal"] as const,
  list: () => [...personalKeys.all, "list"] as const,
};

export const homeKeys = {
  all: ["home"] as const,
};

export const sessionKeys = {
  all: ["session"] as const,
  me: () => [...sessionKeys.all, "me"] as const,
};

export const accountKeys = {
  all: ["account"] as const,
};

export const lobbyKeys = {
  all: ["lobby"] as const,
  active: () => [...lobbyKeys.all, "active"] as const,
  state: (lobbyId: string | undefined) => [...lobbyKeys.all, "state", lobbyId] as const,
  preview: (lobbyId: string | undefined) => [...lobbyKeys.all, "preview", lobbyId] as const,
  ideaVocabulary: () => [...lobbyKeys.all, "idea-vocabulary"] as const,
};
