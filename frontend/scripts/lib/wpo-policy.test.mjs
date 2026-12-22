import { describe, expect, it } from "vitest";
import {
  allowsBackdropPreload,
  chooseScrollTarget,
  eagerImagePolicyResult,
  evaluateProductionShell,
  imagePriorityPolicyResult,
  indexableMetadataPasses,
  isIndexableWpoRoute,
  lcpBackdropPriorityPasses,
  missesTargets,
  noindexMetadataPasses,
  preloadPolicyResult,
  routeSpecificMetadataPasses,
  scrollOffsetsForRange,
  scrollPassVerified,
  selectAttemptResult,
} from "./wpo-policy.mjs";

describe("evaluateProductionShell", () => {
  it("accepts the built hashed module script", () => {
    const result = evaluateProductionShell({
      origin: "http://127.0.0.1:8002/",
      html: '<html><head><script type="module" crossorigin src="/assets/index-AEoAhOGs.js"></script></head></html>',
    });

    expect(result).toEqual({
      ok: true,
      entryScript: "/assets/index-AEoAhOGs.js",
      error: null,
    });
  });

  it("rejects the Vite dev shell", () => {
    const result = evaluateProductionShell({
      origin: "http://localhost:5173",
      html: '<html><head><script type="module" src="/src/main.tsx"></script></head></html>',
    });

    expect(result.ok).toBe(false);
    expect(result.entryScript).toBeNull();
    expect(result.error).toContain("/src/main.tsx");
    expect(result.error).toContain("Production build guard failed");
  });

  it("rejects a shell without a module entry script", () => {
    const result = evaluateProductionShell({
      html: '<html><head><script src="/assets/index-abc123.js"></script></head><body></body></html>',
    });

    expect(result.ok).toBe(false);
    expect(result.entryScript).toBeNull();
    expect(result.error).toContain("no module script");
  });

  it("rejects an HTTP error response", () => {
    const result = evaluateProductionShell({
      origin: "http://127.0.0.1:8002",
      status: 503,
      ok: false,
      html: "unavailable",
    });

    expect(result.ok).toBe(false);
    expect(result.error).toContain("HTTP 503");
  });

  it("rejects a network failure", () => {
    const result = evaluateProductionShell({
      origin: "http://127.0.0.1:8002",
      networkError: "connect ECONNREFUSED 127.0.0.1:8002",
    });

    expect(result.ok).toBe(false);
    expect(result.error).toContain("did not answer");
    expect(result.error).toContain("ECONNREFUSED");
  });
});

describe("route classification helpers", () => {
  it("allows backdrop preload only on final and winner routes", () => {
    expect(allowsBackdropPreload("lobby-final")).toBe(true);
    expect(allowsBackdropPreload("lobby-winner")).toBe(true);
    for (const key of ["home", "group", "auth", "about", "lobby-playing", "lobby-waiting"]) {
      expect(allowsBackdropPreload(key)).toBe(false);
    }
  });

  it("marks home, group, auth and about as indexable WPO routes", () => {
    for (const key of ["home", "group", "auth", "about"]) {
      expect(isIndexableWpoRoute(key)).toBe(true);
    }
    for (const key of ["account", "lobby-final", "lobby-winner", "lobby-waiting", "verify-email"]) {
      expect(isIndexableWpoRoute(key)).toBe(false);
    }
  });
});

describe("missesTargets", () => {
  const route = { key: "lobby-waiting", fps: true };
  const scroll = {
    medianFps: 60,
    scrollRangePx: 1400,
    scrollDeltaPx: 600,
    target: "document",
    spacerUsed: true,
  };
  const passing = {
    lcpMs: 1200,
    cls: 0.01,
    originalUrls: [],
    fps: { idle: { medianFps: 60 }, scroll },
  };

  it("passes a measurement that meets every target with a verified scroll pass", () => {
    expect(missesTargets(route, passing)).toBe(false);
    expect(scrollPassVerified(scroll)).toBe(true);
  });

  it("misses when the scroll pass had no range or delta", () => {
    expect(
      missesTargets(route, {
        ...passing,
        fps: { ...passing.fps, scroll: { ...scroll, scrollRangePx: 0 } },
      }),
    ).toBe(true);
    expect(
      missesTargets(route, {
        ...passing,
        fps: { ...passing.fps, scroll: { ...scroll, scrollDeltaPx: 0 } },
      }),
    ).toBe(true);
    expect(scrollPassVerified({ ...scroll, scrollDeltaPx: 0 })).toBe(false);
  });

  it("misses when idle or scroll FPS is below target", () => {
    expect(
      missesTargets(route, { ...passing, fps: { ...passing.fps, idle: { medianFps: 42 } } }),
    ).toBe(true);
    expect(
      missesTargets(route, {
        ...passing,
        fps: { ...passing.fps, scroll: { ...scroll, medianFps: 54.9 } },
      }),
    ).toBe(true);
  });

  it("misses when LCP, CLS or original TMDB URLs break the targets", () => {
    expect(missesTargets(route, { ...passing, lcpMs: 2501 })).toBe(true);
    expect(missesTargets(route, { ...passing, lcpMs: 0 })).toBe(true);
    expect(missesTargets(route, { ...passing, cls: 0.051 })).toBe(true);
    expect(missesTargets(route, { ...passing, cls: -0.01 })).toBe(true);
    expect(
      missesTargets(route, { ...passing, originalUrls: [{ source: "img", url: "/original/" }] }),
    ).toBe(true);
  });

  it.each([
    ["missing LCP", { ...passing, lcpMs: undefined }],
    ["NaN LCP", { ...passing, lcpMs: Number.NaN }],
    ["missing CLS", { ...passing, cls: undefined }],
    ["NaN CLS", { ...passing, cls: Number.NaN }],
    ["missing idle FPS", { ...passing, fps: { ...passing.fps, idle: {} } }],
    ["NaN idle FPS", { ...passing, fps: { ...passing.fps, idle: { medianFps: Number.NaN } } }],
    [
      "missing scroll FPS",
      { ...passing, fps: { ...passing.fps, scroll: { ...scroll, medianFps: undefined } } },
    ],
    ["absent scroll FPS", { ...passing, fps: { ...passing.fps, scroll: undefined } }],
    [
      "NaN scroll FPS",
      { ...passing, fps: { ...passing.fps, scroll: { ...scroll, medianFps: Number.NaN } } },
    ],
  ])("misses when %s is invalid", (_label, measurement) => {
    expect(missesTargets(route, measurement)).toBe(true);
  });

  it("ignores FPS fields on non-FPS routes", () => {
    expect(missesTargets({ key: "account", fps: false }, { ...passing, fps: null })).toBe(false);
  });
});

describe("chooseScrollTarget", () => {
  it("prefers a positive lobby-shell range over the document range", () => {
    expect(chooseScrollTarget({ lobbyShellRangePx: 300, documentRangePx: 900 })).toBe(
      "lobby-shell",
    );
  });

  it("uses the document range when the lobby shell cannot scroll", () => {
    expect(chooseScrollTarget({ lobbyShellRangePx: 0, documentRangePx: 511 })).toBe("document");
    expect(chooseScrollTarget({ lobbyShellRangePx: -1, documentRangePx: 84 })).toBe("document");
    expect(chooseScrollTarget({ lobbyShellRangePx: Number.NaN, documentRangePx: 84 })).toBe(
      "document",
    );
  });

  it("returns null when neither range is finite and positive", () => {
    expect(chooseScrollTarget({ lobbyShellRangePx: 0, documentRangePx: 0 })).toBeNull();
    expect(chooseScrollTarget({ lobbyShellRangePx: -10, documentRangePx: -1 })).toBeNull();
    expect(
      chooseScrollTarget({
        lobbyShellRangePx: Number.NaN,
        documentRangePx: Number.POSITIVE_INFINITY,
      }),
    ).toBeNull();
    expect(chooseScrollTarget({})).toBeNull();
  });
});

describe("scrollOffsetsForRange", () => {
  const observedDelta = (offsets) => Math.max(...offsets) - Math.min(...offsets);

  it("produces a deterministic nonzero scroll delta for small and typical ranges", () => {
    const ranges = [...Array.from({ length: 11 }, (_, index) => index + 1), 84, 511, 1440];
    for (const range of ranges) {
      const offsets = scrollOffsetsForRange(range, 180);
      expect(offsets, `range ${range}`).toHaveLength(180);
      expect(observedDelta(offsets), `range ${range}`).toBeGreaterThan(0);
      expect(offsets.every((offset) => offset >= 0 && offset <= range)).toBe(true);
      expect(scrollOffsetsForRange(range, 180)).toEqual(offsets);
    }
  });

  it("caps the step at 12px and wraps through zero", () => {
    expect(scrollOffsetsForRange(84, 9)).toEqual([12, 24, 36, 48, 60, 72, 84, 0, 12]);
    expect(scrollOffsetsForRange(1440, 3)).toEqual([12, 24, 36]);
  });

  it("returns all-zero offsets for zero or invalid ranges", () => {
    for (const range of [0, Number.NaN]) {
      const offsets = scrollOffsetsForRange(range, 24);
      expect(offsets).toHaveLength(24);
      expect(offsets.every((offset) => offset === 0)).toBe(true);
    }
  });
});

describe("selectAttemptResult", () => {
  const failingFps = {
    lcpMs: 900,
    cls: 0.01,
    originalUrls: [],
    fps: {
      idle: { medianFps: 60 },
      scroll: { medianFps: 60, scrollRangePx: 0, scrollDeltaPx: 0 },
    },
  };
  const passing = {
    lcpMs: 2000,
    cls: 0.01,
    originalUrls: [],
    fps: {
      idle: { medianFps: 60 },
      scroll: { medianFps: 60, scrollRangePx: 800, scrollDeltaPx: 500 },
    },
  };

  it("returns an empty result when no measurements were taken", () => {
    expect(selectAttemptResult([], () => false)).toEqual({
      attempts: 0,
      chosenAttempt: null,
      measured: null,
      samples: [],
    });
  });

  it("chooses the first attempt when it passes", () => {
    const result = selectAttemptResult([passing], () => false);

    expect(result.chosenAttempt).toBe(1);
    expect(result.attempts).toBe(1);
    expect(result.measured).toBe(passing);
    expect(result.samples).toHaveLength(1);
    expect(result.samples[0]).toMatchObject({ attempt: 1, status: "chosen", lcpMs: 2000 });
  });

  it("chooses a passing retry and keeps the failed first sample", () => {
    const result = selectAttemptResult([failingFps, passing], (sample) => sample.lcpMs !== 2000);

    expect(result.chosenAttempt).toBe(2);
    expect(result.attempts).toBe(2);
    expect(result.measured).toBe(passing);
    expect(result.samples.map((sample) => sample.status)).toEqual(["failed", "chosen"]);
    expect(result.samples[0]).toMatchObject({ attempt: 1, lcpMs: 900 });
    expect(result.samples[1]).toMatchObject({ attempt: 2, lcpMs: 2000 });
  });

  it("keeps both failed samples and the first sample as diagnostics when both attempts miss", () => {
    const second = { ...failingFps, lcpMs: 2400 };
    const result = selectAttemptResult([failingFps, second], () => true);

    expect(result.chosenAttempt).toBeNull();
    expect(result.attempts).toBe(2);
    expect(result.measured).toBe(failingFps);
    expect(result.samples.map((sample) => sample.status)).toEqual(["failed", "failed"]);
    expect(result.samples.map((sample) => sample.lcpMs)).toEqual([900, 2400]);
  });
});

describe("preloadPolicyResult", () => {
  const backdropLcp = {
    tag: "IMG",
    className: "room-backdrop-image",
    src: "https://image.tmdb.org/t/p/w1280/backdrop.jpg",
  };
  const backdropPreload = {
    href: backdropLcp.src,
    srcSet: "",
  };
  const headingLcp = { tag: "H1", className: "", src: null };

  it("classifies final and winner backdrop preloads as allowed with an LCP backdrop", () => {
    for (const routeKey of ["lobby-final", "lobby-winner"]) {
      const result = preloadPolicyResult({
        routeKey,
        preloadLinks: [backdropPreload],
        strayPreloads: [],
        lcpEntry: backdropLcp,
        lcpPreloaded: true,
      });
      expect(result).toEqual({
        ok: true,
        allowsBackdropPreload: true,
        lcpIsBackdrop: true,
      });
    }
  });

  it("rejects missing, stray or non-backdrop preloads on final and winner routes", () => {
    const base = {
      routeKey: "lobby-final",
      preloadLinks: [backdropPreload],
      strayPreloads: [],
      lcpEntry: backdropLcp,
      lcpPreloaded: true,
    };
    expect(preloadPolicyResult({ ...base, preloadLinks: [], lcpPreloaded: false })).toMatchObject({
      ok: false,
      allowsBackdropPreload: true,
      lcpIsBackdrop: true,
    });
    expect(preloadPolicyResult({ ...base, strayPreloads: [{ href: "other.jpg" }] }).ok).toBe(false);
    expect(preloadPolicyResult({ ...base, lcpEntry: headingLcp })).toEqual({
      ok: false,
      allowsBackdropPreload: true,
      lcpIsBackdrop: false,
    });
    expect(
      preloadPolicyResult({
        ...base,
        lcpEntry: { ...backdropLcp, className: "movie-poster" },
      }),
    ).toMatchObject({ ok: false, lcpIsBackdrop: false });
    expect(preloadPolicyResult({ ...base, lcpPreloaded: false }).ok).toBe(false);
  });

  it("allows no preloads on content routes and rejects any preload or stray preload", () => {
    const base = {
      routeKey: "home",
      preloadLinks: [],
      strayPreloads: [],
      lcpEntry: headingLcp,
      lcpPreloaded: false,
    };
    expect(preloadPolicyResult(base)).toEqual({
      ok: true,
      allowsBackdropPreload: false,
      lcpIsBackdrop: false,
    });
    expect(
      preloadPolicyResult({ ...base, routeKey: "lobby-playing", preloadLinks: [backdropPreload] })
        .ok,
    ).toBe(false);
    expect(preloadPolicyResult({ ...base, strayPreloads: [{ href: "other.jpg" }] }).ok).toBe(false);
  });
});

describe("eagerImagePolicyResult", () => {
  const lcpImage = {
    tag: "IMG",
    className: "room-backdrop-image",
    src: "https://image.tmdb.org/t/p/w1280/backdrop.jpg",
  };

  it("classifies eager or high images relative to the LCP image", () => {
    const backdrop = { src: lcpImage.src, loading: "eager", fetchPriority: "high" };
    expect(eagerImagePolicyResult({ lcpEntry: lcpImage, eagerImages: [backdrop] })).toEqual({
      ok: true,
      lcpImageSrc: lcpImage.src,
      offLcpEager: [],
    });
    expect(eagerImagePolicyResult({ lcpEntry: { tag: "H1", src: null }, eagerImages: [] })).toEqual(
      {
        ok: true,
        lcpImageSrc: null,
        offLcpEager: [],
      },
    );
  });

  it("reports every off-LCP eager or high image", () => {
    const poster = { src: "https://image.tmdb.org/t/p/w342/poster.jpg" };
    const headingResult = eagerImagePolicyResult({
      lcpEntry: { tag: "H1", src: null },
      eagerImages: [poster],
    });
    expect(headingResult).toEqual({
      ok: false,
      lcpImageSrc: null,
      offLcpEager: [poster],
    });
    const lcpResult = eagerImagePolicyResult({
      lcpEntry: lcpImage,
      eagerImages: [{ src: lcpImage.src }, poster],
    });
    expect(lcpResult).toEqual({
      ok: false,
      lcpImageSrc: lcpImage.src,
      offLcpEager: [poster],
    });
    const nullSrc = { src: null };
    expect(eagerImagePolicyResult({ lcpEntry: lcpImage, eagerImages: [nullSrc] })).toEqual({
      ok: false,
      lcpImageSrc: lcpImage.src,
      offLcpEager: [nullSrc],
    });
  });

  it("allows explicit eager/high content posters off the LCP path", () => {
    const poster = {
      context: "movie-poster",
      loading: "eager",
      fetchPriority: "high",
      src: "https://image.tmdb.org/t/p/w342/poster.jpg",
    };
    const headingLcp = { tag: "H1", src: null };
    expect(
      eagerImagePolicyResult({
        routeKey: "home",
        lcpEntry: headingLcp,
        eagerImages: [poster],
      }),
    ).toEqual({
      ok: true,
      lcpImageSrc: null,
      offLcpEager: [],
    });
    const nonPoster = {
      context: "watch-provider",
      loading: "eager",
      fetchPriority: "high",
      src: "https://example.com/logo.jpg",
    };
    expect(
      eagerImagePolicyResult({
        routeKey: "home",
        lcpEntry: headingLcp,
        eagerImages: [nonPoster],
      }),
    ).toMatchObject({ ok: false, offLcpEager: [nonPoster] });
    const extraPoster = {
      ...poster,
      src: "https://image.tmdb.org/t/p/w342/extra.jpg",
    };
    expect(
      eagerImagePolicyResult({
        routeKey: "home",
        lcpEntry: headingLcp,
        eagerImages: [poster, extraPoster],
      }),
    ).toMatchObject({ ok: false, offLcpEager: [extraPoster] });
    expect(eagerImagePolicyResult({ lcpEntry: headingLcp, eagerImages: [poster] })).toMatchObject({
      ok: false,
      offLcpEager: [poster],
    });
  });
});

describe("imagePriorityPolicyResult", () => {
  const lazyLow = (context) => ({ context, loading: "lazy", fetchPriority: "low" });
  const backdrop = {
    context: "room-backdrop-image",
    loading: "eager",
    fetchPriority: "high",
  };
  const posterContexts = [
    "movie-poster",
    "reel-poster",
    "reel-bg",
    "premiere-poster",
    "premiere-winner-poster",
  ];

  it("allows the eager final/winner backdrop and lazy/low posters", () => {
    for (const routeKey of ["lobby-final", "lobby-winner"]) {
      const result = imagePriorityPolicyResult({
        routeKey,
        images: [backdrop, ...posterContexts.map(lazyLow)],
      });
      expect(result.ok, routeKey).toBe(true);
      expect(result.disallowedPriority, routeKey).toEqual([]);
      expect(
        result.posterImages.map((image) => image.context),
        routeKey,
      ).toEqual(posterContexts);
    }
    const home = imagePriorityPolicyResult({
      routeKey: "home",
      images: posterContexts.map(lazyLow),
    });
    expect(home).toMatchObject({ ok: true, disallowedPriority: [] });
    expect(home.posterImages).toHaveLength(posterContexts.length);
  });

  it("allows explicit eager/high posters only on configured routes and limits", () => {
    for (const [routeKey, context] of [
      ["home", "movie-poster"],
      ["group", "movie-poster"],
      ["search", "movie-poster"],
      ["lobby-playing", "reel-poster"],
      ["lobby-final", "premiere-poster"],
      ["lobby-winner", "premiere-winner-poster"],
    ]) {
      const priorityPoster = {
        context,
        loading: "eager",
        fetchPriority: "high",
      };
      const result = imagePriorityPolicyResult({
        routeKey,
        images: [priorityPoster, lazyLow("movie-poster")],
      });
      expect(result.ok, `${routeKey}:${context}`).toBe(true);
      expect(result.disallowedPriority, `${routeKey}:${context}`).toEqual([]);
    }
    const overflow = Array.from({ length: 4 }, () => ({
      context: "movie-poster",
      loading: "eager",
      fetchPriority: "high",
    }));
    const overflowResult = imagePriorityPolicyResult({ routeKey: "group", images: overflow });
    expect(overflowResult.ok).toBe(false);
    expect(overflowResult.disallowedPriority).toHaveLength(1);
    const wrongRoute = imagePriorityPolicyResult({
      routeKey: "home",
      images: [
        {
          context: "premiere-winner-poster",
          loading: "eager",
          fetchPriority: "high",
        },
      ],
    });
    expect(wrongRoute.ok).toBe(false);
    const decorative = {
      context: "reel-bg",
      loading: "eager",
      fetchPriority: "high",
    };
    expect(imagePriorityPolicyResult({ routeKey: "home", images: [decorative] }).ok).toBe(false);
  });

  it("rejects non-backdrop eager or high images on every route", () => {
    const playing = imagePriorityPolicyResult({
      routeKey: "lobby-playing",
      images: [backdrop, lazyLow("reel-poster")],
    });
    expect(playing.ok).toBe(false);
    expect(playing.disallowedPriority).toEqual([backdrop]);
    const home = imagePriorityPolicyResult({
      routeKey: "home",
      images: [{ context: "other", loading: "eager", fetchPriority: "low" }],
    });
    expect(home.ok).toBe(false);
    expect(home.disallowedPriority).toHaveLength(1);
  });

  it("rejects partial priority attributes on poster and decorative contexts", () => {
    for (const context of posterContexts) {
      const highPriority = { context, loading: "lazy", fetchPriority: "high" };
      const highResult = imagePriorityPolicyResult({
        routeKey: "lobby-final",
        images: [backdrop, highPriority],
      });
      expect(highResult.ok, context).toBe(false);
      expect(highResult.disallowedPriority, context).toEqual([highPriority]);
      expect(highResult.posterImages, context).toEqual([highPriority]);
      const eagerPoster = { context, loading: "eager", fetchPriority: "low" };
      const eagerResult = imagePriorityPolicyResult({
        routeKey: "lobby-winner",
        images: [backdrop, eagerPoster],
      });
      expect(eagerResult.ok, context).toBe(false);
      expect(eagerResult.disallowedPriority, context).toEqual([eagerPoster]);
      expect(eagerResult.posterImages, context).toEqual([eagerPoster]);
    }
  });

  it("rejects a lazy-low page image when another non-poster image has priority", () => {
    const result = imagePriorityPolicyResult({
      routeKey: "home",
      images: [
        lazyLow("hero-backdrop"),
        { context: "hero-backdrop", loading: "eager", fetchPriority: "high" },
      ],
    });
    expect(result.ok).toBe(false);
    expect(result.disallowedPriority).toHaveLength(1);
    expect(result.posterImages).toEqual([]);
  });
});

describe("routeSpecificMetadataPasses", () => {
  const defaults = { defaultTitle: "Watchlog", oldDefaultDescription: "Old default description" };

  it("passes nonempty route-specific title and description", () => {
    expect(
      routeSpecificMetadataPasses({
        metadata: { title: "Waiting room", description: "Pick a film with your group." },
        ...defaults,
      }),
    ).toBe(true);
  });

  it("rejects empty, default-title or old-default-description metadata", () => {
    for (const metadata of [
      { title: "", description: "Route description" },
      { title: "Room", description: "" },
      { title: "Room", description: null },
      { title: "Watchlog", description: "Route description" },
      { title: "Room", description: "Old default description" },
    ]) {
      expect(routeSpecificMetadataPasses({ metadata, ...defaults }), JSON.stringify(metadata)).toBe(
        false,
      );
    }
  });
});

describe("noindexMetadataPasses", () => {
  it("passes noindex with no canonical or og:url", () => {
    expect(noindexMetadataPasses({ robots: "noindex", canonical: null, ogUrl: null })).toBe(true);
  });

  it("fails when robots is not noindex or a canonical or og:url leaks", () => {
    expect(noindexMetadataPasses({ robots: null, canonical: null, ogUrl: null })).toBe(false);
    expect(noindexMetadataPasses({ robots: "index", canonical: null, ogUrl: null })).toBe(false);
    expect(
      noindexMetadataPasses({
        robots: "noindex",
        canonical: "https://watchlog.org/account",
        ogUrl: null,
      }),
    ).toBe(false);
    expect(
      noindexMetadataPasses({
        robots: "noindex",
        canonical: null,
        ogUrl: "https://watchlog.org/account",
      }),
    ).toBe(false);
  });
});

describe("indexableMetadataPasses", () => {
  const expectedUrl = "https://watchlog.org/groups/1";

  it("passes with no robots tag and canonical/og:url on the expected route URL", () => {
    expect(
      indexableMetadataPasses(
        { robots: null, canonical: expectedUrl, ogUrl: expectedUrl },
        expectedUrl,
      ),
    ).toBe(true);
  });

  it("fails on robots noindex, missing canonical or mismatched canonical/og:url", () => {
    const passing = { robots: null, canonical: expectedUrl, ogUrl: expectedUrl };
    expect(indexableMetadataPasses({ ...passing, robots: "noindex" }, expectedUrl)).toBe(false);
    expect(indexableMetadataPasses({ ...passing, canonical: null }, expectedUrl)).toBe(false);
    expect(
      indexableMetadataPasses({ ...passing, canonical: "https://watchlog.org/" }, expectedUrl),
    ).toBe(false);
    expect(indexableMetadataPasses({ ...passing, ogUrl: null }, expectedUrl)).toBe(false);
    expect(
      indexableMetadataPasses({ ...passing, ogUrl: "https://watchlog.org/" }, expectedUrl),
    ).toBe(false);
  });
});

describe("lcpBackdropPriorityPasses", () => {
  const lcp = {
    tag: "IMG",
    className: "room-backdrop-image",
    src: "https://image.tmdb.org/t/p/w1280/backdrop.jpg",
    loading: "eager",
    fetchPriority: "high",
  };

  it("passes when the preloaded LCP backdrop is eager and high priority", () => {
    expect(lcpBackdropPriorityPasses({ lcpEntry: lcp, lcpPreloaded: true })).toBe(true);
  });

  it("fails when the LCP is not the backdrop, not eager/high or not preloaded", () => {
    expect(lcpBackdropPriorityPasses({ lcpEntry: null, lcpPreloaded: true })).toBe(false);
    expect(
      lcpBackdropPriorityPasses({
        lcpEntry: { ...lcp, tag: "H1" },
        lcpPreloaded: true,
      }),
    ).toBe(false);
    expect(
      lcpBackdropPriorityPasses({
        lcpEntry: { ...lcp, className: "movie-poster" },
        lcpPreloaded: true,
      }),
    ).toBe(false);
    expect(
      lcpBackdropPriorityPasses({
        lcpEntry: { ...lcp, loading: "lazy" },
        lcpPreloaded: true,
      }),
    ).toBe(false);
    expect(
      lcpBackdropPriorityPasses({
        lcpEntry: { ...lcp, fetchPriority: "low" },
        lcpPreloaded: true,
      }),
    ).toBe(false);
    expect(lcpBackdropPriorityPasses({ lcpEntry: lcp, lcpPreloaded: false })).toBe(false);
  });
});
