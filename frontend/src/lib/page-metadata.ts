import routeMetadata from "../../../app/page_metadata.json" with { type: "json" };
import type { AppRouteName } from "./app-routes";
import { matchAppRoute } from "./app-routes";
import type { LobbyView } from "./model";

export type PageMetadata = {
  title: string;
  description: string;
  noindex?: boolean;
};

export const ROUTE_METADATA = routeMetadata.routes satisfies Record<string, PageMetadata>;

export function groupPageMetadata(groupName: string | null): PageMetadata {
  if (!groupName) return ROUTE_METADATA.group;
  return {
    title: groupName,
    description: `${groupName} on watchlog: the crew's shared watchlist, club scores and movie nights.`,
  };
}

function lobbyRoomName(lobby: LobbyView): string {
  return lobby.groupName ?? "Open room";
}

function lobbyRoomPhrase(lobby: LobbyView): string {
  return lobby.groupName ? `${lobby.groupName}'s movie night` : "this movie night";
}

const LOBBY_STAGE_COPY: Record<
  LobbyView["stage"],
  { title: string; description: (room: string, lobby: LobbyView) => string }
> = {
  waiting: {
    title: "Waiting room",
    description: (room) =>
      `Waiting room for ${room} on watchlog: ready up, share ideas and get the night started.`,
  },
  playing: {
    title: "Voting",
    description: (room, lobby) => {
      const movie = lobby.currentMovie ? `, now on ${lobby.currentMovie.title}` : "";
      return `Voting stage for ${room} on watchlog${movie}: pick "I'm in", "Seen it" or "Not for me".`;
    },
  },
  final: {
    title: "Final round",
    description: (room) =>
      `Final round for ${room} on watchlog: compare the shortlisted films and lock in one pick.`,
  },
  winner: {
    title: "Tonight's pick",
    description: (room, lobby) => {
      const winner = lobby.winners.length
        ? `: ${lobby.winners.map((item) => item.movie.title).join(", ")}`
        : "";
      return `Tonight's pick for ${room} on watchlog${winner}. See where to watch it and wrap up the night.`;
    },
  },
};

function lobbyMetadataContent(
  lobby: LobbyView | null,
  detailMovieId: number | null,
): Omit<PageMetadata, "noindex"> {
  if (!lobby) {
    return detailMovieId !== null
      ? {
          title: "Movie",
          description:
            "Movie details for a watchlog movie-night room: synopsis, ratings and where to watch.",
        }
      : ROUTE_METADATA.lobby;
  }
  const room = lobbyRoomPhrase(lobby);
  if (detailMovieId !== null) {
    const matchingMovie = lobby.currentMovie?.id === detailMovieId ? lobby.currentMovie : null;
    return {
      title: matchingMovie ? matchingMovie.title : "Movie",
      description: `${matchingMovie ? `Details for ${matchingMovie.title}` : "Movie details"} in ${room} on watchlog: synopsis, ratings and where to watch.`,
    };
  }
  const stage = LOBBY_STAGE_COPY[lobby.stage];
  return {
    title: `${stage.title} · ${lobbyRoomName(lobby)}`,
    description: stage.description(room, lobby),
  };
}

export function lobbyPageMetadata(
  lobby: LobbyView | null,
  detailMovieId: number | null,
): PageMetadata & { noindex: true } {
  return { ...lobbyMetadataContent(lobby, detailMovieId), noindex: true };
}

export function filmParamId(search: string | URLSearchParams): number | null {
  const params = typeof search === "string" ? new URLSearchParams(search) : search;
  const raw = params.get("film");
  if (raw === null) return null;
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) return null;
  const value = Number(trimmed);
  return Number.isSafeInteger(value) && value > 0 ? value : null;
}

const ROUTE_FALLBACK_METADATA = {
  home: () => ROUTE_METADATA.landing,
  groups: () => ROUTE_METADATA.groups,
  group: () => groupPageMetadata(null),
  list: () => ROUTE_METADATA.list,
  search: () => ROUTE_METADATA.search,
  account: () => ROUTE_METADATA.account,
  lobby: (search) => lobbyPageMetadata(null, filmParamId(search)),
  groupJoin: () => ROUTE_METADATA.groupJoin,
  join: () => ROUTE_METADATA.join,
  auth: () => ROUTE_METADATA.auth,
  login: () => ROUTE_METADATA.auth,
  about: () => ROUTE_METADATA.about,
  privacy: () => ROUTE_METADATA.privacy,
  terms: () => ROUTE_METADATA.terms,
  verifyEmail: () => ROUTE_METADATA.verifyEmail,
  forgotPassword: () => ROUTE_METADATA.forgotPassword,
  resetPassword: () => ROUTE_METADATA.resetPassword,
  start: () => ROUTE_METADATA.start,
  notFound: () => ROUTE_METADATA.notFound,
} satisfies Record<AppRouteName, (search: string) => PageMetadata>;

export function routeFallbackMetadata(pathname: string, search = ""): PageMetadata {
  const routeName = matchAppRoute(pathname)?.name ?? "notFound";
  return ROUTE_FALLBACK_METADATA[routeName](search);
}
