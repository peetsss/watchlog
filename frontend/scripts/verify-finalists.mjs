import { readFile } from "node:fs/promises";
import { createRecorder, launchBrowser, unexpectedErrors } from "./lib/verify.mjs";

const styles = await readFile(new URL("../src/styles.css", import.meta.url), "utf8");
const premiere = await readFile(
  new URL("../src/pages/lobby/premiere.css", import.meta.url),
  "utf8",
);

const titles = [
  "Octopus",
  "Devi Mahathme - A Journey Through Time",
  "The Cranberry Effect",
  "4th Wall",
  "Bloodies",
  "Rope Man",
  "Ayura",
  "The Job Interview",
  "Sonic The Hedgehog X McLaren Racing: Beyond Fast",
  "Skate Dad & Son",
];

const testCss = `
  html, body { margin: 0; padding: 0; background: var(--bg); }
  body { overflow: hidden; }
  .test-frame { width: 100vw; }
  .test-frame.is-classic { width: calc(100vw - 15px); }
  *, *::before, *::after { animation: none !important; transition: none !important; }
`;

function fixture(count, classic) {
  const cards = titles
    .slice(0, count)
    .map(
      (title, index) => `
        <article class="premiere-card">
          <button type="button" class="premiere-select" aria-pressed="false">
            <span class="premiere-num">${String(index + 1).padStart(2, "0")}</span>
            <span class="premiere-poster">
              <span class="movie-poster-fallback is-typographic is-amber" aria-hidden="true">
                <span class="movie-poster-fallback-mark">${title.slice(0, 1)}</span>
                <span class="movie-poster-fallback-title">${title}</span>
              </span>
            </span>
            <span class="premiere-card-copy">
              <strong>${title}</strong>
              <span class="premiere-meta">${index % 4 === 3 ? "" : "2026 · 100 min · Drama"}</span>
              ${index === 0 ? '<span class="premiere-pick-count">2 picks</span>' : ""}
            </span>
          </button>
          <div class="premiere-actions">
            <button type="button" class="premiere-about">About</button>
            <div class="premiere-watch">
              ${
                index % 3 === 2
                  ? ""
                  : `<div class="watch-compact">
                      <span class="watch-compact-label">Where to watch</span>
                      <span class="watch-compact-providers">
                        <span class="watch-provider">Netflix</span>
                        <span class="watch-provider">Prime Video</span>
                      </span>
                      <a class="watch-source-link" href="#">via JustWatch</a>
                    </div>`
              }
            </div>
          </div>
        </article>`,
    )
    .join("");

  return `<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <style>${styles}</style>
    <style>${premiere}</style>
    <style>${testCss}</style>
    <title>Finalist layout check</title>
  </head>
  <body>
    <div class="test-frame${classic ? " is-classic" : ""}" data-test-frame>
      <section class="premiere-final">
        <div class="premiere-final-inner">
          <header class="premiere-final-head">
            <p class="eyebrow">Final round · Friday Film Club</p>
            <h1 class="display">${count} movies. <em>One stage.</em></h1>
            <p class="lede">${count} ${count === 1 ? "movie" : "movies"} made it through. Pick every movie you'd watch — a movie needs everyone's pick to win.</p>
          </header>
          <div class="premiere-lineup">${cards}</div>
        </div>
        <div class="premiere-bar">
          <div class="premiere-status">Pick at least one movie to lock in.</div>
          <button type="button" class="btn btn-primary btn-md" disabled>Lock in 0 movies</button>
        </div>
      </section>
    </div>
  </body>
</html>`;
}

const cases = [
  { label: "3 @ 1600x1000", count: 3, width: 1600, height: 1000, rows: [3], min: 270, max: 290 },
  {
    label: "3 @ 1024x768",
    count: 3,
    width: 1024,
    height: 768,
    classic: true,
    rows: [3],
    min: 195,
    max: 205,
  },
  {
    label: "3 @ 800x900",
    count: 3,
    width: 800,
    height: 900,
    classic: true,
    rows: [3],
    min: 200,
    max: 215,
  },
  { label: "4 @ 1600x1000", count: 4, width: 1600, height: 1000, rows: [4], min: 230, max: 250 },
  {
    label: "4 @ 1024x768",
    count: 4,
    width: 1024,
    height: 768,
    classic: true,
    rows: [4],
    min: 195,
    max: 205,
  },
  {
    label: "4 @ 800x900",
    count: 4,
    width: 800,
    height: 900,
    classic: true,
    rows: [4],
    min: 170,
    max: 180,
  },
  { label: "5 @ 1600x1000", count: 5, width: 1600, height: 1000, rows: [5], min: 180, max: 195 },
  { label: "5 @ 1440x900", count: 5, width: 1440, height: 900, rows: [5], min: 180, max: 195 },
  {
    label: "5 @ 1024x768",
    count: 5,
    width: 1024,
    height: 768,
    classic: true,
    rows: [5],
    min: 172,
    max: 185,
  },
  {
    label: "5 @ 900x900",
    count: 5,
    width: 900,
    height: 900,
    classic: true,
    rows: [4, 1],
    fixed: 172,
  },
  {
    label: "5 @ 800x900",
    count: 5,
    width: 800,
    height: 900,
    classic: true,
    rows: [4, 1],
    fixed: 172,
  },
  { label: "6 @ 1600x1000", count: 6, width: 1600, height: 1000, rows: [4, 2], fixed: 220 },
  { label: "6 @ 1440x900", count: 6, width: 1440, height: 900, rows: [4, 2], fixed: 220 },
  {
    label: "6 @ 1024x768",
    count: 6,
    width: 1024,
    height: 768,
    classic: true,
    rows: [4, 2],
    fixed: 220,
  },
  {
    label: "6 @ 800x900",
    count: 6,
    width: 800,
    height: 900,
    classic: true,
    rows: [3, 3],
    fixed: 220,
  },
  { label: "7 @ 1600x1000", count: 7, width: 1600, height: 1000, rows: [4, 3], fixed: 220 },
  { label: "7 @ 1440x900", count: 7, width: 1440, height: 900, rows: [4, 3], fixed: 220 },
  {
    label: "7 @ 1024x768",
    count: 7,
    width: 1024,
    height: 768,
    classic: true,
    rows: [4, 3],
    fixed: 220,
  },
  {
    label: "7 @ 800x900",
    count: 7,
    width: 800,
    height: 900,
    classic: true,
    rows: [3, 3, 1],
    fixed: 220,
  },
  { label: "8 @ 1600x1000", count: 8, width: 1600, height: 1000, rows: [5, 3], fixed: 176 },
  { label: "8 @ 1440x900", count: 8, width: 1440, height: 900, rows: [5, 3], fixed: 176 },
  {
    label: "8 @ 1024x768",
    count: 8,
    width: 1024,
    height: 768,
    classic: true,
    rows: [5, 3],
    fixed: 176,
  },
  {
    label: "8 @ 800x900",
    count: 8,
    width: 800,
    height: 900,
    classic: true,
    rows: [3, 3, 2],
    fixed: 176,
  },
  { label: "10 @ 1600x1000", count: 10, width: 1600, height: 1000, rows: [5, 5], fixed: 176 },
  { label: "10 @ 1440x900", count: 10, width: 1440, height: 900, rows: [5, 5], fixed: 176 },
  {
    label: "10 @ 1024x768",
    count: 10,
    width: 1024,
    height: 768,
    classic: true,
    rows: [5, 5],
    fixed: 176,
  },
  {
    label: "10 @ 800x900",
    count: 10,
    width: 800,
    height: 900,
    classic: true,
    rows: [3, 3, 3, 1],
    fixed: 176,
  },
  {
    label: "10 @ 390x844",
    count: 10,
    width: 390,
    height: 844,
    rows: [2, 2, 2, 2, 2],
    min: 160,
    max: 180,
  },
  {
    label: "2 @ 1024x768",
    count: 2,
    width: 1024,
    height: 768,
    classic: true,
    rows: [2],
    min: 195,
    max: 205,
  },
  { label: "2 @ 1440x900", count: 2, width: 1440, height: 900, rows: [2], min: 240, max: 260 },
  { label: "1 @ 1440x1000", count: 1, width: 1440, height: 1000, rows: [1], min: 270, max: 290 },
  { label: "1 @ 1440x1100", count: 1, width: 1440, height: 1100, rows: [1], min: 320, max: 340 },
];

const browser = await launchBrowser();
const { checks, errors, check, watch } = createRecorder();

try {
  for (const test of cases) {
    const page = await browser.newPage({
      viewport: { width: test.width, height: test.height },
    });
    watch(page, test.label);
    await page.setContent(fixture(test.count, test.classic), { waitUntil: "load" });
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(30);

    const result = await page.evaluate(() => {
      const frame = document.querySelector("[data-test-frame]");
      const lineup = document.querySelector(".premiere-lineup");
      const cards = Array.from(document.querySelectorAll(".premiere-card"));
      const frameRect = frame.getBoundingClientRect();
      const rows = new Map();
      const watchByRow = new Map();
      const aboutByRow = new Map();

      for (const card of cards) {
        const rect = card.getBoundingClientRect();
        const top = Math.round(rect.top);
        rows.set(top, (rows.get(top) ?? 0) + 1);
        const watch = card.querySelector(".premiere-watch")?.getBoundingClientRect();
        const about = card.querySelector(".premiere-about")?.getBoundingClientRect();
        if (watch) {
          const row = watchByRow.get(top) ?? { tops: [], heights: [] };
          row.tops.push(Math.round(watch.top));
          row.heights.push(Math.round(watch.height));
          watchByRow.set(top, row);
        }
        if (about) {
          const bottoms = aboutByRow.get(top) ?? [];
          bottoms.push(Math.round(about.bottom));
          aboutByRow.set(top, bottoms);
        }
      }

      const centered = (element, within) => {
        const range = document.createRange();
        range.selectNodeContents(element);
        const rect = range.getBoundingClientRect();
        const bounds = within.getBoundingClientRect();
        return Math.abs((rect.left + rect.right) / 2 - (bounds.left + bounds.right) / 2) <= 2;
      };
      const watchCentered = [];
      for (const card of cards) {
        const compact = card.querySelector(".premiere-watch .watch-compact");
        if (!(compact instanceof HTMLElement)) continue;
        const providers = compact.querySelector(".watch-compact-providers");
        const source = compact.querySelector(".watch-source-link");
        watchCentered.push(
          (providers instanceof HTMLElement ? centered(providers, compact) : true) &&
            (source instanceof HTMLElement ? centered(source, compact) : true),
        );
      }

      const copyGaps = [];
      for (const card of cards) {
        const title = card.querySelector(".premiere-card-copy strong");
        const meta = card.querySelector(".premiere-card-copy .premiere-meta");
        if (!(title instanceof HTMLElement) || !(meta instanceof HTMLElement)) continue;
        const range = document.createRange();
        range.selectNodeContents(title);
        const titleRect = range.getBoundingClientRect();
        copyGaps.push(Math.max(0, Math.round(meta.getBoundingClientRect().top - titleRect.bottom)));
      }

      const pick = document.querySelector(".premiere-pick-count");

      return {
        rows: Array.from(rows.values()),
        widths: cards.map((card) => Math.round(card.getBoundingClientRect().width)),
        watchAligned: Array.from(watchByRow.values()).every(
          (row) => Math.max(...row.tops) - Math.min(...row.tops) <= 2,
        ),
        watchReserved: Array.from(watchByRow.values()).every((row) =>
          row.heights.every((height) => height >= 88),
        ),
        watch: Array.from(watchByRow.values()).flatMap((row) =>
          row.tops.map((top, index) => ({ top, height: row.heights[index] })),
        ),
        about: Array.from(aboutByRow.values()).flat(),
        watchBelowAbout: cards.every((card) => {
          const about = card.querySelector(".premiere-about")?.getBoundingClientRect();
          const watch = card.querySelector(".premiere-watch")?.getBoundingClientRect();
          return Boolean(about && watch && about.bottom <= watch.top + 1);
        }),
        watchCentered: watchCentered.length > 0 && watchCentered.every(Boolean),
        copyGap: copyGaps.length ? Math.max(...copyGaps) : 0,
        pickCentered: pick instanceof HTMLElement && getComputedStyle(pick).alignSelf === "center",
        contained: cards.every((card) => {
          const rect = card.getBoundingClientRect();
          return rect.left >= frameRect.left - 0.5 && rect.right <= frameRect.right + 0.5;
        }),
        lineupOverflow: lineup.scrollWidth > lineup.clientWidth + 1,
        frameOverflow: frame.scrollWidth > frame.clientWidth + 1,
      };
    });

    check(
      `${test.label}: rows`,
      JSON.stringify(result.rows) === JSON.stringify(test.rows),
      JSON.stringify(result.rows),
    );
    check(
      `${test.label}: widths`,
      test.fixed === undefined
        ? result.widths.every((width) => width >= test.min && width <= test.max)
        : result.widths.every((width) => width === test.fixed),
      JSON.stringify(result.widths),
    );
    check(`${test.label}: provider rows align`, result.watchAligned, JSON.stringify(result.watch));
    check(
      `${test.label}: provider rows reserve space`,
      result.watchReserved,
      JSON.stringify(result.watch),
    );
    check(
      `${test.label}: where to watch sits under About`,
      result.watchBelowAbout,
      JSON.stringify(result.about),
    );
    check(`${test.label}: where to watch is centered`, result.watchCentered);
    check(`${test.label}: title and meta stay tight`, result.copyGap <= 6, String(result.copyGap));
    check(`${test.label}: pick count is centered`, result.pickCentered);
    check(
      `${test.label}: cards inside the viewport`,
      result.contained && !result.lineupOverflow,
      JSON.stringify({
        contained: result.contained,
        lineupOverflow: result.lineupOverflow,
        frameOverflow: result.frameOverflow,
      }),
    );

    await page.close();
  }

  check(
    "no unexpected console errors",
    unexpectedErrors(errors).length === 0,
    JSON.stringify(errors),
  );
} catch (error) {
  console.error(error);
  process.exitCode = 1;
} finally {
  await browser.close();
  console.log(JSON.stringify({ checks, errors }, null, 2));
}
