import { matchPath } from "react-router-dom";
import type { RouteChunk } from "./route-loaders";
import { isSpaRoute, routePath } from "./spa-routes";

export type { RouteChunk } from "./route-loaders";

export type RoutePrefetchKind = "home" | "group" | "account" | "lobby";

type RoutePrefetch = RoutePrefetchKind | null;

const ROUTE_DEFINITIONS = [
  { name: "auth", path: "/auth", chunks: ["AuthPage"], prefetch: null },
  { name: "login", path: "/login", chunks: ["AuthPage"], prefetch: null },
  { name: "about", path: "/about", chunks: ["LegalPage"], prefetch: null },
  { name: "privacy", path: "/privacy", chunks: ["LegalPage"], prefetch: null },
  { name: "terms", path: "/terms", chunks: ["LegalPage"], prefetch: null },
  { name: "verifyEmail", path: "/verify-email", chunks: ["EmailAuthPages"], prefetch: null },
  { name: "forgotPassword", path: "/forgot-password", chunks: ["EmailAuthPages"], prefetch: null },
  { name: "resetPassword", path: "/reset-password", chunks: ["EmailAuthPages"], prefetch: null },
  { name: "start", path: "/start", chunks: ["GuestStartPage"], prefetch: null },
  { name: "home", path: "/", chunks: [], prefetch: "home" },
  { name: "groups", path: "/groups", chunks: ["AppShell", "GroupsPage"], prefetch: null },
  { name: "group", path: "/groups/:id", chunks: ["AppShell", "GroupPage"], prefetch: "group" },
  { name: "list", path: "/list", chunks: ["AppShell", "ListPage"], prefetch: null },
  { name: "search", path: "/search", chunks: ["AppShell", "SearchPage"], prefetch: null },
  { name: "account", path: "/account", chunks: ["AppShell", "AccountPage"], prefetch: "account" },
  { name: "lobby", path: "/lobby/:id", chunks: ["LobbyPage"], prefetch: "lobby" },
  { name: "groupJoin", path: "/join/group/:token", chunks: ["GroupJoinPage"], prefetch: null },
  { name: "join", path: "/join/:lobbyId", chunks: ["JoinPage"], prefetch: null },
  { name: "notFound", path: "*", chunks: [], prefetch: null },
] as const satisfies readonly {
  name: string;
  path: string;
  chunks: readonly RouteChunk[];
  prefetch: RoutePrefetch;
}[];

export type AppRouteName = (typeof ROUTE_DEFINITIONS)[number]["name"];
type RouteDefinition<K extends AppRouteName> = Extract<
  (typeof ROUTE_DEFINITIONS)[number],
  { name: K }
>;

export type AppRouteMatch = {
  name: AppRouteName;
  prefetch: RoutePrefetch;
  params: Record<string, string | undefined>;
};

export const APP_ROUTE_PATHS = Object.fromEntries(
  ROUTE_DEFINITIONS.map((route) => [route.name, route.path]),
) as { readonly [K in AppRouteName]: RouteDefinition<K>["path"] };

function chunksForName(name: AppRouteName): RouteChunk[] {
  const route = ROUTE_DEFINITIONS.find((candidate) => candidate.name === name);
  return route ? [...route.chunks] : [];
}

function routeParams(match: {
  params: Record<string, string | undefined>;
}): Record<string, string | undefined> {
  return Object.fromEntries(
    Object.entries(match.params).filter(([key, value]) => key !== "*" && value !== undefined),
  );
}

export function matchAppRoute(pathname: string): AppRouteMatch | null {
  const path = routePath(pathname);
  if (path === "/") {
    return { name: "home", prefetch: "home", params: {} };
  }
  if (!isSpaRoute(path)) return null;
  for (const route of ROUTE_DEFINITIONS) {
    if (route.path === "*") continue;
    const match = matchPath(route.path, path);
    if (match) {
      return { name: route.name, prefetch: route.prefetch, params: routeParams(match) };
    }
  }
  return null;
}

export function routeChunksFor(pathname: string): RouteChunk[] {
  const match = matchAppRoute(pathname);
  return match ? chunksForName(match.name) : [];
}

export function homeChunksForSession(mode: string | null | undefined): RouteChunk[] {
  if (!mode) return [];
  return mode === "member" ? ["AppShell", "HubPage"] : ["LandingPage"];
}
