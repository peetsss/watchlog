import {
  assertHoverChanges,
  assertRatingTargets,
  base,
  createRecorder,
  deleteLobbies,
  deleteWatchProviders,
  launchBrowser,
  login,
  movieIdByTmdbId,
  outputDir,
  resetLobbies,
  seedWatchProviders,
  setLobbyPool,
  settle,
  startGroupNight,
  unexpectedErrors,
} from "./lib/verify.mjs";

const out = await outputDir("detail");
const browser = await launchBrowser();
const { checks, errors, check, watch } = createRecorder();
const lobbyIds = [];
const inceptionId = movieIdByTmdbId(27205);

seedWatchProviders(inceptionId);

try {
  resetLobbies();
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const page = await context.newPage();
  watch(page, "detail");
  const filmParam = () => new URL(page.url()).searchParams.get("film");

  await login(page, "alice");
  const lobbyId = await startGroupNight(page);
  lobbyIds.push(lobbyId);
  setLobbyPool(lobbyId, [inceptionId]);
  await page.getByText("What should we watch?").waitFor();
  await page.getByRole("button", { name: /you, waiting/ }).click();
  await page.getByRole("button", { name: /Start with 1 ready/i }).click();
  await page.getByRole("heading", { name: "The reel." }).waitFor({ timeout: 10_000 });
  const playingWatchSource = page.locator(".reel-details .watch-source-link");
  await playingWatchSource.waitFor({ timeout: 10_000 });
  await assertHoverChanges(page, check, "playing watch source", playingWatchSource);

  const trigger = page.getByRole("button", { name: /Open details for Inception/ });
  await trigger.click();
  const dialog = page.getByRole("dialog");
  await dialog.waitFor();
  await settle(page, 500);

  check(
    "detail shows the current movie",
    await dialog.getByRole("heading", { name: "Inception" }).isVisible(),
  );
  check(
    "detail shows the story",
    await dialog.getByRole("heading", { name: "The story" }).isVisible(),
  );
  check(
    "detail shows credits",
    await dialog.getByRole("heading", { name: "The credits" }).isVisible(),
  );
  const directorRow = dialog.locator(".detail-credits div").filter({ hasText: "Director" });
  await directorRow.waitFor({ timeout: 10_000 });
  check("detail shows the director", (await directorRow.innerText()).includes("Christopher Nolan"));
  const writersRow = dialog.locator(".detail-credits div").filter({ hasText: "Writers" });
  await writersRow.waitFor({ timeout: 10_000 });
  check("detail shows the writers", (await writersRow.innerText()).includes("Christopher Nolan"));
  const castRow = dialog.locator(".detail-credits div").filter({ hasText: "Cast" });
  await castRow.waitFor({ timeout: 10_000 });
  check("detail shows the cast", (await castRow.innerText()).includes("Leonardo DiCaprio"));
  const detailOrder = (await dialog.locator(".detail-body .detail-section h3").allInnerTexts()).map(
    (heading) => heading.toLowerCase(),
  );
  check(
    "detail sections keep story, credits, ratings, watch order",
    JSON.stringify(detailOrder.slice(detailOrder.indexOf("the story"))) ===
      JSON.stringify(["the story", "the credits", "ratings & links", "where to watch"]),
    JSON.stringify(detailOrder),
  );
  const footerText = await dialog.locator(".detail-footer").innerText();
  check("detail footer omits the group name", !footerText.includes("Friday Film Club"), footerText);
  check(
    "detail shows where to watch",
    await dialog.getByRole("heading", { name: "Where to watch" }).isVisible(),
  );
  await assertRatingTargets(page, check, "detail", dialog.locator(".movie-rating-link"));
  await assertHoverChanges(
    page,
    check,
    "detail rating link",
    dialog.locator(".movie-rating-link").first(),
  );
  const justWatchLink = dialog.getByRole("link", { name: /Watch options by JustWatch/i });
  await justWatchLink.waitFor({ timeout: 10_000 });
  check("detail carries JustWatch attribution", await justWatchLink.isVisible());
  await assertHoverChanges(
    page,
    check,
    "detail watch link",
    dialog.locator(".watch-attribution a").first(),
  );
  const tmdbLink = dialog.getByRole("link", { name: /See all on TMDB/i });
  await tmdbLink.waitFor({ timeout: 10_000 });
  const tmdbHref = await tmdbLink.getAttribute("href");
  const tmdbUrl = tmdbHref ? new URL(tmdbHref) : null;
  check(
    "detail carries the TMDB link for the movie",
    tmdbUrl?.hostname === "www.themoviedb.org" &&
      /^\/movie\/27205(?:-[^/]+)?\/watch$/.test(tmdbUrl.pathname) &&
      tmdbUrl.searchParams.get("locale") === "PL",
    tmdbHref ?? "",
  );
  check(
    "detail omits the room context",
    (await dialog.getByText("In the room").count()) === 0 &&
      (await dialog.getByText("You haven't voted on this one yet.").count()) === 0,
  );
  check("detail URL carries the catalog id", filmParam() === String(inceptionId), page.url());
  await page.screenshot({ path: `${out}/01-detail-desktop.png`, fullPage: true });

  await page.keyboard.press("1");
  await page.waitForTimeout(350);
  check("room keyboard shortcuts are blocked by the sheet", filmParam() === String(inceptionId));

  await page.keyboard.press("Escape");
  await dialog.waitFor({ state: "detached" });
  check("escape removes the movie parameter", filmParam() === null, page.url());
  const focused = await page.evaluate(() => ({
    tag: document.activeElement?.tagName,
    label: document.activeElement?.getAttribute("aria-label"),
  }));
  check(
    "focus returns to the trigger",
    focused.tag === "BUTTON" && focused.label === "Open details for Inception",
    JSON.stringify(focused),
  );

  await page.goto(`${base}/lobby/${lobbyId}?film=${inceptionId}`, { waitUntil: "networkidle" });
  await page.getByRole("dialog").waitFor();
  check("deep link opens the sheet", await page.getByRole("dialog").isVisible());
  await page.reload({ waitUntil: "networkidle" });
  await page.getByRole("dialog").waitFor();
  check("refresh keeps the sheet", await page.getByRole("dialog").isVisible());

  await page.setViewportSize({ width: 390, height: 844 });
  await settle(page, 400);
  const metrics = await page.evaluate(() => {
    const sheet = document.querySelector(".detail-sheet")?.getBoundingClientRect();
    const footer = document.querySelector(".detail-footer")?.getBoundingClientRect();
    const body = document.querySelector(".detail-body");
    return {
      sheetTop: sheet?.top,
      sheetBottom: sheet?.bottom,
      footerBottom: footer?.bottom,
      bodyScrollHeight: body?.scrollHeight,
      bodyClientHeight: body?.clientHeight,
      bodyOverflowY: body ? getComputedStyle(body).overflowY : null,
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    };
  });
  check("mobile sheet reaches the bottom", metrics.sheetBottom === 844, JSON.stringify(metrics));
  check("mobile sheet leaves a top strip", (metrics.sheetTop ?? 0) > 40, JSON.stringify(metrics));
  check("mobile footer stays visible", metrics.footerBottom === 844, JSON.stringify(metrics));
  check(
    "mobile sheet body is scrollable",
    ["auto", "scroll"].includes(metrics.bodyOverflowY),
    JSON.stringify(metrics),
  );
  check(
    "mobile has no horizontal overflow",
    metrics.scrollWidth <= metrics.innerWidth,
    JSON.stringify(metrics),
  );
  await assertRatingTargets(
    page,
    check,
    "390x844 detail",
    page.locator(".detail-sheet .movie-rating-link"),
  );
  await page.screenshot({ path: `${out}/02-detail-mobile.png`, fullPage: true });

  await page.getByRole("dialog").getByRole("button", { name: "Close movie details" }).click();
  await page.getByRole("dialog").waitFor({ state: "detached" });
  await page.setViewportSize({ width: 1440, height: 1000 });

  await page.locator(".reel-choice", { hasText: "I'm in" }).click();
  await page.getByText("Everyone was in.").waitFor({ timeout: 10_000 });
  await page.getByRole("button", { name: /Finish the reel/ }).click();
  await page.getByRole("heading", { name: /1 movie. One stage./ }).waitFor({ timeout: 10_000 });
  await page.getByRole("button", { name: /Inception.*Select Inception/ }).click();
  await page.getByRole("button", { name: "Lock in 1 movie" }).click();
  await page.getByText("Everyone has picked. Roll the premiere.").waitFor({ timeout: 10_000 });
  await page.getByRole("button", { name: /Roll the pick/ }).click();
  await page.locator(".premiere-winner").waitFor({ timeout: 10_000 });
  await page.setViewportSize({ width: 1280, height: 720 });
  await settle(page, 400);
  const singleWinnerViewport = await page.evaluate(() => {
    const shell = document.querySelector(".lobby-shell");
    return {
      shellClientHeight: shell?.clientHeight ?? 0,
      shellScrollHeight: shell?.scrollHeight ?? 0,
      documentScrollHeight: document.documentElement.scrollHeight,
      innerHeight: window.innerHeight,
    };
  });
  check(
    "single winner fits a short laptop viewport without scrolling",
    singleWinnerViewport.shellScrollHeight <= singleWinnerViewport.shellClientHeight &&
      singleWinnerViewport.documentScrollHeight <= singleWinnerViewport.innerHeight,
    JSON.stringify(singleWinnerViewport),
  );
  await page.mouse.move(640, 360);
  await page.mouse.wheel(0, 500);
  await page.waitForTimeout(100);
  const singleWinnerScroll = await page.evaluate(() => ({
    shell: document.querySelector(".lobby-shell")?.scrollTop ?? 0,
    window: window.scrollY,
  }));
  check(
    "single winner ignores mouse wheel scrolling",
    singleWinnerScroll.shell === 0 && singleWinnerScroll.window === 0,
    JSON.stringify(singleWinnerScroll),
  );
  await page.setViewportSize({ width: 1440, height: 1000 });
  await settle(page, 300);

  await page.getByRole("button", { name: "About the movie" }).click();
  const winnerDialog = page.getByRole("dialog");
  await winnerDialog.waitFor();
  await settle(page, 400);
  check(
    "winner detail is marked as tonight's pick",
    await winnerDialog.getByText("Tonight's pick", { exact: true }).isVisible(),
  );
  check(
    "winner detail notes the room's verdict",
    await winnerDialog.getByText("The room has spoken", { exact: true }).isVisible(),
  );
  await page.screenshot({ path: `${out}/03-detail-winner.png`, fullPage: true });
  await winnerDialog.getByRole("button", { name: "Close movie details" }).click();

  const meaningful = unexpectedErrors(errors);
  check("no unexpected console or page errors", meaningful.length === 0, meaningful.join(" | "));
} finally {
  deleteLobbies(lobbyIds);
  deleteWatchProviders(inceptionId);
  await browser.close();
}

console.log(JSON.stringify({ checks, errors, screenshots: out }, null, 2));
if (unexpectedErrors(errors).length) process.exitCode = 1;
