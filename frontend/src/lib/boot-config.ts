import spaRoutes from "../../../app/spa_routes.json" with { type: "json" };
import { ROOM_BACKDROP_SIZES, TMDB_IMAGE_URL } from "./tmdb-image.ts";

export const BOOT_CONFIG = {
  lobbyShellPrefix: spaRoutes.lobby_shell_prefix,
  spaPatterns: spaRoutes.patterns,
  tmdbImagePattern: TMDB_IMAGE_URL.source,
  tmdbImageFlags: TMDB_IMAGE_URL.flags,
  backdropSizes: [...ROOM_BACKDROP_SIZES],
} as const;

export function bootConfigAttribute(): string {
  return JSON.stringify(BOOT_CONFIG)
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;");
}
