const AUTH_PATHS = ["/auth", "/login"];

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
