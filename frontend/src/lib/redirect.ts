const AUTH_PATHS = ["/auth", "/login"];

export function authPath(pathname: string, search: string, signingOut = false): string {
  if (signingOut) return "/auth";
  return `/auth?next=${encodeURIComponent(`${pathname}${search}`)}`;
}

export function readNext(raw: string | null): string {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/\\")) {
    return "/";
  }
  if (
    AUTH_PATHS.some(
      (path) => raw === path || raw.startsWith(`${path}/`) || raw.startsWith(`${path}?`),
    )
  ) {
    return "/";
  }
  return raw;
}
