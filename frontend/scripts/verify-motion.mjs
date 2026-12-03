import { readFile } from "node:fs/promises";
import { createRecorder, launchBrowser, unexpectedErrors } from "./lib/verify.mjs";

const styles = await readFile(new URL("../src/styles.css", import.meta.url), "utf8");
const reel = await readFile(new URL("../src/pages/lobby/reel.css", import.meta.url), "utf8");
const landing = await readFile(new URL("../src/pages/landing/room.css", import.meta.url), "utf8");
const premiere = await readFile(
  new URL("../src/pages/lobby/premiere.css", import.meta.url),
  "utf8",
);

const html = `<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8">
    <style>${styles}</style>
    <style>${reel}</style>
    <style>${landing}</style>
    <style>${premiere}</style>
    <style>html, body { margin: 0; padding: 0; }</style>
  </head>
  <body>
    <div class="reel-bg is-active"></div>
    <article class="reel-card is-current"><div class="reel-copy"></div></article>
    <div class="reel-result"></div>
    <span class="reel-ballot-line"></span>
    <div class="landing-pick-winner">
      <div class="landing-winner-poster"></div>
      <div class="landing-winner-copy"></div>
    </div>
    <span class="premiere-pick-count"></span>
    <span class="ready-mark is-ready"><svg></svg></span>
    <div class="pull-refresh is-settling"></div>
  </body>
</html>`;

const expected = [
  [".reel-bg.is-active", "reelBgIn"],
  [".reel-card.is-current", "reelFrameIn"],
  [".reel-card.is-current .reel-copy", "reelCopyIn"],
  [".reel-result", "reelResultIn"],
  [".reel-ballot-line", "reelBallotIn"],
  [".landing-pick-winner", "landingWinnerIn"],
  [".landing-winner-poster", "landingWinnerPosterIn"],
  [".landing-winner-copy", "landingWinnerCopyIn"],
  [".premiere-pick-count", "pickCountIn"],
  [".ready-mark.is-ready", "readyMarkIn"],
  [".ready-mark.is-ready svg", "readyCheckIn"],
];

const browser = await launchBrowser();
const { checks, errors, check, watch } = createRecorder();

try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  watch(page, "motion");
  await page.setContent(html, { waitUntil: "load" });
  await page.emulateMedia({ reducedMotion: "no-preference" });

  for (const [selector, name] of expected) {
    const actual = await page
      .locator(selector)
      .evaluate((element) => getComputedStyle(element).animationName);
    check(`${selector} animates with ${name}`, actual === name, actual);
  }

  await page.emulateMedia({ reducedMotion: "reduce" });

  for (const [selector] of expected) {
    const actual = await page
      .locator(selector)
      .evaluate((element) => getComputedStyle(element).animationName);
    check(`${selector} is disabled under reduced motion`, actual === "none", actual);
  }

  const settleDuration = await page
    .locator(".pull-refresh.is-settling")
    .evaluate((element) => getComputedStyle(element).transitionDuration);
  check(
    "pull-to-refresh settle is disabled under reduced motion",
    Number.parseFloat(settleDuration) <= 0.001,
    settleDuration,
  );

  check(
    "no unexpected console errors",
    unexpectedErrors(errors).length === 0,
    JSON.stringify(errors),
  );
  await page.close();
} catch (error) {
  console.error(error);
  process.exitCode = 1;
} finally {
  await browser.close();
  console.log(JSON.stringify({ checks, errors }, null, 2));
}
