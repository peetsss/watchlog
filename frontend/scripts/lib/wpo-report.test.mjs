import { describe, expect, it } from "vitest";
import {
  assembleWpoReport,
  buildRouteChecks,
  buildUniqueRouteChecks,
  runRouteAttempts,
} from "./wpo-report.mjs";

const route = { key: "account", path: "/account" };

const measurement = (overrides = {}) => ({
  lcpMs: 900,
  lcpEntry: { tag: "H1", className: "", src: null, loading: null, fetchPriority: null },
  cls: 0.001,
  loadMs: 1200,
  lcpPreloaded: false,
  preloadLinks: [],
  strayPreloads: [],
  images: [],
  eagerImages: [],
  originalUrls: [],
  metadata: {
    title: "Account · watchlog",
    description: "Manage your watchlog account.",
    robots: "noindex",
    canonical: null,
    ogUrl: null,
  },
  fps: null,
  ...overrides,
});

const lcpCheck = (checks, profileName = "mobile", routeKey = "account") =>
  checks.find((check) => check.name === `${profileName} ${routeKey} LCP <= 2500ms`);

describe("runRouteAttempts", () => {
  it("records a first-attempt pass and builds route checks with attempts", async () => {
    let calls = 0;
    const first = measurement();
    const { record, checks } = await runRouteAttempts({
      route,
      profileName: "mobile",
      measureRoute: async () => {
        calls += 1;
        return first;
      },
    });

    expect(calls).toBe(1);
    expect(record).toMatchObject({
      profile: "mobile",
      route: "account",
      attempts: 1,
      chosenAttempt: 1,
      lcpMs: 900,
      cls: 0.001,
      metadata: first.metadata,
    });
    expect(record.samples).toEqual([{ attempt: 1, status: "chosen", ...first }]);
    expect(lcpCheck(checks)).toEqual({
      name: "mobile account LCP <= 2500ms",
      ok: true,
      detail: "900ms H1. (attempts: 1)",
    });
  });

  it("retries a missed route once and records the passing retry", async () => {
    const measurements = [measurement({ lcpMs: 2600 }), measurement({ lcpMs: 1800, cls: 0.002 })];
    let calls = 0;
    const { record, checks } = await runRouteAttempts({
      route,
      profileName: "mobile",
      measureRoute: async () => {
        const next = measurements[calls];
        calls += 1;
        return next;
      },
    });

    expect(calls).toBe(2);
    expect(record.attempts).toBe(2);
    expect(record.chosenAttempt).toBe(2);
    expect(record.lcpMs).toBe(1800);
    expect(record.cls).toBe(0.002);
    expect(record.samples.map((sample) => sample.status)).toEqual(["failed", "chosen"]);
    expect(record.samples.map((sample) => sample.lcpMs)).toEqual([2600, 1800]);
    expect(lcpCheck(checks)).toEqual({
      name: "mobile account LCP <= 2500ms",
      ok: true,
      detail: "1800ms H1. (attempts: 2)",
    });
  });

  it("keeps both failed samples and the first measurement as diagnostics when the retry misses", async () => {
    const measurements = [measurement({ lcpMs: 2600 }), measurement({ lcpMs: 2700 })];
    let calls = 0;
    const { record, checks } = await runRouteAttempts({
      route,
      profileName: "mobile",
      measureRoute: async () => {
        const next = measurements[calls];
        calls += 1;
        return next;
      },
    });

    expect(calls).toBe(2);
    expect(record.attempts).toBe(2);
    expect(record.chosenAttempt).toBeNull();
    expect(record.lcpMs).toBe(2600);
    expect(record.samples.map((sample) => sample.status)).toEqual(["failed", "failed"]);
    expect(record.samples.map((sample) => sample.lcpMs)).toEqual([2600, 2700]);
    expect(lcpCheck(checks)).toEqual({
      name: "mobile account LCP <= 2500ms",
      ok: false,
      detail: "2600ms H1. (attempts: 2)",
    });
  });
});

const fpsRoute = { key: "lobby-waiting", path: "/lobby/waiting", fps: true };

const fpsMeasurement = (fpsOverrides = {}) => {
  const scroll = {
    medianFps: 60,
    passes: [{ fps: 60, scrollDeltaPx: 600 }, { fps: 60 }, { fps: 60 }],
    scrollRangePx: 1400,
    scrollDeltaPx: 600,
    target: "document",
    spacerUsed: true,
    ...fpsOverrides.scroll,
  };
  return measurement({
    metadata: {
      title: "Waiting room · watchlog",
      description: "Pick a film with your group in the waiting room.",
      robots: "noindex",
      canonical: null,
      ogUrl: null,
    },
    fps: {
      idle: {
        medianFps: 60,
        passes: [{ fps: 60 }, { fps: 60 }, { fps: 60 }],
        ...fpsOverrides.idle,
      },
      scroll,
    },
  });
};

const checkNamed = (checks, suffix) => checks.find((entry) => entry.name === `mobile ${suffix}`);

describe("buildRouteChecks", () => {
  it("builds the current check names and order for a noindex route", () => {
    const checks = buildRouteChecks({
      profileName: "mobile",
      route,
      measured: measurement(),
      attempts: 1,
    });

    expect(checks.map((check) => check.name)).toEqual([
      "mobile account LCP <= 2500ms",
      "mobile account CLS <= 0.05",
      "mobile account has no /original/ TMDB image URLs",
      "mobile account image preloads are restricted to the final/winner LCP backdrop",
      "mobile account eager or high images are LCP or priority content posters",
      "mobile account non-backdrop images respect the image priority policy",
      "mobile account title and description are route-specific",
      "mobile account is noindex without canonical or og:url",
    ]);
    expect(checks.every((check) => check.ok)).toBe(true);
  });

  it("adds FPS and scroll verification checks when measurements include fps", () => {
    const checks = buildRouteChecks({
      profileName: "mobile",
      route: fpsRoute,
      measured: fpsMeasurement(),
      attempts: 2,
    });

    expect(checks.map((check) => check.name).slice(-3)).toEqual([
      "mobile lobby-waiting idle FPS >= 55",
      "mobile lobby-waiting scroll FPS >= 55",
      "mobile lobby-waiting scroll pass verified range and delta",
    ]);
    expect(checks.filter((check) => check.ok)).toHaveLength(checks.length);
    expect(lcpCheck(checks, "mobile", "lobby-waiting")?.detail).toBe("900ms H1. (attempts: 2)");
  });

  it.each([
    ["idle FPS below target", { idle: { medianFps: 54 } }, "lobby-waiting idle FPS >= 55"],
    ["scroll FPS below target", { scroll: { medianFps: 54 } }, "lobby-waiting scroll FPS >= 55"],
    [
      "zero scroll range",
      { scroll: { scrollRangePx: 0 } },
      "lobby-waiting scroll pass verified range and delta",
    ],
    [
      "zero scroll delta",
      { scroll: { scrollDeltaPx: 0 } },
      "lobby-waiting scroll pass verified range and delta",
    ],
  ])("fails the %s check", (_label, fpsOverrides, suffix) => {
    const checks = buildRouteChecks({
      profileName: "mobile",
      route: fpsRoute,
      measured: fpsMeasurement(fpsOverrides),
      attempts: 1,
    });

    expect(checkNamed(checks, suffix)?.ok).toBe(false);
  });

  it.each([
    { key: "home", path: "/", expectedPath: "/" },
    { key: "group", path: "/groups/friday-film-club", expectedPath: "/groups/friday-film-club" },
    { key: "auth", path: "/auth", expectedPath: "/auth" },
    { key: "about", path: "/about", expectedPath: "/about" },
  ])("checks indexable canonical and og:url for $key", ({ key, path, expectedPath }) => {
    const expectedUrl = `https://watchlog.org${expectedPath}`;
    const metadata = {
      title: `${key} · watchlog`,
      description: `${key} route description.`,
      robots: null,
      canonical: expectedUrl,
      ogUrl: expectedUrl,
    };
    const routeCase = { key, path };
    const suffix = `${key} is indexable with canonical and og:url on the route`;

    const passing = buildRouteChecks({
      profileName: "mobile",
      route: routeCase,
      measured: measurement({ metadata }),
      attempts: 1,
    });
    expect(checkNamed(passing, suffix)).toMatchObject({ ok: true });

    const failing = buildRouteChecks({
      profileName: "mobile",
      route: routeCase,
      measured: measurement({
        metadata: { ...metadata, canonical: "https://watchlog.org/elsewhere" },
      }),
      attempts: 1,
    });
    expect(checkNamed(failing, suffix)?.ok).toBe(false);
  });

  it.each([
    {
      key: "lobby-final",
      path: "/lobby/final",
      lcpEntry: {
        tag: "IMG",
        className: "room-backdrop-image",
        src: "https://image.tmdb.org/t/p/w1280/backdrop.jpg",
        loading: "eager",
        fetchPriority: "high",
      },
    },
    {
      key: "lobby-winner",
      path: "/lobby/winner",
      lcpEntry: {
        tag: "IMG",
        className: "room-backdrop-image",
        src: "https://image.tmdb.org/t/p/w1280/backdrop.jpg",
        loading: "eager",
        fetchPriority: "high",
      },
    },
  ])(
    "checks the $key LCP backdrop is preloaded, eager and high priority",
    ({ key, path, lcpEntry }) => {
      const routeCase = { key, path };
      const suffix = `${key} LCP backdrop is preloaded, eager and high priority`;
      const base = {
        lcpEntry,
        lcpPreloaded: true,
        preloadLinks: [{ href: lcpEntry.src, srcSet: "" }],
      };

      const passing = buildRouteChecks({
        profileName: "mobile",
        route: routeCase,
        measured: measurement(base),
        attempts: 1,
      });
      expect(checkNamed(passing, suffix)?.ok).toBe(true);

      for (const failingCase of [
        { lcpPreloaded: false },
        { lcpEntry: { ...lcpEntry, loading: "lazy" } },
        { lcpEntry: { ...lcpEntry, fetchPriority: "low" } },
        { lcpEntry: { tag: "H1", className: "", src: null } },
      ]) {
        const failing = buildRouteChecks({
          profileName: "mobile",
          route: routeCase,
          measured: measurement({ ...base, ...failingCase }),
          attempts: 1,
        });
        expect(checkNamed(failing, suffix)?.ok).toBe(false);
      }
    },
  );
});

describe("buildUniqueRouteChecks", () => {
  const profiles = [{ name: "mobile" }, { name: "desktop" }];
  const result = (profile, routeKey, title, description) => ({
    profile,
    route: routeKey,
    metadata: { title, description },
  });
  const uniqueResults = [
    result("mobile", "home", "Home · watchlog", "Home description."),
    result("mobile", "account", "Account · watchlog", "Account description."),
    result("desktop", "home", "Home · watchlog", "Home description."),
  ];

  it("passes when titles and descriptions are unique within each profile", () => {
    const checks = buildUniqueRouteChecks(uniqueResults, profiles);

    expect(checks).toEqual([
      { name: "mobile route titles are unique", ok: true, detail: "[]" },
      { name: "mobile route descriptions are unique", ok: true, detail: "[]" },
      { name: "desktop route titles are unique", ok: true, detail: "[]" },
      { name: "desktop route descriptions are unique", ok: true, detail: "[]" },
    ]);
  });

  it("fails the title check when a profile repeats a title", () => {
    const checks = buildUniqueRouteChecks(
      [...uniqueResults, result("mobile", "auth", "Home · watchlog", "Auth description.")],
      profiles,
    );

    expect(checks[0]).toEqual({
      name: "mobile route titles are unique",
      ok: false,
      detail: JSON.stringify(["Home · watchlog"]),
    });
    expect(checks[1].ok).toBe(true);
  });

  it("fails the description check when a profile repeats a description", () => {
    const checks = buildUniqueRouteChecks(
      [...uniqueResults, result("mobile", "auth", "Auth · watchlog", "Home description.")],
      profiles,
    );

    expect(checks[0].ok).toBe(true);
    expect(checks[1]).toEqual({
      name: "mobile route descriptions are unique",
      ok: false,
      detail: JSON.stringify(["Home description."]),
    });
  });
});

describe("assembleWpoReport", () => {
  it("assembles the report with the existing shape, fields and route count", () => {
    const results = [
      { profile: "mobile", route: "account", attempts: 1, chosenAttempt: 1 },
      { profile: "desktop", route: "home", attempts: 2, chosenAttempt: 2 },
    ];
    const checks = [
      { name: "mobile account LCP <= 2500ms", ok: true, detail: "900ms H1. (attempts: 1)" },
    ];

    const report = assembleWpoReport({
      base: "http://127.0.0.1:8002",
      entryScript: "/assets/index-abc123.js",
      results,
      checks,
      generatedAt: "2026-12-19T15:00:00.000Z",
    });

    expect(report).toEqual({
      generatedAt: "2026-12-19T15:00:00.000Z",
      base: "http://127.0.0.1:8002",
      productionBuild: { entryScript: "/assets/index-abc123.js" },
      profile: {
        mobile:
          "390x844 DPR2, 4x CPU throttle, Slow 4G 150ms RTT / 1.6 Mbps down / 750 Kbps up, API-served production build",
        desktop: "1440x900 DPR1, no CPU or network throttle, API-served production build",
      },
      targets: { lcpMs: 2500, cls: 0.05, fps: 55 },
      routes: 2,
      results,
      checks,
    });
  });
});
