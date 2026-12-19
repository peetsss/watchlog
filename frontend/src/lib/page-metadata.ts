import type { AppRouteName } from "./app-routes";
import { matchAppRoute } from "./app-routes";
import type { LobbyView } from "./model";

export type PageMetadata = {
  title: string;
  description: string;
  noindex?: boolean;
};

export const ROUTE_METADATA = {
  home: {
    title: "Home",
    description:
      "Your watchlog home: jump into tonight's room, start a movie night and catch up on your clubs' latest picks.",
  },
  groups: {
    title: "Groups",
    description:
      "Your watchlog crews, their shared watchlists and the movie nights you've settled together.",
  },
  search: {
    title: "Search",
    description:
      "Search movies and series on watchlog, check ratings and add a title to a group's watchlist.",
  },
  account: {
    title: "Account",
    description:
      "Manage your watchlog account: email address, password, verification status and a download of your data.",
    noindex: true,
  },
  auth: {
    title: "Sign in",
    description: "Sign in to your clubs, watchlists and tonight's pick.",
  },
  about: {
    title: "About & credits",
    description: "What watchlog is, how a movie night works, and the data and credits behind it.",
  },
  privacy: {
    title: "Privacy",
    description: "What watchlog keeps, why it keeps it, and the choices you have.",
  },
  terms: {
    title: "Terms",
    description: "The house rules for using watchlog.",
  },
  verifyEmail: {
    title: "Confirm email",
    description:
      "Confirm your watchlog email address to unlock groups, invitations and movie nights.",
    noindex: true,
  },
  forgotPassword: {
    title: "Reset password",
    description: "Request a password reset link for your watchlog account.",
    noindex: true,
  },
  resetPassword: {
    title: "Choose a new password",
    description:
      "Choose a new password for your watchlog account to get back to your clubs and watchlists.",
    noindex: true,
  },
  start: {
    title: "Start a movie night",
    description:
      "Open a movie-night room, share one link and let everyone vote. No account needed.",
  },
  groupJoin: {
    title: "Join a group",
    description:
      "You're invited to a watchlog group. Open the link to see the crew and its watchlist.",
    noindex: true,
  },
  join: {
    title: "Join a movie night",
    description:
      "You have a seat in a watchlog movie night. Open the link, pick a name and join the room.",
    noindex: true,
  },
  notFound: {
    title: "Page not found",
    description:
      "This page isn't in the log. Head home, start a movie night or search for a film on watchlog.",
    noindex: true,
  },
} as const satisfies Record<string, PageMetadata>;

export function groupPageMetadata(groupName: string | null): PageMetadata {
  if (!groupName) {
    return {
      title: "Group",
      description:
        "A watchlog group: its shared watchlist, club scores and movie nights, all in one place.",
    };
  }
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
      const winner = lobby.winner ? `: ${lobby.winner.title}` : "";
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
      : {
          title: "Room closed",
          description:
            "A watchlog movie-night room for readying up, voting on films and settling tonight's pick together.",
        };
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
  home: () => ROUTE_METADATA.home,
  groups: () => ROUTE_METADATA.groups,
  group: () => groupPageMetadata(null),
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
