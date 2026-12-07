import type { QueryClient } from "@tanstack/react-query";

import { ApiError } from "./api";
import { groupKeys, homeKeys, lobbyKeys, sessionKeys } from "./query-keys";

export const USER_QUERY_ROOTS = ["groups", "home", "lobby", "movies", "account"] as const;

type LobbySnapshot = {
  status: string;
  groupId: string | null;
};

export function retryUnlessDenied(failureCount: number, error: Error): boolean {
  if (error instanceof ApiError && [401, 403, 404].includes(error.status)) return false;
  return failureCount < 1;
}

export function retryUnlessUnavailable(failureCount: number, error: Error): boolean {
  if (error instanceof ApiError && error.status >= 400 && error.status < 500) return false;
  if (error instanceof ApiError && error.code === "tmdb_unavailable") return false;
  return failureCount < 1;
}

export function clearUserQueries(queryClient: QueryClient): void {
  const roots = new Set<string>(USER_QUERY_ROOTS);
  queryClient.removeQueries({
    predicate: (query) => roots.has(String(query.queryKey[0])),
  });
}

export function invalidateSession(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({ queryKey: sessionKeys.me() });
}

export function invalidateGroupFilmAdded(queryClient: QueryClient, groupId: string): void {
  for (const queryKey of [
    groupKeys.detail(groupId),
    groupKeys.watchlist(groupId),
    groupKeys.stats(groupId),
    groupKeys.list(),
    homeKeys.all,
  ]) {
    void queryClient.invalidateQueries({ queryKey });
  }
}

export function invalidateGroupFilmScored(
  queryClient: QueryClient,
  groupId: string,
  filmId: number,
): void {
  for (const queryKey of [
    groupKeys.watchlist(groupId),
    groupKeys.stats(groupId),
    groupKeys.scores(groupId, filmId),
    homeKeys.all,
  ]) {
    void queryClient.invalidateQueries({ queryKey });
  }
}

export function invalidateGroupCreated(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({ queryKey: groupKeys.list() });
  void queryClient.invalidateQueries({ queryKey: homeKeys.all });
}

export function invalidateGroupJoined(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({ queryKey: groupKeys.list() });
  void queryClient.invalidateQueries({ queryKey: homeKeys.all });
}

export function invalidateNightEntry(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({ queryKey: groupKeys.list() });
  void queryClient.invalidateQueries({ queryKey: lobbyKeys.active() });
}

export function invalidateNightStarted(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({ queryKey: homeKeys.all });
  void queryClient.invalidateQueries({ queryKey: groupKeys.all });
  void queryClient.invalidateQueries({ queryKey: lobbyKeys.active() });
}

export function invalidateNightChanged(
  queryClient: QueryClient,
  previous: LobbySnapshot | undefined,
  next: LobbySnapshot,
): void {
  if (!previous || previous.status !== next.status) {
    void queryClient.invalidateQueries({ queryKey: homeKeys.all });
    void queryClient.invalidateQueries({ queryKey: lobbyKeys.active() });
  }
  if (next.status === "finished" && next.groupId) {
    for (const queryKey of [
      groupKeys.watchlist(next.groupId),
      groupKeys.stats(next.groupId),
      groupKeys.list(),
      groupKeys.detail(next.groupId),
    ]) {
      void queryClient.invalidateQueries({ queryKey });
    }
  }
}

export function invalidateNightLeft(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({ queryKey: homeKeys.all });
  void queryClient.invalidateQueries({ queryKey: lobbyKeys.active() });
}
