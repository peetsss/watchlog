import spaRoutes from "../../../app/spa_routes.json" with { type: "json" };

const SPA_ROUTE_PATTERNS: readonly RegExp[] = spaRoutes.patterns.map(
  (pattern) => new RegExp(`^(?:${pattern})$`),
);
const LOBBY_SHELL_PREFIX = spaRoutes.lobby_shell_prefix;

export function decodePath(path: string): string | null {
  try {
    return decodeURIComponent(path);
  } catch {
    return null;
  }
}

export function routePath(pathname: string): string {
  return pathname.length > 1 ? pathname.replace(/\/+$/, "") : pathname;
}

export function normalizedPath(path: string): string {
  return (decodePath(path) ?? path).replace(/^\//, "").replace(/\/+$/, "");
}

export function isSpaRoute(path: string): boolean {
  const normalized = normalizedPath(path);
  return normalized.length > 0 && SPA_ROUTE_PATTERNS.some((pattern) => pattern.test(normalized));
}

export function isLobbyPath(path: string): boolean {
  return normalizedPath(path).startsWith(LOBBY_SHELL_PREFIX) && isSpaRoute(path);
}

export function lobbyIdFromPath(path: string): string | null {
  if (!isLobbyPath(path) || decodePath(path) === null) return null;
  const lobbyId = normalizedPath(path).slice(LOBBY_SHELL_PREFIX.length);
  return lobbyId.length > 0 && !lobbyId.includes("/") ? lobbyId : null;
}

export function spaShellStatus(pathname: string): 200 | 404 {
  if (pathname === "/") return 200;
  return isSpaRoute(pathname) ? 200 : 404;
}
