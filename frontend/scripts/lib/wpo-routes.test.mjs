import { describe, expect, it } from "vitest";
import wpoExpectations from "./wpo-expectations.json" with { type: "json" };
import { allowsBackdropPreload, isIndexableWpoRoute } from "./wpo-policy.mjs";
import { buildRouteChecks } from "./wpo-report.mjs";
import { buildWpoRoutes, desktopWpoRoutes } from "./wpo-routes.mjs";

const fixtures = {
  playingId: "playing-id",
  finalId: "final-id",
  winnerId: "winner-id",
  waitingId: "waiting-id",
  groupId: "group-id",
};

const noindexRoutes = new Set(wpoExpectations.noindexRoutes);
const routes = buildWpoRoutes(fixtures);

const measurementFor = (route) => {
  const indexable = isIndexableWpoRoute(route.key);
  const expectedPath = route.key === "home" ? "/" : route.path;
  const expectedUrl = `https://watchlog.org${expectedPath}`;
  const backdrop = allowsBackdropPreload(route.key)
    ? {
        tag: "IMG",
        className: "room-backdrop-image",
        src: "https://image.tmdb.org/t/p/w1280/backdrop.jpg",
        loading: "eager",
        fetchPriority: "high",
      }
    : { tag: "H1", className: "", src: null, loading: null, fetchPriority: null };
  return {
    lcpMs: 900,
    lcpEntry: backdrop,
    cls: 0.001,
    loadMs: 1200,
    lcpPreloaded: allowsBackdropPreload(route.key),
    preloadLinks: allowsBackdropPreload(route.key) ? [{ href: backdrop.src, srcSet: "" }] : [],
    strayPreloads: [],
    images: [],
    eagerImages: allowsBackdropPreload(route.key)
      ? [{ src: backdrop.src, loading: "eager", fetchPriority: "high" }]
      : [],
    originalUrls: [],
    metadata: {
      title: `${route.key} · watchlog`,
      description: `${route.key} route description.`,
      robots: indexable ? null : "noindex",
      canonical: indexable ? expectedUrl : null,
      ogUrl: indexable ? expectedUrl : null,
    },
    fps: null,
  };
};

describe("wpo routes", () => {
  it("builds the exact measured mobile routes", () => {
    expect(routes).toEqual([
      { key: "verify-email", path: "/verify-email", selector: ".auth-page" },
      { key: "account", path: "/account", selector: ".account-page" },
      { key: "auth", path: "/auth", selector: ".auth-page", anonymous: true },
      { key: "about", path: "/about", selector: ".legal-page", anonymous: true },
      {
        key: "lobby-playing",
        path: "/lobby/playing-id",
        selector: ".reel-poster",
      },
      { key: "lobby-final", path: "/lobby/final-id", selector: ".premiere-final" },
      {
        key: "lobby-winner",
        path: "/lobby/winner-id",
        selector: ".premiere-winner",
      },
      {
        key: "lobby-waiting",
        path: "/lobby/waiting-id",
        selector: ".waiting-room",
        fps: true,
      },
      { key: "home", path: "/", selector: ".hub-page", fps: true },
      { key: "group", path: "/groups/group-id", selector: ".group-page" },
    ]);
  });

  it("builds the exact desktop subset", () => {
    expect(desktopWpoRoutes(routes).map((route) => route.key)).toEqual([
      "lobby-waiting",
      "home",
      "group",
    ]);
    expect(desktopWpoRoutes(routes)).toEqual(
      routes.filter((route) => ["home", "group", "lobby-waiting"].includes(route.key)),
    );
  });

  it("partitions every measured route into noindex or indexable", () => {
    const keys = routes.map((route) => route.key);
    expect(keys).toHaveLength(10);
    expect([...noindexRoutes].every((key) => keys.includes(key))).toBe(true);
    const noindexKeys = keys.filter((key) => noindexRoutes.has(key));
    const indexableKeys = keys.filter((key) => isIndexableWpoRoute(key));
    expect(noindexKeys.filter((key) => indexableKeys.includes(key))).toEqual([]);
    expect([...noindexKeys, ...indexableKeys].sort()).toEqual([...keys].sort());
    for (const key of keys) {
      expect(noindexRoutes.has(key), key).toBe(!isIndexableWpoRoute(key));
    }
  });

  it("matches backdrop preload classification to the final and winner routes", () => {
    expect(routes.map((route) => route.key).filter(allowsBackdropPreload)).toEqual([
      "lobby-final",
      "lobby-winner",
    ]);
  });

  it.each(routes)("wires metadata and backdrop checks for $key", (route) => {
    const measured = measurementFor(route);
    const checks = buildRouteChecks({
      profileName: "mobile",
      route,
      measured,
      attempts: 1,
    });
    const names = checks.map((check) => check.name);
    expect(
      checks.every((check) => check.ok),
      JSON.stringify(checks),
    ).toBe(true);
    expect(
      names.includes(`mobile ${route.key} is indexable with canonical and og:url on the route`),
    ).toBe(isIndexableWpoRoute(route.key));
    expect(names.includes(`mobile ${route.key} is noindex without canonical or og:url`)).toBe(
      noindexRoutes.has(route.key),
    );
    expect(
      names.includes(`mobile ${route.key} LCP backdrop is preloaded, eager and high priority`),
    ).toBe(allowsBackdropPreload(route.key));
  });
});
