import { mkdir, writeFile } from "node:fs/promises";
import {
  addFilmFromApi,
  base,
  createGroupFromApi,
  csrfHeaders,
  deleteGroups,
  deleteLobbies,
  deleteUsers,
  launchBrowser,
  movieIdByTmdbId,
  register,
  setLobbyPool,
} from "./lib/verify.mjs";
import {
  chooseScrollTarget,
  evaluateProductionShell,
  scrollOffsetsForRange,
} from "./lib/wpo-policy.mjs";
import { assembleWpoReport, buildUniqueRouteChecks, runRouteAttempts } from "./lib/wpo-report.mjs";
import { buildWpoRoutes, desktopWpoRoutes } from "./lib/wpo-routes.mjs";

const OUT_DIR = process.env.WATCHLOG_WPO_OUT ?? "/tmp/watchlog-wpo";
const FPS_PASSES = 3;
const FPS_PASS_MS = 2000;
const FPS_SCROLL_FRAMES = 240;

async function assertProductionBuild() {
  const origin = base.replace(/\/+$/, "");
  let response = null;
  let html = "";
  let networkError = null;
  try {
    response = await fetch(`${origin}/`, { headers: { Accept: "text/html" } });
    if (response.ok) html = await response.text();
  } catch (error) {
    networkError = error instanceof Error ? error.message : String(error);
  }
  const evaluation = evaluateProductionShell({
    origin,
    html,
    status: response?.status ?? 0,
    ok: Boolean(response?.ok),
    networkError,
  });
  if (!evaluation.ok) throw new Error(evaluation.error);
  return evaluation.entryScript;
}

const MOBILE = {
  name: "mobile",
  viewport: { width: 390, height: 844 },
  deviceScaleFactor: 2,
  cpuThrottleRate: 4,
  network: {
    latency: 150,
    downloadBytesPerSecond: (1.6 * 1024 * 1024) / 8,
    uploadBytesPerSecond: (750 * 1024) / 8,
  },
};
const DESKTOP = {
  name: "desktop",
  viewport: { width: 1440, height: 900 },
  deviceScaleFactor: 1,
  cpuThrottleRate: 1,
  network: null,
};

async function createFixtures(browser) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  const username = `wpo_${Date.now()}_${Math.floor(Math.random() * 1000)}`;
  const groupName = `WPO Club ${Date.now()}`;
  const lobbyIds = [];
  let group = null;
  let completed = false;
  try {
    await register(page, username);
    group = await createGroupFromApi(context, groupName);
    await addFilmFromApi(context, group.id, 27205);
    await addFilmFromApi(context, group.id, 157336);
    const filmA = movieIdByTmdbId(27205);
    const filmB = movieIdByTmdbId(157336);
    const csrf = await csrfHeaders(context);
    const request = async (path, method, data) => {
      const response = await context.request.fetch(`${base}${path}`, {
        method,
        headers: { ...csrf },
        data,
      });
      if (!response.ok()) {
        throw new Error(
          `${method} ${path} failed with ${response.status()}: ${await response.text()}`,
        );
      }
      return response.status() === 204 ? null : response.json();
    };
    const createOpenLobby = async () => {
      const payload = await request("/api/lobby/", "POST", {});
      lobbyIds.push(payload.lobby.uuid);
      return payload.lobby.uuid;
    };
    const act = async (lobbyId, action, data = {}) => {
      const payload = await request(`/api/lobby/${lobbyId}/${action}/`, "POST", data);
      return payload?.lobby ?? null;
    };
    const advanceToFinal = async (lobbyId) => {
      let lobby = await act(lobbyId, "start");
      for (let round = 0; round < 2; round += 1) {
        const currentId = lobby.current_movie.id;
        lobby = await act(lobbyId, "vote", { movie_id: currentId, choice: "interested" });
        if (lobby.status === "playing") lobby = await act(lobbyId, "next-round");
      }
      if (lobby.status !== "final_round") {
        throw new Error(`Expected final_round, got ${lobby.status}`);
      }
      return lobby;
    };

    const waitingId = await createOpenLobby();
    setLobbyPool(waitingId, [filmA, filmB]);

    const playingId = await createOpenLobby();
    setLobbyPool(playingId, [filmA, filmB]);
    const playing = await act(playingId, "start");
    if (playing.status !== "playing") throw new Error(`Expected playing, got ${playing.status}`);

    const finalId = await createOpenLobby();
    setLobbyPool(finalId, [filmA, filmB]);
    await advanceToFinal(finalId);

    const winnerId = await createOpenLobby();
    setLobbyPool(winnerId, [filmA, filmB]);
    const finalLobby = await advanceToFinal(winnerId);
    await act(winnerId, "pick", { movie_id: finalLobby.finalists[0].movie.id });
    const finished = await act(winnerId, "finalize");
    if (finished.status !== "finished")
      throw new Error(`Expected finished, got ${finished.status}`);

    const cookies = await context.cookies();
    completed = true;
    return { cookies, username, groupId: group.id, waitingId, playingId, finalId, winnerId };
  } finally {
    await context.close();
    if (!completed) {
      if (lobbyIds.length) deleteLobbies(lobbyIds);
      if (group) deleteGroups([group.id]);
      deleteUsers([username]);
    }
  }
}

async function measureBrowserRoute(browser, cookies, route, profile) {
  const context = await browser.newContext({
    viewport: profile.viewport,
    deviceScaleFactor: profile.deviceScaleFactor,
  });
  if (!route.anonymous) await context.addCookies(cookies);
  const page = await context.newPage();
  const client = await context.newCDPSession(page);
  if (profile.cpuThrottleRate > 1) {
    await client.send("Emulation.setCPUThrottlingRate", { rate: profile.cpuThrottleRate });
  }
  if (profile.network) {
    await client.send("Network.enable");
    await client.send("Network.emulateNetworkConditions", {
      offline: false,
      latency: profile.network.latency,
      downloadThroughput: profile.network.downloadBytesPerSecond,
      uploadThroughput: profile.network.uploadBytesPerSecond,
    });
  }
  await page.addInitScript(() => {
    window.__wpo = { lcp: 0, lcpEntry: null, cls: 0 };
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) {
        const element = entry.element ?? null;
        window.__wpo.lcp = Math.round(entry.startTime);
        window.__wpo.lcpEntry = {
          time: Math.round(entry.startTime),
          size: entry.size,
          url: entry.url ?? "",
          tag: element?.tagName ?? null,
          className: element ? String(element.className ?? "") : "",
          src: element?.currentSrc ?? element?.getAttribute?.("src") ?? null,
          srcSet: element?.getAttribute?.("srcset") ?? null,
          loading: element?.getAttribute?.("loading") ?? null,
          fetchPriority: element?.getAttribute?.("fetchpriority") ?? null,
          text: (element?.textContent ?? "").trim().slice(0, 40),
        };
      }
    }).observe({ type: "largest-contentful-paint", buffered: true });
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) {
        if (!entry.hadRecentInput) window.__wpo.cls += entry.value;
      }
    }).observe({ type: "layout-shift", buffered: true });
  });

  await page.goto(`${base}${route.path}`, { waitUntil: "load", timeout: 60_000 });
  await page.waitForSelector(route.selector, { timeout: 30_000 });
  await page
    .waitForFunction(() => document.fonts?.status === "loaded", null, { timeout: 10_000 })
    .catch(() => undefined);
  await page.waitForTimeout(800);

  const result = await page.evaluate(async () => {
    const wpo = window.__wpo;
    const originalUrls = [];
    const record = (url, source) => {
      if (typeof url === "string" && url.includes("image.tmdb.org") && url.includes("/original/")) {
        originalUrls.push({ source, url });
      }
    };
    for (const image of document.querySelectorAll("img")) {
      record(image.currentSrc, "img.currentSrc");
      record(image.getAttribute("src"), "img.src");
      record(image.getAttribute("srcset"), "img.srcset");
    }
    for (const link of document.querySelectorAll('link[rel="preload"][as="image"]')) {
      record(link.getAttribute("href"), "preload.href");
      record(link.getAttribute("imagesrcset"), "preload.imagesrcset");
    }
    for (const element of document.querySelectorAll("*")) {
      const background = getComputedStyle(element).backgroundImage;
      if (background?.includes("image.tmdb.org")) record(background, "backgroundImage");
    }
    for (const entry of performance.getEntriesByType("resource")) {
      record(entry.name, "resource");
    }
    const preloadLinks = [...document.querySelectorAll('link[rel="preload"][as="image"]')].map(
      (link) => ({
        href: link.getAttribute("href") ?? "",
        srcSet: link.getAttribute("imagesrcset") ?? "",
        sizes: link.getAttribute("imagesizes") ?? "",
      }),
    );
    const imageContext = (image) => {
      if (image.classList.contains("room-backdrop-image")) return "room-backdrop-image";
      if (image.classList.contains("movie-poster")) return "movie-poster";
      if (image.closest(".reel-poster")) return "reel-poster";
      if (image.closest(".reel-bg")) return "reel-bg";
      if (image.closest(".premiere-poster")) return "premiere-poster";
      if (image.closest(".premiere-winner-poster")) return "premiere-winner-poster";
      if (image.closest(".wordmark")) return "wordmark";
      if (image.closest(".watch-provider")) return "watch-provider";
      return "other";
    };
    const images = [...document.querySelectorAll("img")].map((image) => ({
      context: imageContext(image),
      className: image.getAttribute("class") ?? "",
      src: image.currentSrc || image.getAttribute("src") || "",
      srcSet: image.getAttribute("srcset") ?? "",
      loading: image.getAttribute("loading"),
      fetchPriority: image.getAttribute("fetchpriority"),
    }));
    const eagerImages = images.filter(
      (image) => image.loading === "eager" || image.fetchPriority === "high",
    );
    const lcpEntry = wpo.lcpEntry;
    const lcpImageUrl = lcpEntry?.tag === "IMG" ? (lcpEntry.src ?? "") : "";
    const preloadMatchesLcp = (link) =>
      Boolean(lcpImageUrl) &&
      (link.href === lcpImageUrl ||
        link.srcSet
          .split(",")
          .some((candidate) => candidate.trim().split(/\s+/)[0] === lcpImageUrl));
    const strayPreloads = preloadLinks.filter((link) => !preloadMatchesLcp(link));
    const lcpPreloaded =
      lcpEntry?.tag === "IMG" && Boolean(lcpEntry.src) && preloadLinks.some(preloadMatchesLcp);
    const metaContent = (selector) =>
      document.head.querySelector(selector)?.getAttribute("content") ?? null;
    const metadata = {
      title: document.title,
      description: metaContent('meta[name="description"]'),
      robots: metaContent('meta[name="robots"]'),
      canonical: document.head.querySelector('link[rel="canonical"]')?.getAttribute("href") ?? null,
      ogUrl: metaContent('meta[property="og:url"]'),
    };
    return {
      lcpMs: wpo.lcp,
      lcpEntry,
      lcpPreloaded,
      preloadLinks,
      strayPreloads,
      images,
      eagerImages,
      cls: Number(wpo.cls.toFixed(3)),
      loadMs: Math.round(performance.timing.loadEventEnd - performance.timing.navigationStart),
      originalUrls,
      metadata,
    };
  });

  let fps = null;
  if (route.fps) {
    const idle = await page.evaluate(
      async ({ passes, duration }) => {
        const median = (values) =>
          [...values].sort((first, second) => first - second)[Math.floor(values.length / 2)];
        const shell = document.querySelector(".lobby-shell");
        const resetScroll = () => {
          if (shell) shell.scrollTop = 0;
          window.scrollTo(0, 0);
        };
        const sample = () =>
          new Promise((resolve) => {
            const frames = [];
            let last = performance.now();
            const start = last;
            function frame(now) {
              frames.push(now - last);
              last = now;
              if (now - start < duration) {
                requestAnimationFrame(frame);
              } else {
                const sorted = [...frames].sort((first, second) => first - second);
                const average = frames.reduce((sum, value) => sum + value, 0) / frames.length;
                resolve({
                  fps: Number((1000 / average).toFixed(1)),
                  p95ms: Number(sorted[Math.floor(sorted.length * 0.95)].toFixed(1)),
                  frames: frames.length,
                });
              }
            }
            requestAnimationFrame(frame);
          });
        const idlePasses = [];
        for (let pass = 0; pass < passes; pass += 1) {
          resetScroll();
          idlePasses.push(await sample());
        }
        resetScroll();
        return { medianFps: median(idlePasses.map((pass) => pass.fps)), passes: idlePasses };
      },
      { passes: FPS_PASSES, duration: FPS_PASS_MS },
    );

    const readRanges = () =>
      page.evaluate(() => {
        const shell = document.querySelector(".lobby-shell");
        const docRoot = document.scrollingElement ?? document.documentElement;
        return {
          lobbyShellRangePx: shell ? shell.scrollHeight - shell.clientHeight : 0,
          documentRangePx: docRoot ? docRoot.scrollHeight - window.innerHeight : 0,
        };
      });

    let spacerUsed = false;
    let target = null;
    let scrollRangePx = 0;
    let scroll = null;
    try {
      let ranges = await readRanges();
      target = chooseScrollTarget(ranges);
      if (!target) {
        await page.evaluate(() => {
          const shell = document.querySelector(".lobby-shell");
          const spacer = document.createElement("div");
          spacer.setAttribute("aria-hidden", "true");
          spacer.setAttribute("data-wpo-scroll-spacer", "");
          spacer.style.width = "1px";
          spacer.style.height = `${Math.ceil(window.innerHeight * 2)}px`;
          spacer.style.pointerEvents = "none";
          (shell ?? document.body).appendChild(spacer);
        });
        spacerUsed = true;
        ranges = await readRanges();
        target = chooseScrollTarget(ranges);
      }
      scrollRangePx =
        target === "lobby-shell"
          ? Math.max(0, ranges.lobbyShellRangePx)
          : target === "document"
            ? Math.max(0, ranges.documentRangePx)
            : 0;
      const offsets = scrollOffsetsForRange(scrollRangePx, FPS_SCROLL_FRAMES);
      scroll = await page.evaluate(
        async ({ passes, duration, offsets, target }) => {
          const median = (values) =>
            [...values].sort((first, second) => first - second)[Math.floor(values.length / 2)];
          const shell = document.querySelector(".lobby-shell");
          const resetScroll = () => {
            if (shell) shell.scrollTop = 0;
            window.scrollTo(0, 0);
          };
          const offsetAt = (index) => (offsets.length ? offsets[index % offsets.length] : 0);
          let overallMinScroll = Infinity;
          let overallMaxScroll = -Infinity;
          const sample = () =>
            new Promise((resolve) => {
              const frames = [];
              let last = performance.now();
              const start = last;
              let frameIndex = 0;
              let passMinScroll = Infinity;
              let passMaxScroll = -Infinity;
              function frame(now) {
                frames.push(now - last);
                last = now;
                if (target === "lobby-shell" || target === "document") {
                  const y = offsetAt(frameIndex);
                  frameIndex += 1;
                  if (target === "lobby-shell" && shell) shell.scrollTop = y;
                  else if (target === "document") window.scrollTo(0, y);
                  const observed =
                    target === "lobby-shell" && shell ? shell.scrollTop : window.scrollY;
                  passMinScroll = Math.min(passMinScroll, observed);
                  passMaxScroll = Math.max(passMaxScroll, observed);
                  overallMinScroll = Math.min(overallMinScroll, observed);
                  overallMaxScroll = Math.max(overallMaxScroll, observed);
                }
                if (now - start < duration) {
                  requestAnimationFrame(frame);
                } else {
                  const sorted = [...frames].sort((first, second) => first - second);
                  const average = frames.reduce((sum, value) => sum + value, 0) / frames.length;
                  resolve({
                    fps: Number((1000 / average).toFixed(1)),
                    p95ms: Number(sorted[Math.floor(sorted.length * 0.95)].toFixed(1)),
                    frames: frames.length,
                    scrollDeltaPx: Number.isFinite(passMinScroll)
                      ? Math.max(0, passMaxScroll - passMinScroll)
                      : 0,
                  });
                }
              }
              requestAnimationFrame(frame);
            });
          resetScroll();
          const scrollPasses = [];
          for (let pass = 0; pass < passes; pass += 1) {
            resetScroll();
            scrollPasses.push(await sample());
          }
          return {
            medianFps: median(scrollPasses.map((pass) => pass.fps)),
            passes: scrollPasses,
            scrollDeltaPx: Number.isFinite(overallMinScroll)
              ? Math.max(0, overallMaxScroll - overallMinScroll)
              : 0,
          };
        },
        { passes: FPS_PASSES, duration: FPS_PASS_MS, offsets, target },
      );
    } finally {
      await page
        .evaluate(() => {
          document.querySelector("[data-wpo-scroll-spacer]")?.remove();
          const shell = document.querySelector(".lobby-shell");
          if (shell) shell.scrollTop = 0;
          window.scrollTo(0, 0);
        })
        .catch(() => undefined);
    }
    fps = {
      idle,
      scroll: {
        ...scroll,
        scrollRangePx,
        target,
        spacerUsed,
      },
    };
  }

  await context.close();
  return { ...result, fps };
}

async function main() {
  const browser = await launchBrowser();
  const results = [];
  const checks = [];
  let fixtures = null;
  let completed = false;
  let entryScript = null;
  try {
    entryScript = await assertProductionBuild();
    fixtures = await createFixtures(browser);
    const routes = buildWpoRoutes(fixtures);
    const desktopRoutes = desktopWpoRoutes(routes);

    for (const profile of [MOBILE, DESKTOP]) {
      const selected = profile === MOBILE ? routes : desktopRoutes;
      for (const route of selected) {
        const { record, checks: routeChecks } = await runRouteAttempts({
          route,
          profileName: profile.name,
          measureRoute: () => measureBrowserRoute(browser, fixtures.cookies, route, profile),
        });
        results.push(record);
        checks.push(...routeChecks);
      }
    }

    checks.push(...buildUniqueRouteChecks(results, [MOBILE, DESKTOP]));
    const report = assembleWpoReport({ base, entryScript, results, checks });
    await mkdir(OUT_DIR, { recursive: true });
    await writeFile(`${OUT_DIR}/report.json`, JSON.stringify(report, null, 2));
    for (const result of results) {
      console.log(
        `${result.profile.padEnd(7)} ${result.route.padEnd(14)} lcp=${String(result.lcpMs).padStart(4)}ms cls=${result.cls} load=${result.loadMs}ms lcpEl=${result.lcpEntry?.tag ?? "-"}${result.lcpEntry?.className ? `.${String(result.lcpEntry.className).split(" ")[0]}` : ""}${result.fps ? ` idle=${result.fps.idle.medianFps} scroll=${result.fps.scroll.medianFps} scrollTarget=${result.fps.scroll.target} range=${result.fps.scroll.scrollRangePx}px delta=${result.fps.scroll.scrollDeltaPx}px${result.fps.scroll.spacerUsed ? " spacer" : ""}` : ""}`,
      );
    }
    for (const check of checks) {
      if (!check.ok) console.error(`FAIL ${check.name}: ${check.detail}`);
    }
    const failed = checks.filter((check) => !check.ok);
    console.log(
      JSON.stringify({
        ok: failed.length === 0,
        checks: checks.length,
        failed: failed.length,
        report: `${OUT_DIR}/report.json`,
      }),
    );
    completed = true;
    if (failed.length) process.exitCode = 1;
  } finally {
    await browser.close();
    if (fixtures) {
      deleteLobbies([fixtures.waitingId, fixtures.playingId, fixtures.finalId, fixtures.winnerId]);
      deleteGroups([fixtures.groupId]);
      deleteUsers([fixtures.username]);
    }
    if (!completed) process.exitCode = 1;
  }
}

await main();
