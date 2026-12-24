import { describe, expect, it } from "vitest";
import wpoExpectations from "../../scripts/lib/wpo-expectations.json" with { type: "json" };
import { lobbyState, movieSummary, winnerRef } from "../test/fixtures";
import { lobbyToView } from "./adapters";
import { APP_ROUTE_PATHS } from "./app-routes";
import metadataPolicy from "./metadata-policy.json" with { type: "json" };
import {
  filmParamId,
  groupPageMetadata,
  lobbyPageMetadata,
  routeFallbackMetadata,
} from "./page-metadata";

describe("groupPageMetadata", () => {
  it("uses route-specific fallback metadata before the group loads", () => {
    const metadata = groupPageMetadata(null);

    expect(metadata.title).toBe("Group");
    expect(metadata.description).toMatch(/watchlog group/i);
  });

  it("includes the loaded group name", () => {
    const metadata = groupPageMetadata("Friday Film Club");

    expect(metadata.title).toBe("Friday Film Club");
    expect(metadata.description).toContain("Friday Film Club");
  });
});

describe("lobbyPageMetadata", () => {
  it("uses route-specific fallback metadata before the room loads", () => {
    const metadata = lobbyPageMetadata(null, null);

    expect(metadata.title).toBe("Movie night");
    expect(metadata.description).toMatch(/movie-night room/i);
    expect(metadata.noindex).toBe(true);
  });

  it("marks a pre-load movie-detail room noindex", () => {
    const metadata = lobbyPageMetadata(null, 1);

    expect(metadata.title).toBe("Movie");
    expect(metadata.description).toMatch(/movie details/i);
    expect(metadata.noindex).toBe(true);
  });

  it("includes the group name and each stage in the description", () => {
    const stages: {
      status: "ready" | "playing" | "final_round" | "finished";
      overrides: Parameters<typeof lobbyState>[0];
      title: string;
      stage: RegExp;
    }[] = [
      {
        status: "ready",
        overrides: {},
        title: "Waiting room · Friday Film Club",
        stage: /waiting room/i,
      },
      {
        status: "playing",
        overrides: {},
        title: "Voting · Friday Film Club",
        stage: /voting/i,
      },
      {
        status: "final_round",
        overrides: {},
        title: "Final round · Friday Film Club",
        stage: /final round/i,
      },
      {
        status: "finished",
        overrides: {
          winners: [
            winnerRef({
              movie: movieSummary({
                id: 1,
                title: "Inception",
                genres: "Action",
                description: "",
                poster_path: null,
                backdrop_path: null,
              }),
            }),
          ],
        },
        title: "Tonight's pick · Friday Film Club",
        stage: /tonight's pick/i,
      },
    ];

    const titles = new Set<string>();
    const descriptions = new Set<string>();
    for (const stage of stages) {
      const lobby = lobbyToView(lobbyState({ status: stage.status, ...stage.overrides }));
      const metadata = lobbyPageMetadata(lobby, null);

      expect(metadata.title).toBe(stage.title);
      expect(metadata.description).toContain("Friday Film Club");
      expect(metadata.description).toMatch(stage.stage);
      expect(metadata.noindex).toBe(true);
      titles.add(metadata.title);
      descriptions.add(metadata.description);
    }

    expect(titles.size).toBe(stages.length);
    expect(descriptions.size).toBe(stages.length);
  });

  it("names the open-room stage in the title when there is no group", () => {
    const lobby = lobbyToView(lobbyState({ status: "ready", group_uuid: null, group_name: null }));
    const metadata = lobbyPageMetadata(lobby, null);

    expect(metadata.title).toBe("Waiting room · Open room");
    expect(metadata.description).toContain("movie night");
    expect(metadata.noindex).toBe(true);
  });

  it("uses the movie title for an open movie-detail view", () => {
    const lobby = lobbyToView(lobbyState({ status: "playing" }));
    const metadata = lobbyPageMetadata(lobby, 1);

    expect(metadata.title).toBe("Inception");
    expect(metadata.description).toContain("Inception");
    expect(metadata.description).toContain("Friday Film Club");
    expect(metadata.noindex).toBe(true);
  });
});

describe("routeFallbackMetadata", () => {
  it("maps every app route definition to unique route-appropriate metadata", () => {
    const samplePaths: Record<string, string> = {
      home: "/",
      group: "/groups/crew-1",
      lobby: "/lobby/room-1",
      groupJoin: "/join/group/token",
      join: "/join/lobby-1",
      notFound: "/not-a-page",
    };
    const expectedTitles: Record<string, string> = {
      home: "Movie nights",
      groups: "Groups",
      group: "Group",
      list: "My list",
      search: "Search",
      account: "Account",
      lobby: "Movie night",
      groupJoin: "Join a group",
      join: "Join a movie night",
      auth: "Sign in",
      login: "Sign in",
      about: "About & credits",
      privacy: "Privacy",
      terms: "Terms",
      verifyEmail: "Confirm email",
      forgotPassword: "Reset password",
      resetPassword: "Choose a new password",
      start: "Start a movie night",
      notFound: "Page not found",
    };
    const noindexRoutes = new Set([
      "account",
      "list",
      "lobby",
      "groupJoin",
      "join",
      "verifyEmail",
      "forgotPassword",
      "resetPassword",
      "notFound",
    ]);
    const routeNames = Object.keys(APP_ROUTE_PATHS);
    expect(Object.keys(expectedTitles).sort()).toEqual([...routeNames].sort());

    const descriptions = new Set<string>();
    for (const [name, pattern] of Object.entries(APP_ROUTE_PATHS)) {
      const path = samplePaths[name] ?? pattern;
      const metadata = routeFallbackMetadata(path);

      expect(metadata.title, name).toBe(expectedTitles[name]);
      expect(metadata.description, name).toBeTruthy();
      expect(metadata.description, name).not.toBe(metadataPolicy.defaultDescription);
      expect(Boolean(metadata.noindex), name).toBe(noindexRoutes.has(name));
      if (name !== "login") descriptions.add(metadata.description);
    }

    expect(descriptions.size).toBe(routeNames.length - 1);
  });

  it("keeps the movie detail fallback for a lobby film query", () => {
    const metadata = routeFallbackMetadata("/lobby/room-1", "?film=1");

    expect(metadata.title).toBe("Movie");
    expect(metadata.description).toMatch(/movie details/i);
    expect(metadata.noindex).toBe(true);
  });

  it("ignores a blank lobby film query", () => {
    const metadata = routeFallbackMetadata("/lobby/room-1", "?film=");

    expect(metadata.title).toBe("Movie night");
    expect(metadata.description).toMatch(/movie-night room/i);
    expect(metadata.noindex).toBe(true);
  });

  it("ignores a non-decimal lobby film query", () => {
    const metadata = routeFallbackMetadata("/lobby/room-1", "?film=0x10");

    expect(metadata.title).toBe("Movie night");
    expect(metadata.description).toMatch(/movie-night room/i);
    expect(metadata.noindex).toBe(true);
  });
});

describe("wpo expectations", () => {
  it("ties the WPO noindex route list to app metadata for every measured route", () => {
    const metadataByRoute: Record<string, { noindex?: boolean }> = {
      "verify-email": routeFallbackMetadata("/verify-email"),
      account: routeFallbackMetadata("/account"),
      auth: routeFallbackMetadata("/auth"),
      about: routeFallbackMetadata("/about"),
      home: routeFallbackMetadata("/"),
      group: routeFallbackMetadata("/groups/crew-1"),
      "lobby-playing": lobbyPageMetadata(lobbyToView(lobbyState({ status: "playing" })), null),
      "lobby-final": lobbyPageMetadata(lobbyToView(lobbyState({ status: "final_round" })), null),
      "lobby-winner": lobbyPageMetadata(lobbyToView(lobbyState({ status: "finished" })), null),
      "lobby-waiting": lobbyPageMetadata(lobbyToView(lobbyState({ status: "ready" })), null),
    };
    const fromMetadata = Object.entries(metadataByRoute)
      .filter(([, metadata]) => metadata.noindex === true)
      .map(([route]) => route)
      .sort();

    expect([...wpoExpectations.noindexRoutes].sort()).toEqual(fromMetadata);
    expect(fromMetadata).toEqual([
      "account",
      "lobby-final",
      "lobby-playing",
      "lobby-waiting",
      "lobby-winner",
      "verify-email",
    ]);
  });
});

describe("filmParamId", () => {
  it("parses positive decimal film queries from strings and URLSearchParams", () => {
    expect(filmParamId("?film=1")).toBe(1);
    expect(filmParamId("film=42")).toBe(42);
    expect(filmParamId("?film=%2042%20")).toBe(42);
    expect(filmParamId(new URLSearchParams("?film=42"))).toBe(42);
    expect(filmParamId("?film=9007199254740991")).toBe(9007199254740991);
    expect(filmParamId(new URLSearchParams("?film=9007199254740991"))).toBe(9007199254740991);
    expect(filmParamId("?film=+42")).toBe(42);
  });

  it("rejects an encoded plus sign in the film query", () => {
    expect(filmParamId("?film=%2B42")).toBeNull();
    expect(filmParamId(new URLSearchParams({ film: "+42" }))).toBeNull();
  });

  it("treats non-integer, non-positive and non-decimal film queries as null", () => {
    expect(filmParamId("?film=1.5")).toBeNull();
    expect(filmParamId("?film=0")).toBeNull();
    expect(filmParamId("?film=-3")).toBeNull();
    expect(filmParamId("?film=1e3")).toBeNull();
    expect(filmParamId("?film=0x10")).toBeNull();
    expect(filmParamId("?film=9007199254740992")).toBeNull();
  });

  it("treats blank, invalid and absent film queries as null", () => {
    expect(filmParamId("?film=")).toBeNull();
    expect(filmParamId("?film=%20")).toBeNull();
    expect(filmParamId("?film=abc")).toBeNull();
    expect(filmParamId("")).toBeNull();
    expect(filmParamId(new URLSearchParams({ film: "" }))).toBeNull();
    expect(filmParamId(new URLSearchParams())).toBeNull();
  });
});
