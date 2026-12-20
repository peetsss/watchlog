import { matchPath } from "react-router-dom";
import { describe, expect, it } from "vitest";
import spaRoutes from "../../../app/spa_routes.json";
import { APP_ROUTE_PATHS, homeChunksForSession, matchAppRoute, routeChunksFor } from "./app-routes";
import spaRouteCases from "./spa-route-cases.json";
import { isSpaRoute } from "./spa-routes";

const appPatterns = Object.values(APP_ROUTE_PATHS).filter((path) => path !== "*");

describe("app route parity with the shared SPA policy", () => {
  it("routes every shared known path through an app route and prefetch loader", () => {
    for (const known of spaRouteCases.known_routes) {
      const path = known.length > 1 ? known.replace(/\/+$/, "") : known;
      expect(
        appPatterns.some((pattern) => matchPath(pattern, path) !== null),
        known,
      ).toBe(true);
      const chunks = routeChunksFor(known);
      if (known === "/") expect(chunks, known).toEqual([]);
      else expect(chunks.length, known).toBeGreaterThan(0);
    }
  });

  it("keeps every app route allowed by the shared SPA patterns and prefetch loaders", () => {
    for (const pattern of appPatterns) {
      const sample = pattern.replace(/:[^/]+/g, "sample");
      if (sample !== "/") expect(isSpaRoute(sample), pattern).toBe(true);
      if (sample === "/") expect(routeChunksFor(sample), pattern).toEqual([]);
      else expect(routeChunksFor(sample).length, pattern).toBeGreaterThan(0);
    }
  });

  it("selects home chunks from the session mode instead of downloading both pages", () => {
    expect(homeChunksForSession(undefined)).toEqual([]);
    expect(homeChunksForSession(null)).toEqual([]);
    expect(homeChunksForSession("member")).toEqual(["AppShell", "HubPage"]);
    expect(homeChunksForSession("guest")).toEqual(["LandingPage"]);
    expect(homeChunksForSession("anonymous")).toEqual(["LandingPage"]);
  });

  it("maps every app route to its prefetch policy and params", () => {
    const expected: [string, string, string | null, Record<string, string | undefined>][] = [
      ["/auth", "auth", null, {}],
      ["/login", "login", null, {}],
      ["/about", "about", null, {}],
      ["/privacy", "privacy", null, {}],
      ["/terms", "terms", null, {}],
      ["/verify-email", "verifyEmail", null, {}],
      ["/forgot-password", "forgotPassword", null, {}],
      ["/reset-password", "resetPassword", null, {}],
      ["/start", "start", null, {}],
      ["/", "home", "home", {}],
      ["/groups", "groups", null, {}],
      ["/groups/crew-1", "group", "group", { id: "crew-1" }],
      ["/groups/crew-1/", "group", "group", { id: "crew-1" }],
      ["/search", "search", null, {}],
      ["/account", "account", "account", {}],
      ["/lobby/room-1", "lobby", "lobby", { id: "room-1" }],
      ["/join/group/token", "groupJoin", null, { token: "token" }],
      ["/join/abc123", "join", null, { lobbyId: "abc123" }],
    ];
    for (const [path, name, prefetch, params] of expected) {
      expect(matchAppRoute(path), path).toMatchObject({ name, prefetch, params });
    }
  });

  it("maps every app route path to its exact prefetch chunks", () => {
    const expected: [string, string[]][] = [
      ["/", []],
      ["/auth", ["AuthPage"]],
      ["/login", ["AuthPage"]],
      ["/about", ["LegalPage"]],
      ["/privacy", ["LegalPage"]],
      ["/terms", ["LegalPage"]],
      ["/verify-email", ["EmailAuthPages"]],
      ["/forgot-password", ["EmailAuthPages"]],
      ["/reset-password", ["EmailAuthPages"]],
      ["/start", ["GuestStartPage"]],
      ["/groups", ["AppShell", "GroupsPage"]],
      ["/groups/crew", ["AppShell", "GroupPage"]],
      ["/search", ["AppShell", "SearchPage"]],
      ["/account", ["AppShell", "AccountPage"]],
      ["/lobby/abc", ["LobbyPage"]],
      ["/join/group/token", ["GroupJoinPage"]],
      ["/join/abc123", ["JoinPage"]],
    ];
    for (const [path, chunks] of expected) {
      expect(routeChunksFor(path), path).toEqual(chunks);
    }
  });

  it("covers every shared SPA pattern with a known route fixture", () => {
    for (const pattern of spaRoutes.patterns) {
      const matcher = new RegExp(`^(?:${pattern})$`);
      const covered = spaRouteCases.known_routes.some((route) =>
        matcher.test(route.replace(/^\/+|\/+$/g, "")),
      );
      expect(covered, pattern).toBe(true);
    }
  });
});
