import type { QueryClient } from "@tanstack/react-query";
import type { LobbyView } from "./adapters";
import { ApiError } from "./api";
import {
  accountKeys,
  groupKeys,
  homeKeys,
  lobbyKeys,
  movieKeys,
  personalKeys,
  sessionKeys,
} from "./query-keys";

const USER_QUERY_ROOTS = [
  groupKeys.all[0],
  homeKeys.all[0],
  lobbyKeys.all[0],
  movieKeys.all[0],
  accountKeys.all[0],
  personalKeys.all[0],
] as const;

type LobbySnapshot = Pick<LobbyView, "status" | "groupId">;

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
    predicate: (query) => {
      const root = String(query.queryKey[0]);
      if (!roots.has(root)) return false;
      // A lobby preview is public room data, not user data. JoinPage renders
      // it while the guest session is being established.
      return !(root === lobbyKeys.all[0] && query.queryKey[1] === "preview");
    },
  });
}

export function invalidateSession(queryClient: QueryClient): Promise<void> {
  return queryClient.invalidateQueries({ queryKey: sessionKeys.me() });
}

export function invalidatePersonalList(queryClient: QueryClient): void {
  for (const queryKey of [
    personalKeys.list(),
    groupKeys.list(),
    groupKeys.allWatchlists(),
    groupKeys.allScores(),
    homeKeys.all,
  ]) {
    void queryClient.invalidateQueries({ queryKey });
  }
}

export function invalidatePersonalSurfaces(queryClient: QueryClient, movieId: number): void {
  invalidatePersonalList(queryClient);
  void queryClient.invalidateQueries({ queryKey: movieKeys.detail(movieId) });
}

export function invalidateGroupFilmAdded(queryClient: QueryClient, groupId: string): void {
  for (const queryKey of [
    groupKeys.detail(groupId),
    groupKeys.watchlist(groupId),
    groupKeys.list(),
    homeKeys.all,
    personalKeys.list(),
  ]) {
    void queryClient.invalidateQueries({ queryKey });
  }
}

export function invalidateGroupFilmScored(
  queryClient: QueryClient,
  _groupId: string,
  _filmId: number,
): void {
  invalidatePersonalList(queryClient);
}

function invalidateGroupList(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({ queryKey: groupKeys.list() });
  void queryClient.invalidateQueries({ queryKey: homeKeys.all });
}

export function invalidateGroupCreated(queryClient: QueryClient): void {
  invalidateGroupList(queryClient);
}

export function invalidateGroupJoined(queryClient: QueryClient): void {
  invalidateGroupList(queryClient);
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
