import type { LobbyView } from "./adapters";
import {
  clearPreloadImage,
  preloadImage,
  ROOM_BACKDROP_SIZES,
  tmdbImageSrcSet,
  tmdbImageUrl,
} from "./tmdb-image";

export const LOBBY_PRELOAD_OWNER = "lobby";

export function lobbyPreloadBackdrop(lobby: LobbyView | null): string | null {
  if (!lobby) return null;
  if (lobby.stage === "final") return lobby.finalists[0]?.movie.backdrop ?? null;
  if (lobby.stage === "winner") {
    return lobby.winners.length === 1 ? (lobby.winners[0]?.movie.backdrop ?? null) : null;
  }
  return null;
}

function preloadBackdrop(backdrop: string): void {
  preloadImage(tmdbImageUrl(backdrop, "w1280"), {
    srcSet: tmdbImageSrcSet(backdrop, ROOM_BACKDROP_SIZES),
    sizes: "100vw",
    owner: LOBBY_PRELOAD_OWNER,
  });
}

export function preloadLobbyImage(lobby: LobbyView): void {
  const backdrop = lobbyPreloadBackdrop(lobby);
  if (backdrop) preloadBackdrop(backdrop);
}

export function clearLobbyPreload(): void {
  clearPreloadImage(LOBBY_PRELOAD_OWNER);
}

export function syncLobbyBackdropPreload(backdrop: string | null): void {
  if (!backdrop) {
    clearLobbyPreload();
    return;
  }
  preloadBackdrop(backdrop);
}
