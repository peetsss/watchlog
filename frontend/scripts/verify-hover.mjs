import { readdir, readFile } from "node:fs/promises";
import {
  assertDisabledDistinct,
  assertDisabledHoverStatic,
  assertHoverChanges,
  assertReducedMotionHover,
  base,
  createRecorder,
  launchBrowser,
  unexpectedErrors,
  visualStyle,
  visualStyleSignature,
} from "./lib/verify.mjs";

const discoveredCssFiles = (await readdir(new URL("../src", import.meta.url), { recursive: true }))
  .filter((entry) => entry.endsWith(".css") && !entry.endsWith("fonts.css"))
  .map((entry) => `src/${entry.replaceAll("\\", "/")}`)
  .sort();
const leadingCssFiles = ["src/styles.css", "src/mobile.css"];
const cssFiles = [
  ...leadingCssFiles.filter((file) => discoveredCssFiles.includes(file)),
  ...discoveredCssFiles.filter((file) => !leadingCssFiles.includes(file)),
];
const styles = (
  await Promise.all(
    cssFiles.map((file) => readFile(new URL(`../${file}`, import.meta.url), "utf8")),
  )
).join("\n");

const html = `<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <style>${styles}</style>
    <style>
      html, body { margin: 0; padding: 0; }
      .fixture { display: flex; flex-wrap: wrap; align-items: flex-start; gap: 16px; padding: 24px; }
      .fixture > * { flex: none; }
      .fixture .premiere-poster { width: 120px; height: 180px; }
      .fixture .wordmark-icon { display: block; width: 40px; }
      .fixture .wordmark-text { display: block; width: 80px; }
      .fixture .search-card { width: 140px; }
      *, *::before, *::after { animation: none !important; }
    </style>
  </head>
  <body>
    <div class="fixture">
      <a class="text-link" href="#top">Primary link<svg class="lucide-arrow-right"></svg></a>
      <a class="wordmark" href="#home">
        <span class="wordmark-icon"></span>
        <span class="wordmark-text">watchlog</span>
      </a>
      <div class="search-card"><span class="search-poster"><img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" alt=""></span></div>
      <button type="button" class="room-exit">Leave</button>
      <button type="button" class="room-exit" disabled>Leaving…</button>
      <button type="button" class="text-button">Not tonight</button>
      <button type="button" class="text-button subtle">Clear filter</button>
      <button type="button" class="text-button" disabled>Skipping…</button>
      <button type="button" class="text-button subtle" disabled>Skipping…</button>
      <a class="btn btn-primary btn-md" href="#top">Primary<svg class="lucide-arrow-right"></svg></a>
      <a class="btn btn-secondary btn-md" href="#top">Secondary</a>
      <a class="btn btn-ghost btn-md" href="#top">The room</a>
      <button type="button" class="btn btn-primary btn-md" disabled>Locking in…</button>
      <button type="button" class="btn btn-secondary btn-md" disabled>Waiting</button>

      <nav class="side-nav">
        <a class="side-nav-link is-active" href="#search">Search</a>
        <a class="side-nav-link" href="#home">Home</a>
      </nav>
      <a class="side-label-link" href="#groups">All</a>
      <a class="side-group is-active" href="#group"><span class="side-group-dot"></span>Film club</a>

      <a class="group-name-link" href="#group"><h2>Friday Film Club</h2></a>
      <a class="group-open-link" href="#group">Open watchlist<svg></svg></a>
      <p class="group-crumbs"><a href="#groups">Groups</a></p>
      <button type="button" class="group-tab is-active" aria-pressed="true">All</button>
      <button type="button" class="group-tab" aria-pressed="false">Up next</button>

      <button type="button" class="filter-chip is-active" aria-pressed="true">All</button>
      <button type="button" class="filter-chip" aria-pressed="false">Movies</button>
      <button type="button" class="choice is-selected" aria-pressed="true">Open room</button>
      <button type="button" class="search-clear" aria-label="Clear search">x</button>

      <a class="hub-board-crews" href="#groups">2 crews<svg></svg></a>
      <button type="button" class="hub-board-last is-link">
        <span class="hub-board-last-title">Inception</span>
        <span class="hub-board-last-score">8.2</span>
      </button>

      <button type="button" class="reel-choice is-selected" aria-pressed="true">I'm in</button>
      <button type="button" class="reel-choice is-selected" aria-pressed="true" disabled>I'm in</button>
      <button type="button" class="word" style="--tilt: -3deg">
        <span class="word-label">Noir</span>
      </button>
      <div class="premiere-card is-selected">
        <button type="button" class="premiere-select">
          <span class="premiere-poster"></span>
          <span class="premiere-card-copy"><strong>Inception</strong></span>
        </button>
      </div>
      <div class="premiere-card">
        <button type="button" class="premiere-select">
          <span class="premiere-poster"></span>
          <span class="premiere-card-copy"><strong>Interstellar</strong></span>
        </button>
      </div>
      <div class="premiere-card">
        <button type="button" class="premiere-select" disabled>
          <span class="premiere-poster"></span>
          <span class="premiere-card-copy"><strong>Locked pick</strong></span>
        </button>
      </div>
      <button type="button" class="premiere-about">About</button>
      <button type="button" class="text-button premiere-about-film">About the movie</button>
      <button type="button" class="text-button premiere-again">Start another night</button>
      <button type="button" class="text-button premiere-again" disabled>Starting another night…</button>

      <div class="movie-rating-line">
        <a class="movie-rating-link" href="#tmdb"><span>TMDB</span><strong>8.4</strong></a>
      </div>
      <a class="watch-source-link" href="#watch">via JustWatch</a>
      <div class="watch-attribution">
        <a href="#justwatch">Watch options by JustWatch</a>
      </div>

      <div class="landing">
        <nav class="landing-nav"><a href="#room">The room</a></nav>
        <a class="landing-signin" href="#signin">Sign in</a>
        <fieldset class="landing-room-tabs">
          <button type="button" class="landing-room-tab" aria-pressed="true">Ready up</button>
          <button type="button" class="landing-room-tab" aria-pressed="false">Vote</button>
        </fieldset>
        <button type="button" class="landing-vote-button" aria-pressed="true">I'm in</button>
        <button type="button" class="landing-vote-button" aria-pressed="false">Seen it</button>
        <button type="button" class="landing-finalist" aria-pressed="true">Inception</button>
        <button type="button" class="landing-finalist" aria-pressed="false">Interstellar</button>
        <button type="button" class="landing-finalist" disabled>Locked pick</button>
        <button type="button" class="landing-pick-lock">Lock in Inception</button>
        <button type="button" class="landing-pick-lock" disabled>Pick a movie</button>
        <button type="button" class="landing-winner-reset">Start another night</button>
      </div>

      <div class="auth-tabs">
        <button type="button" class="auth-tab is-active" role="tab">Sign in</button>
        <button type="button" class="auth-tab" role="tab">Create account</button>
      </div>
      <p class="auth-forgot"><a class="text-link" href="#forgot">Forgot password?</a></p>
      <span class="auth-password">
        <button type="button" class="auth-reveal" aria-label="Show password">eye</button>
      </span>
      <button type="button" class="text-button auth-switch">Create an account</button>

      <a class="text-link legal-back" href="#home">Back home<svg class="lucide-arrow-left"></svg></a>
      <nav class="legal-toc" aria-label="On this page">
        <ol><li><a href="#how-it-works">How it works</a></li></ol>
      </nav>
      <h2><span>How it works</span><a class="legal-anchor" href="#how-it-works" aria-label="Link to How it works">#</a></h2>
      <div class="legal-body">
        <p><a href="https://www.themoviedb.org">The Movie Database (TMDB)</a></p>
      </div>
      <nav class="legal-links">
        <span class="legal-links-nav"><a href="#about">About &amp; credits</a></span>
      </nav>
    </div>
  </body>
</html>`;

const targets = [
  ["wordmark", ".wordmark .wordmark-icon"],
  ["search card", ".search-card .search-poster img"],
  ["primary text link", ".text-link"],
  ["secondary text button", ".text-button"],
  ["subtle text button", ".text-button.subtle"],
  ["primary button", ".btn-primary"],
  ["secondary button", ".btn-secondary"],
  ["ghost button", ".btn-ghost"],
  ["active Search nav", ".side-nav-link.is-active"],
  ["sidebar nav link", ".side-nav-link:not(.is-active)"],
  ["sidebar groups link", ".side-label-link"],
  ["active sidebar group", ".side-group.is-active"],
  ["group name link", ".group-name-link h2"],
  ["group open link", ".group-open-link"],
  ["group crumb link", ".group-crumbs a"],
  ["active group filter tab", ".group-tab.is-active"],
  ["group filter tab", ".group-tab:not(.is-active)"],
  ["active filter chip", ".filter-chip.is-active"],
  ["filter chip", ".filter-chip:not(.is-active)"],
  ["selected choice", ".choice.is-selected"],
  ["search clear", ".search-clear"],
  ["home crews link", ".hub-board-crews"],
  ["home last watched", ".hub-board-last.is-link"],
  ["selected vote choice", ".reel-choice.is-selected"],
  ["cloud word", ".word"],
  ["selected finalist card", ".premiere-card.is-selected .premiere-select"],
  ["finalist card", ".premiere-card:not(.is-selected) .premiere-select"],
  ["selected finalist poster", ".premiere-card.is-selected .premiere-poster"],
  ["unselected finalist poster", ".premiere-card:not(.is-selected) .premiere-poster"],
  ["finalist About", ".premiere-about"],
  ["winner About the movie", ".premiere-about-film"],
  ["winner Start another night", ".premiere-again"],
  ["rating link", "a.movie-rating-link"],
  ["watch source link", ".watch-source-link"],
  ["watch attribution link", ".watch-attribution a"],
  ["landing nav link", ".landing-nav a"],
  ["landing sign in", ".landing-signin"],
  ["active landing stage tab", '.landing-room-tab[aria-pressed="true"]'],
  ["landing stage tab", '.landing-room-tab:not([aria-pressed="true"])'],
  ["selected landing vote", '.landing-vote-button[aria-pressed="true"]'],
  ["landing vote option", '.landing-vote-button[aria-pressed="false"]'],
  ["selected landing finalist", '.landing-finalist[aria-pressed="true"]'],
  ["landing finalist", '.landing-finalist[aria-pressed="false"]'],
  ["landing winner reset", ".landing-winner-reset"],
  ["auth forgot link", ".auth-forgot .text-link"],
  ["auth show password", ".auth-reveal"],
  ["auth active tab", ".auth-tab.is-active"],
  ["auth inactive tab", ".auth-tab:not(.is-active)"],
  ["auth switch", ".auth-switch"],
  ["legal inline link", ".legal-body a:not(.legal-anchor)"],
  ["legal contents link", ".legal-toc a"],
  ["legal heading anchor", ".legal-anchor"],
  ["legal back link", ".legal-back"],
  ["legal footer link", ".legal-links a"],
];

const disabledTargets = [
  [
    "disabled secondary text button",
    "button.text-button[disabled]",
    "button.text-button:not(.subtle):not([disabled])",
  ],
  [
    "disabled subtle text button",
    "button.text-button.subtle[disabled]",
    "button.text-button.subtle:not([disabled])",
  ],
  ["disabled primary button", ".btn-primary[disabled]", ".btn-primary:not([disabled])"],
  ["disabled secondary button", ".btn-secondary[disabled]", ".btn-secondary:not([disabled])"],
  ["disabled selected vote", ".reel-choice[disabled]", ".reel-choice:not([disabled])"],
  [
    "disabled finalist card",
    ".premiere-select[disabled]",
    ".premiere-card:not(.is-selected) .premiere-select:not([disabled])",
  ],
  ["disabled winner reset", ".premiere-again[disabled]", ".premiere-again:not([disabled])"],
  ["disabled room exit", "button.room-exit[disabled]", "button.room-exit:not([disabled])"],
  [
    "disabled landing finalist",
    ".landing-finalist[disabled]",
    '.landing-finalist[aria-pressed="false"]:not([disabled])',
  ],
  [
    "disabled landing pick lock",
    ".landing-pick-lock[disabled]",
    ".landing-pick-lock:not([disabled])",
  ],
];

const reducedMotionStaticTargets = [
  {
    label: "wordmark",
    target: ".wordmark",
    feedback: ".wordmark",
    children: [".wordmark .wordmark-icon", ".wordmark .wordmark-text"],
  },
  {
    label: "search card",
    target: ".search-card",
    feedback: ".search-card",
    children: [".search-card .search-poster img"],
  },
];

const reducedMotionGenericExclusions = new Set([
  ".word",
  ...reducedMotionStaticTargets.flatMap((target) => target.children),
]);

const reducedMotionTargets = [
  ...targets.filter(([, selector]) => !reducedMotionGenericExclusions.has(selector)),
  ["cloud word", ".word", ".word .word-label"],
];

function translateYOf(transform) {
  const match = /^matrix\(([^)]+)\)$/.exec(transform);
  if (!match) return null;
  const values = match[1].split(",").map((value) => Number.parseFloat(value.trim()));
  return values.length === 6 ? values[5] : null;
}

async function checkReducedMotionCssomCoverage(page, check) {
  const coverage = await page.evaluate(() => {
    const hoverTransforms = [];

    const walk = (rules, media) => {
      for (const rule of rules) {
        if (rule instanceof CSSMediaRule) {
          walk(rule.cssRules, [...media, rule.conditionText]);
          continue;
        }
        if (!(rule instanceof CSSStyleRule)) continue;
        const transform = rule.style.getPropertyValue("transform").trim();
        if (!transform || !rule.selectorText.includes(":hover")) continue;
        const finePointer = media.some(
          (query) => query.includes("(hover: hover)") && query.includes("(pointer: fine)"),
        );
        if (!finePointer) continue;
        const noPreference = media.some((query) =>
          /prefers-reduced-motion\s*:\s*no-preference/.test(query),
        );
        const reducedMotion = media.some((query) =>
          /prefers-reduced-motion\s*:\s*reduce/.test(query),
        );
        hoverTransforms.push({
          selector: rule.selectorText,
          transform,
          media,
          noPreference,
          reducedMotion,
        });
      }
    };

    for (const sheet of document.styleSheets) walk(sheet.cssRules, []);

    const uncovered = hoverTransforms.filter((rule) => !rule.noPreference);
    return {
      hoverTransformCount: hoverTransforms.length,
      noPreferenceCount: hoverTransforms.filter((rule) => rule.noPreference).length,
      uncovered,
    };
  });
  check(
    "every fine-pointer hover transform is guarded by prefers-reduced-motion: no-preference",
    coverage.hoverTransformCount > 0 && coverage.uncovered.length === 0,
    JSON.stringify(coverage),
  );
}

async function openBootShell(browser, contextOptions, label, watch) {
  const context = await browser.newContext(contextOptions);
  const page = await context.newPage();
  watch(page, label);
  await page.route("**/*", async (route) => {
    const request = route.request();
    const pathname = new URL(request.url()).pathname;
    const entryBundle =
      pathname === "/src/main.tsx" || /^\/assets\/index-[^/]+\.js$/.test(pathname);
    if (request.resourceType() !== "script" || !entryBundle) {
      await route.continue();
      return;
    }
    await route.fulfill({ status: 200, contentType: "application/javascript", body: "" });
  });
  await page.goto(`${base}/`, { waitUntil: "domcontentloaded" });
  await page.locator(".boot-shell").waitFor({ timeout: 15_000 });
  const link = page.locator(".boot-foot a").first();
  await link.waitFor({ timeout: 15_000 });
  return { context, page, link };
}

const browser = await launchBrowser();
const { checks, errors, check, watch } = createRecorder();

try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const page = await context.newPage();
  watch(page, "hover");
  await page.setContent(html, { waitUntil: "load" });
  await page.waitForTimeout(150);
  await checkReducedMotionCssomCoverage(page, check);

  for (const [label, selector] of targets) {
    await assertHoverChanges(page, check, label, selector);
  }
  for (const [label, selector, enabledSelector] of disabledTargets) {
    await assertDisabledHoverStatic(page, check, label, selector);
    await assertDisabledDistinct(page, check, label, selector, enabledSelector);
  }
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.mouse.move(0, 0);
  await page.waitForTimeout(120);
  const wordBase = await visualStyle(page, ".word");
  const selectedPosterBase = await visualStyle(page, ".premiere-card.is-selected .premiere-poster");
  const unselectedPosterBase = await visualStyle(
    page,
    ".premiere-card:not(.is-selected) .premiere-poster",
  );
  check(
    "cloud word keeps its tilt under reduced motion",
    wordBase.self.transform !== "none",
    wordBase.self.transform,
  );
  check(
    "selected finalist poster keeps its -8px lift under reduced motion",
    translateYOf(selectedPosterBase.self.transform) === -8,
    selectedPosterBase.self.transform,
  );
  check(
    "unselected finalist poster has no base transform under reduced motion",
    unselectedPosterBase.self.transform === "none",
    unselectedPosterBase.self.transform,
  );
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.waitForTimeout(100);

  for (const [label, selector, feedbackSelector] of reducedMotionTargets) {
    await assertReducedMotionHover(page, check, label, selector, feedbackSelector);
  }
  for (const { label, target, feedback, children } of reducedMotionStaticTargets) {
    await assertReducedMotionHover(page, check, label, target, feedback, children);
  }
  await context.close();

  const coarseContext = await browser.newContext({
    hasTouch: true,
    viewport: { width: 1280, height: 900 },
  });
  const coarsePage = await coarseContext.newPage();
  watch(coarsePage, "hover coarse");
  await coarsePage.setContent(html, { waitUntil: "load" });
  await coarsePage.waitForTimeout(150);
  const coarseMedia = await coarsePage.evaluate(() => ({
    fine: matchMedia("(hover: hover) and (pointer: fine)").matches,
    coarse: matchMedia("(pointer: coarse)").matches,
  }));
  check(
    "coarse pointer does not match the fine-pointer hover media query",
    coarseMedia.fine === false && coarseMedia.coarse === true,
    JSON.stringify(coarseMedia),
  );
  const changedOnCoarse = [];
  for (const [label, selector] of targets) {
    await coarsePage.mouse.move(0, 0);
    const before = await visualStyle(coarsePage, selector);
    await coarsePage.locator(selector).first().hover();
    await coarsePage.waitForTimeout(80);
    const after = await visualStyle(coarsePage, selector);
    if (visualStyleSignature(before) !== visualStyleSignature(after)) {
      changedOnCoarse.push(label);
    }
  }
  check(
    "coarse pointer keeps every hover target static",
    changedOnCoarse.length === 0,
    JSON.stringify(changedOnCoarse),
  );
  await coarseContext.close();

  const bootFine = await openBootShell(
    browser,
    { viewport: { width: 1280, height: 900 } },
    "boot hover",
    watch,
  );
  try {
    await assertHoverChanges(bootFine.page, check, "boot footer link", ".boot-foot a");
    await assertReducedMotionHover(bootFine.page, check, "boot footer link", ".boot-foot a");
  } finally {
    await bootFine.context.close();
  }

  const bootCoarse = await openBootShell(
    browser,
    { hasTouch: true, viewport: { width: 1280, height: 900 } },
    "boot hover coarse",
    watch,
  );
  try {
    await bootCoarse.page.mouse.move(0, 0);
    const before = await visualStyle(bootCoarse.page, ".boot-foot a");
    await bootCoarse.link.hover();
    await bootCoarse.page.waitForTimeout(120);
    const after = await visualStyle(bootCoarse.page, ".boot-foot a");
    check(
      "boot footer link stays static on coarse pointer",
      visualStyleSignature(before) === visualStyleSignature(after),
      `${JSON.stringify(before)} -> ${JSON.stringify(after)}`,
    );
  } finally {
    await bootCoarse.context.close();
  }

  const meaningful = unexpectedErrors(errors);
  check("no unexpected console or page errors", meaningful.length === 0, meaningful.join(" | "));
} finally {
  await browser.close();
}

console.log(JSON.stringify({ checks, errors }, null, 2));
if (unexpectedErrors(errors).length) process.exitCode = 1;
