import type { QueryClient } from "@tanstack/react-query";
import { accountQueryOptions } from "./api-account";
import { groupQueryOptions, groupWatchlistQueryOptions } from "./api-groups";
import { homeQueryOptions } from "./api-home";
import { prefetchLobbyState } from "./api-lobby";
import { homeChunksForSession, matchAppRoute, routeChunksFor } from "./app-routes";
import { preloadLobbyImage } from "./lobby-preload";
import { ROUTE_LOADERS, type RouteChunk } from "./route-loaders";
import { isParticipantSession } from "./session-cache";
import { prefetchSession } from "./session-query";
import { decodePath, isSpaRoute, routePath } from "./spa-routes";

function prefetchChunks(chunks: readonly RouteChunk[]): void {
  for (const chunk of chunks) {
    void ROUTE_LOADERS[chunk]().catch(() => undefined);
  }
}

function prefetchRouteChunks(pathname: string): void {
  prefetchChunks(routeChunksFor(pathname));
}

function isPrefetchableRoute(path: string): boolean {
  return path === "/" || (isSpaRoute(path) && decodePath(path) !== null);
}

function decodedRouteParam(
  params: Record<string, string | undefined>,
  name: string,
): string | null {
  const raw = params[name];
  if (!raw) return null;
  const decoded = decodePath(raw);
  if (!decoded || decoded.includes("/")) return null;
  return decoded;
}

function prefetchSessionRoute(queryClient: QueryClient, path: string): void {
  if (!isPrefetchableRoute(path)) return;
  const route = matchAppRoute(path);
  if (!route) return;
  const session = prefetchSession(queryClient);

  if (route.prefetch === "lobby") {
    const lobbyId = decodedRouteParam(route.params, "id");
    if (!lobbyId) return;
    void session.then((envelope) => {
      if (!isParticipantSession(envelope)) return;
      void prefetchLobbyState(queryClient, lobbyId).then((lobby) => {
        if (!lobby || routePath(window.location.pathname) !== path) return;
        preloadLobbyImage(lobby);
      });
    });
    return;
  }

  if (route.prefetch === "home") {
    void session.then((envelope) => {
      prefetchChunks(homeChunksForSession(envelope?.mode));
      if (envelope?.mode === "member") void queryClient.prefetchQuery(homeQueryOptions());
    });
    return;
  }

  if (route.prefetch === "group") {
    const groupId = decodedRouteParam(route.params, "id");
    if (!groupId) return;
    void session.then((envelope) => {
      if (envelope?.mode !== "member") return;
      void queryClient.prefetchQuery(groupQueryOptions(groupId));
      void queryClient.prefetchQuery(groupWatchlistQueryOptions(groupId));
    });
    return;
  }

  if (route.prefetch === "account") {
    void session.then((envelope) => {
      if (envelope?.mode !== "member") return;
      void queryClient.prefetchQuery(accountQueryOptions());
    });
  }
}

export function startRoutePrefetch(queryClient: QueryClient, pathname: string): void {
  const path = routePath(pathname);
  if (!isPrefetchableRoute(path)) return;
  prefetchRouteChunks(path);
  prefetchSessionRoute(queryClient, path);
}
