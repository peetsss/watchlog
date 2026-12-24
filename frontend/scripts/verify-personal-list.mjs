import {
  addFilmFromApi,
  assertTargets,
  base,
  createGroupFromApi,
  createRecorder,
  csrfHeaders,
  deleteGroups,
  deleteLobbies,
  deleteUsers,
  deleteVerifyMovieEmbeddings,
  launchBrowser,
  lobbyPool,
  movieIdByTmdbId,
  outputDir,
  register,
  runAxe,
  seedMovieEmbedding,
  setLobbyPool,
  settle,
  startOpenNight,
  unexpectedErrors,
} from "./lib/verify.mjs";

const out = await outputDir("list");
const browser = await launchBrowser();
const { checks, errors, check, watch } = createRecorder();
const username = `verify_list_${Date.now()}`;
const memberUsername = `verify_list_member_${Date.now()}`;
const claimerUsername = `verify_list_claim_${Date.now()}`;
const openUsername = `verify_list_open_${Date.now()}`;
const groups = [];
const lobbyIds = [];
const assertNoOverflow = async (page, label) => {
  const result = await page.evaluate(() => ({
    documentOverflow: document.documentElement.scrollWidth > window.innerWidth + 1,
    width: window.innerWidth,
    scrollWidth: document.documentElement.scrollWidth,
  }));
  check(label, !result.documentOverflow, JSON.stringify(result));
};

const setRangeValue = async (locator, value) => {
  await locator.evaluate((element, next) => {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
    setter?.call(element, String(next));
    element.dispatchEvent(new Event("input", { bubbles: true }));
    element.dispatchEvent(new Event("change", { bubbles: true }));
  }, value);
};

const readCardEditorBounds = async (cardLocator) => {
  await cardLocator.locator(".personal-score-editor").waitFor({ timeout: 10_000 });
  return cardLocator.evaluate((card) => {
    const round = (value) => Math.round(value * 10) / 10;
    const cardRect = card.getBoundingClientRect();
    const editor = card.querySelector(".personal-score-editor");
    const editorRect = editor?.getBoundingClientRect();
    const slider = card.querySelector(".personal-score-range");
    const buttons = Array.from(card.querySelectorAll(".personal-score-actions .btn")).map(
      (button) => button.getBoundingClientRect(),
    );
    return {
      cardTop: round(cardRect.top),
      cardBottom: round(cardRect.bottom),
      cardLeft: round(cardRect.left),
      cardRight: round(cardRect.right),
      editorTop: round(editorRect?.top ?? 0),
      editorBottom: round(editorRect?.bottom ?? 0),
      editorLeft: round(editorRect?.left ?? 0),
      editorRight: round(editorRect?.right ?? 0),
      buttonsLeft: buttons.length ? round(Math.min(...buttons.map((rect) => rect.left))) : 0,
      buttonsRight: buttons.length ? round(Math.max(...buttons.map((rect) => rect.right))) : 0,
      minButtonHeight: buttons.length
        ? Math.round(Math.min(...buttons.map((rect) => rect.height)))
        : 0,
      sliderHeight: Math.round(slider?.getBoundingClientRect().height ?? 0),
      buttonCount: buttons.length,
    };
  });
};

const editorFitsCard = (bounds) =>
  bounds.buttonCount > 0 &&
  bounds.editorTop >= bounds.cardTop - 0.5 &&
  bounds.editorBottom <= bounds.cardBottom + 0.5 &&
  bounds.editorLeft >= bounds.cardLeft - 0.5 &&
  bounds.editorRight <= bounds.cardRight + 0.5 &&
  bounds.buttonsLeft >= bounds.cardLeft - 0.5 &&
  bounds.buttonsRight <= bounds.cardRight + 0.5 &&
  bounds.minButtonHeight >= 44 &&
  bounds.sliderHeight >= 44;

const waitForListWrite = (page, method) =>
  page.waitForResponse(
    (response) =>
      response.url().includes("/api/me/list") &&
      response.request().method() === method &&
      response.ok(),
    { timeout: 10_000 },
  );

let context;
let page;
let completed = false;

try {
  const inceptionId = movieIdByTmdbId(27205);
  const darkKnightId = movieIdByTmdbId(155);
  const interstellarId = movieIdByTmdbId(157336);

  context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  page = await context.newPage();
  watch(page, "list");

  await register(page, username);
  await page.waitForLoadState("networkidle");

  const listResponse = await page.goto(`${base}/list`, { waitUntil: "networkidle" });
  check(
    "the /list route serves the SPA",
    listResponse?.status() === 200,
    String(listResponse?.status()),
  );
  await page.getByRole("heading", { name: "My list", level: 1 }).waitFor({ timeout: 10_000 });
  check(
    "sidebar links to My list",
    (await page
      .locator(".side-nav")
      .getByRole("link", { name: "My list" })
      .getAttribute("href")) === "/list",
  );
  check(
    "My list links to personal Search instead of inline add search",
    (await page.getByRole("link", { name: "Add a movie", exact: true }).getAttribute("href")) ===
      "/search?from=list" &&
      (await page.getByLabel("Search titles to add to My list").count()) === 0,
  );

  const sectionHeadings = await page.locator(".list-section-title").allInnerTexts();
  check(
    "My list shows the three ordered sections",
    JSON.stringify(sectionHeadings.map((text) => text.trim())) ===
      JSON.stringify(["Want to watch", "Seen", "Watched"]),
    JSON.stringify(sectionHeadings),
  );
  const wantSection = page.getByRole("region", { name: "Want to watch" });
  const seenSection = page.getByRole("region", { name: "Seen" });
  const watchedSection = page.getByRole("region", { name: "Watched" });
  for (const section of [wantSection, seenSection, watchedSection]) {
    check(
      "empty My list section shows a zero count",
      (await section.locator(".list-section-count").innerText()).trim() === "0",
    );
  }
  check(
    "empty Want to watch shows only the add-a-movie tile",
    (await wantSection.locator(".reels-add-tile").isVisible()) &&
      (await wantSection.locator(".list-empty-hint").count()) === 0,
  );
  for (const section of [seenSection, watchedSection]) {
    check(
      "empty My list section shows an empty hint",
      await section.locator(".list-empty-hint").isVisible(),
    );
  }
  await settle(page);
  await runAxe(page, check, "My list empty");
  await page.screenshot({ path: `${out}/01-list-empty.png`, fullPage: true });

  await page.setViewportSize({ width: 390, height: 844 });
  await page.reload({ waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "My list", level: 1 }).waitFor({ timeout: 10_000 });
  const mobileListLink = page.locator(".bottom-nav").getByRole("link", { name: "My list" });
  check("mobile bottom nav links to My list", await mobileListLink.isVisible());
  check(
    "mobile My list link is active",
    (await mobileListLink.getAttribute("class"))?.includes("is-active") ?? false,
  );
  await assertNoOverflow(page, "empty My list has no horizontal overflow on mobile");
  await assertTargets(
    page,
    check,
    "mobile bottom nav and add link targets are 44px",
    [".bottom-nav-link", ".reels-add-link"],
    44,
  );
  await page.setViewportSize({ width: 1440, height: 1000 });

  const group = await createGroupFromApi(context, `Verify List ${Date.now()}`);
  groups.push(group);
  await addFilmFromApi(context, group.id, 157336);
  await page.goto(`${base}/list`, { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "My list", level: 1 }).waitFor({ timeout: 10_000 });
  check(
    "adding a film to a group adds it to My list as Want to watch",
    (await wantSection.locator(".list-section-count").innerText()).trim() === "1" &&
      (await wantSection.locator(".personal-card").innerText()).includes("Interstellar") &&
      !(await wantSection.locator(".personal-card").innerText()).includes("Your score"),
  );

  check(
    "Want shelf add tile links to personal Search",
    (await wantSection
      .getByRole("link", { name: "Add a movie — Search the catalog" })
      .getAttribute("href")) === "/search?from=list",
  );
  const headerAddMovie = page.getByRole("link", { name: "Add a movie", exact: true });
  await headerAddMovie.click();
  await page.waitForURL(`${base}/search?from=list`, { timeout: 10_000 });
  const backToList = page.getByRole("link", { name: "Back to My list" });
  await backToList.waitFor({ timeout: 10_000 });
  const personalModeSummary = await page.evaluate(() => ({
    hasGroupSelector: document.querySelector(".group-select") !== null,
    hasGroupNote: document.querySelector(".search-note") !== null,
    lede: document.querySelector(".page-lede")?.textContent?.trim(),
  }));
  check(
    "My list Add a movie opens personal Search mode",
    !personalModeSummary.hasGroupSelector &&
      !personalModeSummary.hasGroupNote &&
      personalModeSummary.lede === "Find a movie or series to save to Want to watch." &&
      (await backToList.getAttribute("href")) === "/list",
    JSON.stringify(personalModeSummary),
  );

  await page.getByLabel("Search movies and series by title").fill("Inception");
  const inceptionCard = page.locator(".search-card").filter({ hasText: "Inception" }).first();
  await inceptionCard.waitFor({ timeout: 15_000 });
  await settle(page);
  await assertNoOverflow(page, "personal Search mode has no horizontal overflow on desktop");
  await runAxe(page, check, "personal Search mode");
  await page.screenshot({ path: `${out}/01b-personal-search.png`, fullPage: true });
  const addInception = inceptionCard.getByRole("button", {
    name: "Add to Want to watch: Inception",
  });
  check(
    "personal Search makes Want to watch the card's primary action",
    (await addInception.evaluate((element) => element.classList.contains("is-primary"))) &&
      (await inceptionCard.locator(".add-button").count()) === 0,
  );
  const addInceptionResponse = waitForListWrite(page, "PUT");
  await addInception.click();
  await addInceptionResponse;
  const addedInception = inceptionCard.getByRole("button", {
    name: "In Want to watch: Inception",
  });
  await addedInception.waitFor({ timeout: 10_000 });
  check(
    "personal Search result marks Inception as added to Want to watch",
    (await addedInception.getAttribute("aria-disabled")) === "true" &&
      (await page.getByText("Added Inception to Want to watch.").isVisible()),
  );
  check(
    "personal Search keeps focus on the Want action after adding",
    await addedInception.evaluate((element) => document.activeElement === element),
  );
  await runAxe(page, check, "personal Search added state");

  await page.getByLabel("Search movies and series by title").fill("The Dark Knight");
  const darkKnightCard = page
    .locator(".search-card")
    .filter({ hasText: "The Dark Knight" })
    .first();
  await darkKnightCard.waitFor({ timeout: 15_000 });
  await darkKnightCard.getByRole("button", { name: "Details for The Dark Knight" }).click();
  const searchDialog = page.getByRole("dialog");
  await searchDialog.waitFor({ timeout: 10_000 });
  const dialogFooterLabels = await searchDialog.locator(".dialog-footer button").allInnerTexts();
  check(
    "personal Search dialog keeps only Close in its footer",
    JSON.stringify(dialogFooterLabels.map((label) => label.trim())) === JSON.stringify(["Close"]),
    JSON.stringify(dialogFooterLabels),
  );
  await settle(page);
  await runAxe(page, check, "personal Search dialog");
  await page.screenshot({ path: `${out}/01c-personal-search-dialog.png`, fullPage: true });
  const addDarkKnight = searchDialog.getByRole("button", {
    name: "Add to Want to watch: The Dark Knight",
  });
  const addDarkKnightResponse = waitForListWrite(page, "PUT");
  await addDarkKnight.click();
  await addDarkKnightResponse;
  await searchDialog
    .getByRole("button", { name: "In Want to watch: The Dark Knight" })
    .waitFor({ timeout: 10_000 });
  check(
    "personal Search dialog adds The Dark Knight to Want to watch and stays open",
    (await searchDialog
      .getByRole("button", { name: "In Want to watch: The Dark Knight" })
      .getAttribute("aria-disabled")) === "true" &&
      (await searchDialog.isVisible()) &&
      (await searchDialog.getByRole("status").innerText()).includes(
        "Added The Dark Knight to Want to watch.",
      ),
  );
  await page.screenshot({
    path: `${out}/01d-personal-search-dialog-added.png`,
    fullPage: true,
  });
  await searchDialog.getByRole("button", { name: "Close", exact: true }).click();
  await searchDialog.waitFor({ state: "detached" });
  await backToList.click();
  await page.waitForURL(`${base}/list`, { timeout: 10_000 });
  await page.getByRole("heading", { name: "My list", level: 1 }).waitFor({ timeout: 10_000 });
  check(
    "Back to My list returns to My list after personal Search adds",
    (await wantSection.locator(".list-section-count").innerText()).trim() === "3",
  );

  await page.goto(`${base}/groups/${group.id}`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /About Interstellar/ }).click();
  const detailDialog = page.getByRole("dialog");
  await detailDialog.waitFor({ timeout: 10_000 });
  check(
    "movie detail sheet shows the My list section",
    await detailDialog.getByRole("heading", { name: "My list" }).isVisible(),
  );
  const interstellarWant = detailDialog.getByRole("button", {
    name: "Interstellar is in Want to watch",
  });
  await interstellarWant.waitFor({ timeout: 10_000 });
  check(
    "movie detail sheet shows the group-added Interstellar entry in my list",
    await interstellarWant.isDisabled(),
  );

  await detailDialog.getByRole("button", { name: "Score Interstellar" }).click();
  const detailScoreRange = detailDialog.getByRole("slider", { name: "Score for Interstellar" });
  await detailScoreRange.waitFor();
  await setRangeValue(detailScoreRange, "9.0");
  check(
    "detail score editor shows the chosen score",
    (await detailDialog.locator(".personal-score-value").innerText()).trim() === "9.0",
  );
  const detailScoreResponse = waitForListWrite(page, "PUT");
  await detailDialog.getByRole("button", { name: "Save score" }).click();
  await detailScoreResponse;
  await detailDialog
    .getByRole("button", { name: /Edit score for Interstellar: 9\.0/ })
    .waitFor({ timeout: 10_000 });
  check(
    "scoring from the detail sheet moves Interstellar to Watched",
    await detailDialog
      .getByRole("button", { name: /Edit score for Interstellar: 9\.0/ })
      .isVisible(),
  );
  await settle(page);
  await page.screenshot({ path: `${out}/02-detail-personal.png`, fullPage: true });
  await detailDialog.getByRole("button", { name: "Close", exact: true }).click();
  await detailDialog.waitFor({ state: "detached" });

  await page.goto(`${base}/list`, { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "My list", level: 1 }).waitFor({ timeout: 10_000 });
  check(
    "Want to watch lists both search adds",
    (await wantSection.locator(".list-section-count").innerText()).trim() === "2" &&
      (await wantSection.locator(".personal-card").allInnerTexts()).some((text) =>
        text.includes("Inception"),
      ) &&
      (await wantSection.locator(".personal-card").allInnerTexts()).some((text) =>
        text.includes("The Dark Knight"),
      ),
  );
  check(
    "Watched lists the detail score",
    (await watchedSection.locator(".list-section-count").innerText()).trim() === "1" &&
      (await watchedSection.locator(".personal-card").innerText()).includes("Interstellar") &&
      (await watchedSection.locator(".personal-card").innerText()).includes("9.0"),
  );
  check(
    "Seen is still empty",
    (await seenSection.locator(".list-section-count").innerText()).trim() === "0" &&
      (await seenSection.locator(".list-empty-hint").isVisible()),
  );
  await settle(page);
  await runAxe(page, check, "My list populated");
  await assertNoOverflow(page, "populated My list has no horizontal overflow on desktop");
  const desktopShelfSummary = await page.evaluate(() => ({
    rails: document.querySelectorAll(".reels-rail").length,
    grids: document.querySelectorAll(".personal-grid").length,
  }));
  check(
    "populated My list defaults to horizontal shelves",
    desktopShelfSummary.rails >= 2 && desktopShelfSummary.grids === 0,
    JSON.stringify(desktopShelfSummary),
  );

  await wantSection.getByLabel("Filter Want to watch", { exact: true }).fill("inception");
  await page.waitForFunction(() => {
    const section = document.getElementById("list-section-want")?.closest(".reels-section");
    return section?.querySelectorAll(".personal-card").length === 1;
  });
  check(
    "per-section filter filters Want to watch and updates the count",
    (await wantSection.locator(".personal-card").count()) === 1 &&
      (await wantSection.locator(".personal-card").innerText()).includes("Inception") &&
      (await wantSection.locator(".list-section-count").innerText()).trim() === "1 of 2",
  );
  await wantSection.getByRole("button", { name: "Clear Want to watch filter" }).click();
  await page.waitForFunction(() => {
    const section = document.getElementById("list-section-want")?.closest(".reels-section");
    return section?.querySelectorAll(".personal-card").length === 2;
  });

  await wantSection
    .locator(".personal-card")
    .filter({ hasText: "Inception" })
    .getByRole("button", {
      name: "Details for Inception",
    })
    .click();
  const listDetailDialog = page.getByRole("dialog");
  await listDetailDialog.waitFor({ timeout: 10_000 });
  check(
    "a My list card opens the full movie detail sheet",
    (await listDetailDialog.getByRole("heading", { name: "Inception" }).isVisible()) &&
      (await listDetailDialog.getByRole("heading", { name: "The story" }).isVisible()) &&
      (await listDetailDialog.getByRole("heading", { name: "The credits" }).isVisible()) &&
      (await listDetailDialog.getByRole("heading", { name: "My list" }).isVisible()),
  );
  await listDetailDialog.getByRole("button", { name: "Close", exact: true }).click();
  await listDetailDialog.waitFor({ state: "detached" });

  await wantSection.getByRole("button", { name: "See all Want to watch movies" }).click();
  const gridColumnCount = () =>
    wantSection
      .locator(".personal-grid")
      .evaluate((grid) => getComputedStyle(grid).gridTemplateColumns.split(" ").length);
  const desktopGridColumns = await gridColumnCount();
  await page.setViewportSize({ width: 1920, height: 1000 });
  await settle(page, 200);
  const wideGridColumns = await gridColumnCount();
  await page.setViewportSize({ width: 1100, height: 1000 });
  await settle(page, 200);
  const midGridColumns = await gridColumnCount();
  await page.setViewportSize({ width: 1024, height: 1000 });
  await settle(page, 200);
  const breakpointGridColumns = await gridColumnCount();
  await page.setViewportSize({ width: 1440, height: 1000 });
  await settle(page, 200);
  check(
    "See all expands a shelf into a three-column grid on desktop",
    desktopGridColumns === 3 &&
      wideGridColumns === 3 &&
      midGridColumns === 3 &&
      breakpointGridColumns === 2 &&
      (await wantSection
        .getByRole("button", { name: "Show less of Want to watch" })
        .getAttribute("aria-expanded")) === "true",
    JSON.stringify({
      desktopGridColumns,
      wideGridColumns,
      midGridColumns,
      breakpointGridColumns,
    }),
  );
  await runAxe(page, check, "My list expanded grid");
  await settle(page, 200);
  await page.screenshot({ path: `${out}/03b-list-see-all.png`, fullPage: true });
  await wantSection.getByRole("button", { name: "Show less of Want to watch" }).click();
  await wantSection.locator(".reels-rail").waitFor();
  await settle(page, 200);
  await page.screenshot({ path: `${out}/03-list-populated.png`, fullPage: true });

  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.reload({ waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "My list", level: 1 }).waitFor({ timeout: 10_000 });
  const reducedMotionCards = await page.evaluate(() => {
    const isZeroDuration = (value) =>
      value.split(",").every((part) => Number.parseFloat(part) <= 0.001);
    return Array.from(document.querySelectorAll(".personal-card")).map((card) => {
      const poster = card.querySelector(
        ".reels-card-poster img, .reels-card-poster .movie-poster-fallback",
      );
      const action = card.querySelector(".reels-actions .btn");
      return {
        animation: getComputedStyle(card).animationName,
        opacity: getComputedStyle(card).opacity,
        cardTransition: getComputedStyle(card).transitionDuration,
        posterTransition: poster ? getComputedStyle(poster).transitionDuration : null,
        actionTransition: action ? getComputedStyle(action).transitionDuration : null,
        transitionsDisabled:
          isZeroDuration(getComputedStyle(card).transitionDuration) &&
          Boolean(poster) &&
          isZeroDuration(getComputedStyle(poster).transitionDuration) &&
          Boolean(action) &&
          isZeroDuration(getComputedStyle(action).transitionDuration),
      };
    });
  });
  check(
    "reduced motion keeps My list cards visible without stagger or transitions",
    reducedMotionCards.length > 0 &&
      reducedMotionCards.every(
        (card) =>
          card.animation === "none" && Number(card.opacity) === 1 && card.transitionsDisabled,
      ),
    JSON.stringify(reducedMotionCards),
  );
  const reducedMotionCard = page.locator(".personal-card").first();
  await reducedMotionCard.hover();
  const reducedMotionHoverTransform = await reducedMotionCard.evaluate(
    (card) => getComputedStyle(card).transform,
  );
  check(
    "reduced motion disables My list card hover lift",
    reducedMotionHoverTransform === "none",
    reducedMotionHoverTransform,
  );
  await page.emulateMedia({ reducedMotion: "no-preference" });

  const wantInceptionCard = wantSection.locator(".personal-card").filter({ hasText: "Inception" });
  const markSeenResponse = waitForListWrite(page, "PUT");
  await wantInceptionCard.getByRole("button", { name: "Mark seen: Inception" }).click();
  await markSeenResponse;
  const seenInceptionCard = seenSection.locator(".personal-card").filter({ hasText: "Inception" });
  await seenInceptionCard.waitFor({ timeout: 10_000 });
  check(
    "marking seen moves Inception to Seen",
    (await wantSection.locator(".list-section-count").innerText()).trim() === "1" &&
      (await seenSection.locator(".list-section-count").innerText()).trim() === "1",
  );

  await seenInceptionCard.getByRole("button", { name: "Score Inception" }).click();
  const seenScoreRange = seenInceptionCard.getByRole("slider", { name: "Score for Inception" });
  await seenScoreRange.waitFor();
  await setRangeValue(seenScoreRange, "8.5");
  const seenScoreResponse = waitForListWrite(page, "PUT");
  await seenInceptionCard.getByRole("button", { name: "Save score" }).click();
  await seenScoreResponse;
  const watchedInceptionCard = watchedSection
    .locator(".personal-card")
    .filter({ hasText: "Inception" });
  await watchedInceptionCard.waitFor({ timeout: 10_000 });
  check(
    "scoring a seen entry moves it to Watched with the score",
    (await watchedSection.locator(".list-section-count").innerText()).trim() === "2" &&
      (await seenSection.locator(".list-section-count").innerText()).trim() === "0" &&
      (await watchedInceptionCard.locator(".personal-card-score").innerText()).includes("8.5"),
  );

  await watchedInceptionCard.getByRole("button", { name: "Edit score for Inception" }).click();
  const editScoreRange = watchedInceptionCard.getByRole("slider", { name: "Score for Inception" });
  await editScoreRange.waitFor();
  await setRangeValue(editScoreRange, "7.5");
  const editScoreResponse = waitForListWrite(page, "PUT");
  await watchedInceptionCard.getByRole("button", { name: "Save score" }).click();
  await editScoreResponse;
  await watchedInceptionCard.locator(".personal-score-editor").waitFor({ state: "detached" });
  await page.waitForFunction(() => {
    const cards = Array.from(document.querySelectorAll(".personal-card"));
    const card = cards.find((element) => element.textContent?.includes("Inception"));
    return card?.querySelector(".personal-card-score")?.textContent?.includes("7.5") ?? false;
  });
  check(
    "editing a watched score updates it inline",
    (await watchedInceptionCard.locator(".personal-card-score").innerText()).includes("7.5"),
  );

  await addFilmFromApi(context, group.id, 27205);
  await page.goto(`${base}/groups/${group.id}`, { waitUntil: "networkidle" });
  await page
    .getByRole("button", { name: /About Inception, club average 7\.5, 1 score/ })
    .waitFor({ timeout: 10_000 });
  check(
    "a score edited on My list appears in the group club score",
    await page
      .getByRole("button", { name: /About Inception, club average 7\.5, 1 score/ })
      .isVisible(),
  );

  const interstellarCard = page.locator(".watch-card").filter({ hasText: "Interstellar" });
  await interstellarCard.getByRole("button", { name: /About Interstellar/ }).click();
  const groupInterstellarDialog = page.getByRole("dialog");
  await groupInterstellarDialog.getByRole("button", { name: "Update your score" }).click();
  const groupScoreDialog = page.getByRole("dialog").last();
  const groupScoreRange = groupScoreDialog.getByRole("slider", { name: "Score for Interstellar" });
  await groupScoreRange.waitFor({ timeout: 10_000 });
  await setRangeValue(groupScoreRange, "8.0");
  const groupScoreResponse = page.waitForResponse(
    (response) =>
      response.url().includes(`/api/groups/${group.id}/films/`) &&
      response.url().endsWith("/score") &&
      response.request().method() === "PUT" &&
      response.ok(),
    { timeout: 10_000 },
  );
  await groupScoreDialog.getByRole("button", { name: "Save score" }).click();
  await groupScoreResponse;
  await page
    .getByRole("button", { name: /About Interstellar, club average 8\.0, 1 score/ })
    .waitFor({ timeout: 10_000 });
  check(
    "scoring a group film updates its club score",
    await page
      .getByRole("button", { name: /About Interstellar, club average 8\.0, 1 score/ })
      .isVisible(),
  );

  await page.goto(`${base}/list`, { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "My list", level: 1 }).waitFor({ timeout: 10_000 });
  const watchedInterstellarCard = watchedSection
    .locator(".personal-card")
    .filter({ hasText: "Interstellar" });
  await watchedInterstellarCard.waitFor({ timeout: 10_000 });
  check(
    "a score saved on the group page appears in My list",
    (await watchedInterstellarCard.locator(".personal-card-score").innerText()).includes("8.0"),
  );

  const clearScoreResponse = waitForListWrite(page, "PUT");
  await watchedInceptionCard
    .getByRole("button", { name: "Clear score for Inception and mark seen" })
    .click();
  await clearScoreResponse;
  await seenSection
    .locator(".personal-card")
    .filter({ hasText: "Inception" })
    .waitFor({ timeout: 10_000 });
  check(
    "clearing a score returns Inception to Seen",
    (await watchedSection.locator(".list-section-count").innerText()).trim() === "1" &&
      (await seenSection.locator(".list-section-count").innerText()).trim() === "1" &&
      !(await seenSection.locator(".personal-card").innerText()).includes("Your score"),
  );

  const wantDarkKnightCard = wantSection
    .locator(".personal-card")
    .filter({ hasText: "The Dark Knight" });
  const removeResponse = waitForListWrite(page, "DELETE");
  await wantDarkKnightCard
    .getByRole("button", { name: "Remove The Dark Knight from My list" })
    .click();
  await removeResponse;
  const emptyAddTile = wantSection.locator(".reels-rail .reels-add-tile");
  await emptyAddTile.waitFor({ timeout: 10_000 });
  check(
    "removing an entry clears it from the section and shows only the add tile",
    (await wantSection.locator(".list-section-count").innerText()).trim() === "0" &&
      (await emptyAddTile.isVisible()) &&
      (await wantSection.locator(".list-empty-hint").count()) === 0,
  );
  const removeToastDismiss = page.getByRole("button", { name: "Dismiss notification" });
  if (await removeToastDismiss.isVisible()) await removeToastDismiss.click();
  check(
    "empty Want to watch keeps the add-a-movie tile",
    (await emptyAddTile.getAttribute("href")) === "/search?from=list",
  );
  await page.getByRole("link", { name: "Add a movie", exact: true }).click();
  await page.waitForURL(`${base}/search?from=list`, { timeout: 10_000 });
  await page.getByLabel("Search movies and series by title").fill("Interstellar");
  const watchedCard = page.locator(".search-card").filter({ hasText: "Interstellar" }).first();
  await watchedCard.waitFor({ timeout: 15_000 });
  await watchedCard
    .getByRole("button", { name: "Edit score for Interstellar: 8.0" })
    .waitFor({ timeout: 10_000 });
  await settle(page);
  await runAxe(page, check, "personal Search watched status");
  await page.screenshot({ path: `${out}/03d-personal-search-watched.png`, fullPage: true });

  await page.getByLabel("Search movies and series by title").fill("Inception");
  const seenCard = page.locator(".search-card").filter({ hasText: "Inception" }).first();
  await seenCard.waitFor({ timeout: 15_000 });
  await seenCard.locator(".personal-status-chip.is-seen").waitFor({ timeout: 10_000 });
  check(
    "personal Search shows Seen as a status with Score as the primary action",
    (await seenCard.getByRole("button", { name: "Score Inception" }).isVisible()) &&
      (await seenCard.getByRole("button", { name: "Add to Want to watch: Inception" }).count()) ===
        0,
  );
  await page.screenshot({ path: `${out}/03e-personal-search-seen.png`, fullPage: true });

  await page.getByLabel("Search movies and series by title").fill("The Dark Knight");
  const readdCard = page.locator(".search-card").filter({ hasText: "The Dark Knight" }).first();
  await readdCard.waitFor({ timeout: 15_000 });
  await page.setViewportSize({ width: 390, height: 844 });
  await settle(page);
  await assertNoOverflow(page, "personal Search mode has no horizontal overflow on mobile");
  await runAxe(page, check, "personal Search mode mobile");
  await assertTargets(
    page,
    check,
    "mobile personal Search actions are 44px targets",
    [".personal-actions.is-list .personal-action"],
    44,
  );
  await page.screenshot({ path: `${out}/03c-personal-search-mobile.png`, fullPage: true });
  await readdCard.getByRole("button", { name: "Details for The Dark Knight" }).click();
  const mobileSearchDialog = page.getByRole("dialog");
  await mobileSearchDialog.waitFor({ timeout: 10_000 });
  await settle(page);
  await runAxe(page, check, "personal Search dialog mobile");
  await assertTargets(
    page,
    check,
    "mobile personal Search dialog actions are 44px targets",
    [".search-detail-personal .personal-action", ".search-dialog-close"],
    44,
  );
  await page.screenshot({
    path: `${out}/03c-personal-search-mobile-dialog.png`,
    fullPage: true,
  });
  await mobileSearchDialog.getByRole("button", { name: "Close", exact: true }).click();
  await mobileSearchDialog.waitFor({ state: "detached" });
  await page.setViewportSize({ width: 320, height: 844 });
  await settle(page, 200);
  await assertNoOverflow(page, "personal Search mode has no horizontal overflow at 320px");
  const narrowSearchLayout = await page.locator(".search-grid").evaluate((grid) => {
    const card = grid.querySelector(".search-card");
    return {
      columns: getComputedStyle(grid).gridTemplateColumns.split(" ").length,
      cardDisplay: card ? getComputedStyle(card).display : null,
      cardColumns: card ? getComputedStyle(card).gridTemplateColumns.split(" ").length : null,
    };
  });
  check(
    "personal Search uses single-column horizontal poster + body cards at 320px",
    narrowSearchLayout.columns === 1 &&
      narrowSearchLayout.cardDisplay === "grid" &&
      narrowSearchLayout.cardColumns === 2,
    JSON.stringify(narrowSearchLayout),
  );
  await page.screenshot({ path: `${out}/03c-personal-search-320.png`, fullPage: true });
  await page.setViewportSize({ width: 1440, height: 1000 });
  const readdAdd = readdCard.getByRole("button", {
    name: "Add to Want to watch: The Dark Knight",
  });
  const readdResponse = waitForListWrite(page, "PUT");
  await readdAdd.click();
  await readdResponse;
  await readdCard
    .getByRole("button", { name: "In Want to watch: The Dark Knight" })
    .waitFor({ timeout: 10_000 });
  await page.getByRole("link", { name: "Back to My list" }).click();
  await page.waitForURL(`${base}/list`, { timeout: 10_000 });
  await page.getByRole("heading", { name: "My list", level: 1 }).waitFor({ timeout: 10_000 });
  await wantSection
    .locator(".personal-card")
    .filter({ hasText: "The Dark Knight" })
    .waitFor({ timeout: 10_000 });
  check(
    "My list Add a movie adds a title to Want to watch",
    (await wantSection.locator(".list-section-count").innerText()).trim() === "1",
  );

  await page.reload({ waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "My list", level: 1 }).waitFor({ timeout: 10_000 });
  check(
    "My list state persists after reload",
    (await wantSection.locator(".list-section-count").innerText()).trim() === "1" &&
      (await seenSection.locator(".list-section-count").innerText()).trim() === "1" &&
      (await watchedSection.locator(".list-section-count").innerText()).trim() === "1" &&
      (await watchedSection.locator(".personal-card").innerText()).includes("8.0"),
  );

  await page.setViewportSize({ width: 390, height: 844 });
  await settle(page, 400);
  await page.locator(".bottom-nav").waitFor({ state: "visible" });
  check(
    "mobile bottom nav shows My list as active",
    (await page.locator(".bottom-nav-link.is-active").innerText()).trim() === "My list",
  );
  const mobileRail = wantSection.locator(".reels-rail");
  const mobileRailFits = await mobileRail.evaluate((rail) => ({
    clientWidth: rail.clientWidth,
    scrollWidth: rail.scrollWidth,
  }));
  const mobileScrollRight = wantSection.getByRole("button", {
    name: "Scroll Want to watch right",
  });
  check(
    "mobile shelf shows arrows and scrolls to the add-a-movie card",
    (await wantSection.locator(".reels-arrows").count()) === 1 &&
      mobileRailFits.scrollWidth > mobileRailFits.clientWidth + 1 &&
      (await mobileScrollRight.isEnabled()),
    JSON.stringify(mobileRailFits),
  );
  await mobileScrollRight.click();
  await page.waitForFunction(
    () => (document.querySelector("#list-shelf-want .reels-rail")?.scrollLeft ?? 0) > 0,
  );
  const mobileRailScrolled = await mobileRail.evaluate((rail) => rail.scrollLeft);
  check(
    "mobile shelf arrow scrolls the Want to watch rail",
    mobileRailScrolled > 0,
    String(mobileRailScrolled),
  );

  await wantSection.getByLabel("Filter Want to watch", { exact: true }).fill("dark");
  await wantSection.locator(".reels-section-clear").waitFor();
  check(
    "mobile shelf filter updates its count",
    (await wantSection.locator(".list-section-count").innerText()).trim() === "1 of 1",
  );
  await assertTargets(
    page,
    check,
    "mobile shelf filter controls are 44px targets",
    [".reels-section-search", ".reels-section-clear", ".reels-see-all"],
    44,
  );
  await wantSection.getByRole("button", { name: "Clear Want to watch filter" }).click();
  await wantSection.locator(".reels-section-clear").waitFor({ state: "detached" });

  await wantSection.getByRole("button", { name: "See all Want to watch movies" }).click();
  const mobileGridColumns = await wantSection
    .locator(".personal-grid")
    .evaluate((grid) => getComputedStyle(grid).gridTemplateColumns.split(" ").length);
  await runAxe(page, check, "My list mobile expanded grid");
  await page.setViewportSize({ width: 320, height: 844 });
  await settle(page, 250);
  const narrowGridColumns = await wantSection
    .locator(".personal-grid")
    .evaluate((grid) => getComputedStyle(grid).gridTemplateColumns.split(" ").length);
  check(
    "See all expands a shelf into a two-column grid on mobile",
    mobileGridColumns === 2 && narrowGridColumns === 2,
    JSON.stringify({ mobileGridColumns, narrowGridColumns }),
  );
  await assertNoOverflow(page, "narrow phone expanded grid has no horizontal overflow");
  await assertTargets(
    page,
    check,
    "mobile expanded grid controls are 44px targets",
    [".personal-card-actions .btn", ".personal-card-remove"],
    44,
  );
  const compactCardContract = await wantSection.evaluate((section) => {
    const card = section.querySelector(".personal-grid .personal-card");
    const style = (selector) => {
      const element = card?.querySelector(selector);
      return element ? getComputedStyle(element) : null;
    };
    return {
      hiddenCopy: [".reels-card-meta", ".reels-card-byline", ".reels-card-overview"].map(
        (selector) => style(selector)?.display ?? null,
      ),
      actionLabelDisplay: style(".reels-actions .btn span")?.display ?? null,
      longStatusText: card?.querySelector(".reels-status-long")?.textContent?.trim() ?? null,
      longStatusDisplay: style(".reels-status-long")?.display ?? null,
      shortStatusDisplay: style(".reels-status-short")?.display ?? null,
      shortStatusAriaHidden:
        card?.querySelector(".reels-status-short")?.getAttribute("aria-hidden") ?? null,
    };
  });
  check(
    "compact mobile grid hides copy and collapses action labels visually",
    compactCardContract.hiddenCopy.every((display) => display === "none") &&
      compactCardContract.actionLabelDisplay === "none" &&
      compactCardContract.longStatusText === "Want to watch" &&
      compactCardContract.longStatusDisplay !== "none" &&
      compactCardContract.shortStatusDisplay !== "none" &&
      compactCardContract.shortStatusAriaHidden === "true",
    JSON.stringify(compactCardContract),
  );
  const expandedCard = wantSection.locator(".personal-card").filter({ hasText: "The Dark Knight" });
  await expandedCard.getByRole("button", { name: "Score The Dark Knight" }).click();
  const expandedEditor = expandedCard.locator(".personal-score-editor");
  const expandedEditorBounds = await readCardEditorBounds(expandedCard);
  check(
    "narrow phone expanded grid score editor stays inside its card",
    editorFitsCard(expandedEditorBounds),
    JSON.stringify(expandedEditorBounds),
  );
  await expandedCard.getByRole("button", { name: "Cancel" }).click();
  await expandedEditor.waitFor({ state: "detached", timeout: 10_000 });
  await page.setViewportSize({ width: 390, height: 844 });
  await settle(page, 250);
  await wantSection.getByRole("button", { name: "Show less of Want to watch" }).click();
  await wantSection.locator(".reels-rail").waitFor();
  await assertNoOverflow(page, "populated My list has no horizontal overflow on mobile");

  const mobileSeenCard = seenSection.locator(".personal-card").filter({ hasText: "Inception" });
  await mobileSeenCard.getByRole("button", { name: "Score Inception" }).click();
  const mobileEditor = mobileSeenCard.locator(".personal-score-editor");
  const mobileEditorBounds = await readCardEditorBounds(mobileSeenCard);
  check(
    "mobile inline score editor actions stay inside their card",
    editorFitsCard(mobileEditorBounds),
    JSON.stringify(mobileEditorBounds),
  );
  await assertNoOverflow(page, "mobile My list score editor has no horizontal overflow");

  await page.setViewportSize({ width: 320, height: 844 });
  await settle(page, 250);
  const narrowEditorBounds = await readCardEditorBounds(mobileSeenCard);
  check(
    "narrow phone inline score editor actions stay inside their card",
    editorFitsCard(narrowEditorBounds),
    JSON.stringify(narrowEditorBounds),
  );
  await assertNoOverflow(page, "narrow phone My list score editor has no horizontal overflow");
  await assertTargets(
    page,
    check,
    "narrow phone My list controls are 44px targets",
    [".reels-section-search", ".reels-see-all", ".personal-score-actions .btn"],
    44,
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await settle(page, 250);
  await mobileSeenCard.getByRole("button", { name: "Cancel" }).click();
  await mobileEditor.waitFor({ state: "detached", timeout: 10_000 });

  await assertNoOverflow(page, "mobile My list add links fit without overflow");
  await assertTargets(
    page,
    check,
    "mobile My list controls are 44px targets",
    [".personal-card-actions .btn", ".personal-card-remove"],
    44,
  );
  const mobileAddTile = wantSection.locator(".reels-rail .reels-add-tile");
  check(
    "mobile My list keeps the add-a-movie card at the end of Want to watch",
    (await mobileAddTile.isVisible()) &&
      (await mobileAddTile.getAttribute("href")) === "/search?from=list" &&
      (await mobileAddTile.evaluate((tile) => tile.parentElement?.lastElementChild === tile)) &&
      (await page.getByLabel("Search titles to add to My list").count()) === 0,
  );

  await runAxe(page, check, "My list populated mobile");
  await page.screenshot({ path: `${out}/04-list-mobile.png`, fullPage: true });

  await page.setViewportSize({ width: 1440, height: 1000 });
  const moveInceptionResponse = waitForListWrite(page, "PUT");
  await seenSection
    .locator(".personal-card")
    .filter({ hasText: "Inception" })
    .getByRole("button", { name: "Move Inception to Want to watch" })
    .click();
  await moveInceptionResponse;
  await wantSection
    .locator(".personal-card")
    .filter({ hasText: "Inception" })
    .waitFor({ timeout: 10_000 });
  const memberLobbyId = await startOpenNight(page);
  lobbyIds.push(memberLobbyId);
  setLobbyPool(memberLobbyId, [inceptionId, darkKnightId]);
  const partnerContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const partner = await partnerContext.newPage();
  watch(partner, "list partner");
  await partner.goto(`${base}/join/${memberLobbyId}`, { waitUntil: "networkidle" });
  await partner.getByLabel("Your display name", { exact: true }).fill("Alex");
  await partner.getByRole("button", { name: /Join as guest/i }).click();
  await partner.waitForURL(new RegExp(`/lobby/${memberLobbyId}$`), { timeout: 15_000 });
  await page.getByText("What should we watch?").waitFor({ timeout: 10_000 });
  await page.getByRole("button", { name: /you, waiting/ }).click();
  await partner.getByRole("button", { name: "I'm in", exact: true }).click();
  await page.getByRole("button", { name: /Start the night|Start with/i }).click();
  await page.getByRole("heading", { name: "The reel." }).waitFor({ timeout: 10_000 });
  await page.getByRole("heading", { name: "Inception", exact: true }).waitFor({ timeout: 10_000 });

  await page.locator(".reel-choice", { hasText: "Seen it" }).click();
  const skippedStrip = page.locator(".reel-score-strip");
  await skippedStrip.waitFor({ timeout: 10_000 });
  check(
    "member Seen it opens the inline score strip on the current movie",
    (await skippedStrip.getByRole("slider", { name: "Score for Inception" }).isVisible()) &&
      (await skippedStrip.getByRole("button", { name: "Skip" }).isVisible()) &&
      (await page.locator(".reel-result").count()) === 0,
  );
  await skippedStrip.getByRole("button", { name: "Skip" }).click();
  await skippedStrip.waitFor({ state: "detached", timeout: 10_000 });
  check("Skip closes the score strip", (await page.locator(".reel-score-strip").count()) === 0);

  await page.locator(".reel-choice", { hasText: "I'm in" }).click();
  await page.getByText(/You chose “I'm in”/).waitFor({ timeout: 10_000 });
  await page.locator(".reel-choice", { hasText: "Seen it" }).click();
  await page.getByText(/You chose “Seen it”/).waitFor({ timeout: 10_000 });
  await settle(page, 200);
  check(
    "skipping does not reopen the score strip for the same movie",
    (await page.locator(".reel-score-strip").count()) === 0,
  );

  await page.locator(".reel-panel .text-button.subtle").click();
  await page
    .getByRole("heading", { name: "The Dark Knight", exact: true })
    .waitFor({ timeout: 10_000 });
  await page.locator(".reel-choice", { hasText: "Seen it" }).click();
  const submittedStrip = page.locator(".reel-score-strip");
  await submittedStrip.waitFor({ timeout: 10_000 });
  check(
    "a second member Seen it opens the score strip on its movie",
    await submittedStrip.getByRole("slider", { name: "Score for The Dark Knight" }).isVisible(),
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await settle(page, 300);
  check("mobile score strip stays visible", await submittedStrip.isVisible());
  await assertNoOverflow(page, "score strip has no horizontal overflow on mobile");
  await assertTargets(
    page,
    check,
    "mobile score strip controls are 44px targets",
    [".reel-score-strip .btn", ".reel-score-strip .personal-score-range"],
    44,
  );
  await page.setViewportSize({ width: 1440, height: 1000 });
  await setRangeValue(
    submittedStrip.getByRole("slider", { name: "Score for The Dark Knight" }),
    "8.5",
  );
  const submittedScore = waitForListWrite(page, "PUT");
  await submittedStrip.getByRole("button", { name: "Save score" }).click();
  await submittedScore;
  await submittedStrip.waitFor({ state: "detached", timeout: 10_000 });
  check(
    "saving the strip score closes it without revealing the round",
    (await page.locator(".reel-result").count()) === 0,
  );

  await page.goto(`${base}/list`, { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "My list", level: 1 }).waitFor({ timeout: 10_000 });
  await page
    .locator(".personal-card")
    .filter({ hasText: "The Dark Knight" })
    .waitFor({ timeout: 10_000 });
  check(
    "lobby Seen it submit updates My list to Watched with the score",
    (await wantSection.locator(".list-section-count").innerText()).trim() === "0" &&
      (await seenSection.locator(".list-section-count").innerText()).trim() === "1" &&
      (await watchedSection.locator(".list-section-count").innerText()).trim() === "2" &&
      (
        await watchedSection
          .locator(".personal-card")
          .filter({ hasText: "The Dark Knight" })
          .innerText()
      ).includes("8.5"),
  );
  check(
    "lobby Seen it Skip leaves the existing Seen entry unscored",
    (await seenSection.locator(".personal-card").innerText()).includes("Inception") &&
      !(await seenSection.locator(".personal-card").innerText()).includes("Your score"),
  );
  await settle(page);
  await page.screenshot({ path: `${out}/05-list-after-lobby.png`, fullPage: true });
  await partnerContext.close();

  const memberContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const memberPage = await memberContext.newPage();
  watch(memberPage, "list group member");
  await register(memberPage, memberUsername);
  const inviteResponse = await context.request.post(`${base}/api/groups/${group.id}/invite`, {
    headers: await csrfHeaders(context),
  });
  check("group invite link is available for the taste check", inviteResponse.ok());
  const inviteToken = (await inviteResponse.json()).invite_link.split("/").pop();
  const joinedGroup = await memberContext.request.post(
    `${base}/api/group-invites/${inviteToken}/join`,
    { headers: await csrfHeaders(memberContext) },
  );
  check("the second member joins the group", joinedGroup.ok(), `${joinedGroup.status()}`);

  seedMovieEmbedding(interstellarId, [1]);
  seedMovieEmbedding(darkKnightId, [1]);

  await page.goto(`${base}/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /Start a movie night/i }).click();
  const startDialog = page.getByRole("dialog");
  const dialogGroupTaste = startDialog.getByRole("switch", { name: "Group taste" });
  const dialogMemberTaste = startDialog.getByRole("switch", { name: "Member taste" });
  await dialogGroupTaste.waitFor({ timeout: 10_000 });
  check(
    "the group Start Night dialog shows both taste switches on by default",
    (await dialogGroupTaste.getAttribute("aria-checked")) === "true" &&
      (await dialogMemberTaste.getAttribute("aria-checked")) === "true",
  );
  await startDialog.getByRole("button", { name: /Start a night/i }).click();
  await page.waitForURL(/\/lobby\/[0-9a-f-]{36}$/, { timeout: 15_000 });
  const groupLobbyId = new URL(page.url()).pathname.split("/").pop();
  lobbyIds.push(groupLobbyId);
  await page.getByRole("heading", { name: "What should we watch?" }).waitFor({ timeout: 10_000 });
  const tasteToggle = page.getByRole("button", { name: "Taste sources" });
  await tasteToggle.waitFor({ timeout: 10_000 });
  check(
    "the waiting room hides taste switches behind a closed toggle near the players",
    (await tasteToggle.getAttribute("aria-expanded")) === "false" &&
      (await page.getByRole("switch", { name: "Group taste" }).count()) === 0 &&
      (await page.locator(".waiting-room .taste-menu").count()) === 0 &&
      (await page.locator(".players-head .taste-toggle").count()) === 1,
  );
  await tasteToggle.click();
  check(
    "the waiting room taste toggle opens the switches",
    (await tasteToggle.getAttribute("aria-expanded")) === "true",
  );
  const hostGroupTaste = page.getByRole("switch", { name: "Group taste" });
  const hostMemberTaste = page.getByRole("switch", { name: "Member taste" });
  await hostGroupTaste.waitFor({ timeout: 10_000 });
  check(
    "the waiting room shows group and member taste switches on by default",
    (await hostGroupTaste.getAttribute("aria-checked")) === "true" &&
      (await hostMemberTaste.getAttribute("aria-checked")) === "true",
  );
  const tasteBox = page.locator(".waiting-room .taste-switches");
  const tasteBoxLayout = await tasteBox.evaluate((box) => {
    const boxRect = box.getBoundingClientRect();
    const title = box.querySelector(".taste-switches-title");
    const titleRect = title?.getBoundingClientRect();
    const style = getComputedStyle(box);
    return {
      borderTopWidth: Number.parseFloat(style.borderTopWidth),
      borderTopStyle: style.borderTopStyle,
      hasLegend: box.querySelector("legend") !== null,
      titleInside:
        titleRect !== undefined && titleRect.top > boxRect.top && titleRect.bottom < boxRect.bottom,
    };
  });
  check(
    "the waiting room taste box shows a top border and an inside title",
    tasteBoxLayout.borderTopWidth >= 1 &&
      tasteBoxLayout.borderTopStyle === "solid" &&
      !tasteBoxLayout.hasLegend &&
      tasteBoxLayout.titleInside,
    JSON.stringify(tasteBoxLayout),
  );
  const tasteCloudClear = () =>
    page.evaluate(() => {
      const box = document.querySelector(".waiting-room .taste-switches")?.getBoundingClientRect();
      const wordElements = [...document.querySelectorAll(".waiting-room .cloud-field .word")];
      const wordNodes = wordElements
        .map((element) => element.getBoundingClientRect())
        .filter((rect) => rect.width > 0 && rect.height > 0);
      const cloudNodes = [
        ...wordElements,
        ...document.querySelectorAll(".waiting-room .cloud-empty-note"),
      ]
        .map((element) => element.getBoundingClientRect())
        .filter((rect) => rect.width > 0 && rect.height > 0);
      const overlapping = cloudNodes.filter(
        (rect) =>
          box &&
          rect.left < box.right &&
          rect.right > box.left &&
          rect.top < box.bottom &&
          rect.bottom > box.top,
      );
      return {
        box: box
          ? {
              top: Math.round(box.top),
              bottom: Math.round(box.bottom),
              left: Math.round(box.left),
              right: Math.round(box.right),
            }
          : null,
        wordCount: wordNodes.length,
        cloudCount: cloudNodes.length,
        overlapCount: overlapping.length,
      };
    });
  await settle(page, 250);
  const desktopTasteCloud = await tasteCloudClear();
  check(
    "desktop waiting room taste controls stay clear of the word cloud",
    desktopTasteCloud.wordCount > 0 &&
      desktopTasteCloud.cloudCount > 0 &&
      desktopTasteCloud.overlapCount === 0,
    JSON.stringify(desktopTasteCloud),
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await settle(page, 250);
  const mobileTasteLayout = await page.evaluate(() => {
    const box = document.querySelector(".waiting-room .taste-switches");
    if (!box) return null;
    const boxRect = box.getBoundingClientRect();
    const noteRect = document
      .querySelector(".waiting-room .cloud-empty-note")
      ?.getBoundingClientRect();
    const switches = [...box.querySelectorAll("button.taste-switch")].map((item) =>
      item.getBoundingClientRect(),
    );
    const style = getComputedStyle(box);
    return {
      height: Math.round(boxRect.height),
      switchCount: switches.length,
      sameRow:
        switches.length === 2 &&
        Math.abs(switches[0].top - switches[1].top) <= 1 &&
        switches[1].left >= switches[0].right - 1,
      background: style.backgroundColor,
      backdrop: style.backdropFilter || style.webkitBackdropFilter,
      wordCount: document.querySelectorAll(".waiting-room .cloud-field .word").length,
      noteOverlap:
        noteRect !== undefined &&
        boxRect.left < noteRect.right &&
        boxRect.right > noteRect.left &&
        boxRect.top < noteRect.bottom &&
        boxRect.bottom > noteRect.top,
    };
  });
  check(
    "mobile waiting room taste menu stays clear of the cloud and keeps at least eight words",
    Boolean(mobileTasteLayout) &&
      mobileTasteLayout.wordCount >= 8 &&
      !mobileTasteLayout.noteOverlap,
    JSON.stringify(mobileTasteLayout),
  );
  check(
    "mobile waiting room taste switches sit side by side in a compact opaque box",
    Boolean(mobileTasteLayout) &&
      mobileTasteLayout.switchCount === 2 &&
      mobileTasteLayout.sameRow &&
      mobileTasteLayout.height <= 100 &&
      mobileTasteLayout.background === "rgb(15, 16, 18)" &&
      mobileTasteLayout.backdrop.includes("blur"),
    JSON.stringify(mobileTasteLayout),
  );
  await page.setViewportSize({ width: 1440, height: 1000 });
  await settle(page, 250);
  const groupTasteOnResponse = await context.request.get(`${base}/api/lobby/${groupLobbyId}/`);
  const groupTasteOn = (await groupTasteOnResponse.json()).lobby;
  const groupTasteOnPool = lobbyPool(groupLobbyId);
  check(
    "the group room with both taste switches on ranks the eligible taste candidate first",
    groupTasteOn.pool_strategy === "taste" &&
      groupTasteOnPool[0] === darkKnightId &&
      groupTasteOnPool.includes(darkKnightId) &&
      !groupTasteOnPool.includes(interstellarId),
    JSON.stringify({ strategy: groupTasteOn.pool_strategy, pool: groupTasteOnPool }),
  );

  await memberPage.goto(`${base}/lobby/${groupLobbyId}`, { waitUntil: "networkidle" });
  await memberPage.getByRole("heading", { name: "What should we watch?" }).waitFor({
    timeout: 10_000,
  });
  await memberPage.getByRole("button", { name: "Taste sources" }).click();
  await memberPage.locator(".taste-switches.is-readonly").waitFor({ timeout: 10_000 });
  check(
    "a non-host sees the taste state without edit controls",
    (await memberPage.getByRole("switch", { name: "Group taste" }).count()) === 0 &&
      (await memberPage.locator(".taste-switches.is-readonly").count()) === 1,
  );

  await hostGroupTaste.click();
  await page.waitForFunction(() => {
    const control = document.querySelector('button[role="switch"][aria-label="Group taste"]');
    return control?.getAttribute("aria-checked") === "false";
  });
  await memberPage.waitForFunction(() => {
    const rows = Array.from(document.querySelectorAll(".taste-switch-row"));
    const row = rows.find((element) => element.querySelector("dt")?.textContent === "Group taste");
    return row?.querySelector("dd")?.textContent === "Off";
  });
  check(
    "host group taste toggle broadcasts live to the non-host room",
    (await memberPage.locator(".taste-switch-row").filter({ hasText: "Group taste" }).innerText())
      .trim()
      .endsWith("Off"),
  );
  const memberOnlyResponse = await context.request.get(`${base}/api/lobby/${groupLobbyId}/`);
  const memberOnlyState = (await memberOnlyResponse.json()).lobby;
  const memberOnlyPool = lobbyPool(groupLobbyId);
  check(
    "turning Group taste off keeps the member taste deck",
    memberOnlyState.use_group_taste === false &&
      memberOnlyState.use_member_taste === true &&
      memberOnlyState.pool_strategy === "taste" &&
      memberOnlyPool[0] === darkKnightId,
    JSON.stringify({ state: memberOnlyState, pool: memberOnlyPool }),
  );

  await hostMemberTaste.click();
  await page.waitForFunction(() => {
    const control = document.querySelector('button[role="switch"][aria-label="Member taste"]');
    return control?.getAttribute("aria-checked") === "false";
  });
  await memberPage.waitForFunction(() => {
    const rows = Array.from(document.querySelectorAll(".taste-switch-row"));
    const row = rows.find((element) => element.querySelector("dt")?.textContent === "Member taste");
    return row?.querySelector("dd")?.textContent === "Off";
  });
  check(
    "host member taste toggle also updates the non-host room",
    (await memberPage.locator(".taste-switch-row").filter({ hasText: "Member taste" }).innerText())
      .trim()
      .endsWith("Off"),
  );
  const neitherTasteResponse = await context.request.get(`${base}/api/lobby/${groupLobbyId}/`);
  const neitherTasteState = (await neitherTasteResponse.json()).lobby;
  const neitherTastePool = lobbyPool(groupLobbyId);
  check(
    "turning both group taste switches off changes the pool to popular",
    neitherTasteState.use_group_taste === false &&
      neitherTasteState.use_member_taste === false &&
      neitherTasteState.pool_strategy === "popular" &&
      neitherTastePool[0] !== groupTasteOnPool[0] &&
      JSON.stringify(neitherTastePool) !== JSON.stringify(groupTasteOnPool),
    JSON.stringify({
      state: neitherTasteState,
      pool: neitherTastePool,
      tastePool: groupTasteOnPool,
    }),
  );
  await settle(page);
  await runAxe(page, check, "group waiting room taste switches");
  const legendLayout = await page.evaluate(() => {
    const legend = document.querySelector(".cloud-head .legend")?.getBoundingClientRect();
    const side = document.querySelector(".side-col")?.getBoundingClientRect();
    if (!legend || !side) return null;
    return {
      legendRight: Math.round(legend.right),
      sideLeft: Math.round(side.left),
    };
  });
  check(
    "waiting room legend stays clear of the right rail at desktop width",
    Boolean(legendLayout) && legendLayout.legendRight <= legendLayout.sideLeft - 8,
    JSON.stringify(legendLayout),
  );
  await page.screenshot({ path: `${out}/07-group-taste-switches.png`, fullPage: true });

  await hostMemberTaste.click();
  await page.waitForFunction(() => {
    const control = document.querySelector('button[role="switch"][aria-label="Member taste"]');
    return control?.getAttribute("aria-checked") === "true";
  });
  await memberPage.waitForFunction(() => {
    const rows = Array.from(document.querySelectorAll(".taste-switch-row"));
    const row = rows.find((element) => element.querySelector("dt")?.textContent === "Member taste");
    return row?.querySelector("dd")?.textContent === "On";
  });
  await hostGroupTaste.click();
  await page.waitForFunction(() => {
    const control = document.querySelector('button[role="switch"][aria-label="Group taste"]');
    return control?.getAttribute("aria-checked") === "true";
  });
  await memberPage.waitForFunction(() => {
    const rows = Array.from(document.querySelectorAll(".taste-switch-row"));
    const row = rows.find((element) => element.querySelector("dt")?.textContent === "Group taste");
    return row?.querySelector("dd")?.textContent === "On";
  });
  const restoredTasteResponse = await context.request.get(`${base}/api/lobby/${groupLobbyId}/`);
  const restoredTasteState = (await restoredTasteResponse.json()).lobby;
  const restoredTastePool = lobbyPool(groupLobbyId);
  check(
    "toggling both group taste switches back on restores the taste deck",
    restoredTasteState.use_group_taste === true &&
      restoredTasteState.use_member_taste === true &&
      restoredTasteState.pool_strategy === "taste" &&
      restoredTastePool[0] === darkKnightId &&
      JSON.stringify(restoredTastePool) === JSON.stringify(groupTasteOnPool),
    JSON.stringify({ state: restoredTasteState, pool: restoredTastePool }),
  );
  await memberContext.close();

  const openContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const openPage = await openContext.newPage();
  watch(openPage, "list open");
  await register(openPage, openUsername);
  const openHeaders = await csrfHeaders(openContext);
  const seedOpenEntry = async (movieId, body) => {
    const response = await openContext.request.put(`${base}/api/me/list/${movieId}`, {
      headers: openHeaders,
      data: body,
    });
    if (!response.ok()) {
      throw new Error(`PUT /api/me/list/${movieId}: ${response.status()} ${await response.text()}`);
    }
  };
  await seedOpenEntry(inceptionId, { status: "seen" });
  await seedOpenEntry(darkKnightId, { status: "watched", score: 8.0 });
  await seedOpenEntry(interstellarId, { status: "want_to_watch" });

  await openPage.goto(`${base}/`, { waitUntil: "networkidle" });
  await openPage.getByRole("button", { name: /Start a movie night/i }).click();
  const openDialog = openPage.getByRole("dialog");
  await openDialog.locator(".choice-open").click();
  const dialogPlayersTaste = openDialog.getByRole("switch", { name: "Players' taste" });
  await dialogPlayersTaste.waitFor({ timeout: 10_000 });
  check(
    "the open Start Night dialog shows a single Players' taste switch on by default",
    (await dialogPlayersTaste.getAttribute("aria-checked")) === "true" &&
      (await openDialog.getByRole("switch", { name: "Group taste" }).count()) === 0 &&
      (await openDialog.getByRole("switch", { name: "Member taste" }).count()) === 0,
  );
  await dialogPlayersTaste.click();
  check(
    "the open Start Night Players' taste switch toggles off",
    (await dialogPlayersTaste.getAttribute("aria-checked")) === "false",
  );
  await dialogPlayersTaste.click();
  check(
    "the open Start Night Players' taste switch toggles back on",
    (await dialogPlayersTaste.getAttribute("aria-checked")) === "true",
  );
  await openDialog.getByRole("button", { name: /Start a night/i }).click();
  await openPage.waitForURL(/\/lobby\/[0-9a-f-]{36}$/, { timeout: 15_000 });
  let openLobbyId = new URL(openPage.url()).pathname.split("/").pop();
  lobbyIds.push(openLobbyId);
  await openPage.getByRole("heading", { name: "What should we watch?" }).waitFor({
    timeout: 10_000,
  });
  const openTasteToggle = openPage.getByRole("button", { name: "Taste source" });
  await openTasteToggle.waitFor({ timeout: 10_000 });
  check(
    "the open waiting room hides Players' taste behind a closed toggle",
    (await openTasteToggle.getAttribute("aria-expanded")) === "false" &&
      (await openPage.getByRole("switch", { name: "Players' taste" }).count()) === 0,
  );
  await openTasteToggle.click();
  const hostPlayersTaste = openPage.getByRole("switch", { name: "Players' taste" });
  await hostPlayersTaste.waitFor({ timeout: 10_000 });
  check(
    "the open waiting room shows Players' taste on by default without group switches",
    (await hostPlayersTaste.getAttribute("aria-checked")) === "true" &&
      (await openPage.getByRole("switch", { name: "Group taste" }).count()) === 0 &&
      (await openPage.getByRole("switch", { name: "Member taste" }).count()) === 0,
  );
  const createdPool = lobbyPool(openLobbyId);
  check(
    "the open room excludes the seated member's seen and watched movies and keeps want-to-watch",
    !createdPool.includes(inceptionId) &&
      !createdPool.includes(darkKnightId) &&
      createdPool.includes(interstellarId),
    JSON.stringify(createdPool),
  );

  const openGuestContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const openGuestPage = await openGuestContext.newPage();
  watch(openGuestPage, "list open guest");
  await openGuestPage.goto(`${base}/join/${openLobbyId}`, { waitUntil: "networkidle" });
  await openGuestPage.getByLabel("Your display name", { exact: true }).fill("Jordan");
  await openGuestPage.getByRole("button", { name: /Join as guest/i }).click();
  await openGuestPage.waitForURL(new RegExp(`/lobby/${openLobbyId}$`), { timeout: 15_000 });
  await openGuestPage.getByRole("heading", { name: "What should we watch?" }).waitFor({
    timeout: 10_000,
  });
  await openGuestPage.getByRole("button", { name: "Taste source" }).click();
  await openGuestPage.locator(".taste-switches.is-readonly").waitFor({ timeout: 10_000 });
  check(
    "a non-host in an open room sees Players' taste read-only",
    (await openGuestPage.getByRole("switch", { name: "Players' taste" }).count()) === 0 &&
      (await openGuestPage.locator(".taste-switches.is-readonly").count()) === 1 &&
      (await openGuestPage.locator(".taste-switch-row").innerText()).includes("Players' taste"),
  );

  await hostPlayersTaste.click();
  await openPage.waitForFunction(() => {
    const control = document.querySelector('button[role="switch"][aria-label="Players\' taste"]');
    return control?.getAttribute("aria-checked") === "false";
  });
  await openGuestPage.waitForFunction(() => {
    const rows = Array.from(document.querySelectorAll(".taste-switch-row"));
    const row = rows.find(
      (element) => element.querySelector("dt")?.textContent === "Players' taste",
    );
    return row?.querySelector("dd")?.textContent === "Off";
  });
  check(
    "host Players' taste toggle broadcasts live to the non-host open room",
    (await openGuestPage.locator(".taste-switch-row").innerText()).trim().endsWith("Off"),
  );
  const offPool = lobbyPool(openLobbyId);
  check(
    "Players' taste off keeps seen and watched exclusions and want-to-watch eligibility",
    !offPool.includes(inceptionId) &&
      !offPool.includes(darkKnightId) &&
      offPool.includes(interstellarId),
    JSON.stringify(offPool),
  );
  const offStateResponse = await openContext.request.get(`${base}/api/lobby/${openLobbyId}/`);
  const offState = (await offStateResponse.json()).lobby;
  check(
    "Players' taste off persists on the open room",
    offState.use_member_taste === false && offState.use_group_taste === false,
  );

  await hostPlayersTaste.click();
  await openPage.waitForFunction(() => {
    const control = document.querySelector('button[role="switch"][aria-label="Players\' taste"]');
    return control?.getAttribute("aria-checked") === "true";
  });
  await openGuestPage.waitForFunction(() => {
    const rows = Array.from(document.querySelectorAll(".taste-switch-row"));
    const row = rows.find(
      (element) => element.querySelector("dt")?.textContent === "Players' taste",
    );
    return row?.querySelector("dd")?.textContent === "On";
  });
  check(
    "host Players' taste toggle reverts live for all clients",
    (await openGuestPage.locator(".taste-switch-row").innerText()).trim().endsWith("On"),
  );
  const onStateResponse = await openContext.request.get(`${base}/api/lobby/${openLobbyId}/`);
  const onState = (await onStateResponse.json()).lobby;
  check(
    "Players' taste on persists after reverting",
    onState.use_member_taste === true && onState.use_group_taste === false,
  );
  await settle(openPage);
  await runAxe(openPage, check, "open waiting room Players' taste switch");
  await openPage.screenshot({ path: `${out}/08-open-taste-switches.png`, fullPage: true });
  await openGuestContext.close();

  await hostPlayersTaste.click();
  await openPage.waitForFunction(() => {
    const control = document.querySelector('button[role="switch"][aria-label="Players\' taste"]');
    return control?.getAttribute("aria-checked") === "false";
  });
  const endOpenResponse = await openContext.request.post(`${base}/api/lobby/${openLobbyId}/end/`, {
    headers: await csrfHeaders(openContext),
  });
  check(
    "host ends the open room with Players' taste off before restarting",
    endOpenResponse.ok(),
    `${endOpenResponse.status()}`,
  );
  await openPage.goto(`${base}/lobby/${openLobbyId}`, { waitUntil: "networkidle" });
  const previousOpenLobbyId = openLobbyId;
  const previousOpenPath = new URL(openPage.url()).pathname;
  await openPage.getByRole("button", { name: "Start over" }).waitFor({ timeout: 10_000 });
  await openPage.getByRole("button", { name: "Start over" }).click();
  await openPage.waitForURL(
    (url) => url.pathname !== previousOpenPath && /\/lobby\/[0-9a-f-]{36}$/.test(url.pathname),
    { timeout: 10_000 },
  );
  openLobbyId = new URL(openPage.url()).pathname.split("/").pop();
  lobbyIds.push(openLobbyId);
  check(
    "restart opens a new open room",
    openLobbyId !== previousOpenLobbyId,
    JSON.stringify({ previousOpenLobbyId, openLobbyId }),
  );
  await openPage.getByRole("heading", { name: "What should we watch?" }).waitFor({
    timeout: 10_000,
  });
  await openPage.getByRole("button", { name: "Taste source" }).click();
  const restartedPlayersTaste = openPage.getByRole("switch", { name: "Players' taste" });
  await restartedPlayersTaste.waitFor({ timeout: 10_000 });
  const restartedStateResponse = await openContext.request.get(`${base}/api/lobby/${openLobbyId}/`);
  const restartedState = (await restartedStateResponse.json()).lobby;
  const restartedPool = lobbyPool(openLobbyId);
  check(
    "restart carries Players' taste off into the new open room",
    restartedState.use_member_taste === false &&
      restartedState.use_group_taste === false &&
      (await restartedPlayersTaste.getAttribute("aria-checked")) === "false" &&
      (await openPage.locator(".taste-switch-state").innerText()).trim() === "Off",
    JSON.stringify({
      use_member_taste: restartedState.use_member_taste,
      use_group_taste: restartedState.use_group_taste,
      checked: await restartedPlayersTaste.getAttribute("aria-checked"),
    }),
  );
  check(
    "restarted open room still excludes seen and watched movies and keeps want-to-watch",
    restartedState.pool_strategy === "popular" &&
      !restartedPool.includes(inceptionId) &&
      !restartedPool.includes(darkKnightId) &&
      restartedPool.includes(interstellarId),
    JSON.stringify({ pool: restartedPool, strategy: restartedState.pool_strategy }),
  );
  await restartedPlayersTaste.click();
  await openPage.waitForFunction(() => {
    const control = document.querySelector('button[role="switch"][aria-label="Players\' taste"]');
    return control?.getAttribute("aria-checked") === "true";
  });
  const restoredOpenResponse = await openContext.request.get(`${base}/api/lobby/${openLobbyId}/`);
  const restoredOpenState = (await restoredOpenResponse.json()).lobby;
  check(
    "toggling Players' taste back on after restart updates live",
    restoredOpenState.use_member_taste === true &&
      restoredOpenState.use_group_taste === false &&
      (await restartedPlayersTaste.getAttribute("aria-checked")) === "true" &&
      (await openPage.locator(".taste-switch-state").innerText()).trim() === "On",
    JSON.stringify({
      use_member_taste: restoredOpenState.use_member_taste,
      use_group_taste: restoredOpenState.use_group_taste,
    }),
  );

  await openPage.getByRole("button", { name: /you, waiting/ }).click();
  await openPage.getByRole("button", { name: /Start the night|Start with/i }).click();
  await openPage.getByRole("heading", { name: "The reel." }).waitFor({ timeout: 10_000 });
  await openPage.getByRole("heading", { name: "Interstellar", exact: true }).waitFor({
    timeout: 10_000,
  });
  const startedOpenResponse = await openContext.request.get(`${base}/api/lobby/${openLobbyId}/`);
  const startedOpenState = (await startedOpenResponse.json()).lobby;
  const startedOpenPool = lobbyPool(openLobbyId);
  check(
    "the open deck starts on the eligible want-to-watch movie",
    (await openPage.getByRole("heading", { name: "Interstellar", exact: true }).isVisible()) &&
      startedOpenState.status === "playing" &&
      startedOpenState.current_movie?.title === "Interstellar" &&
      startedOpenState.pool_size === startedOpenPool.length &&
      startedOpenState.pool_index === 0 &&
      startedOpenState.current_movie?.id === startedOpenPool[0] &&
      startedOpenPool.includes(interstellarId) &&
      !startedOpenPool.includes(inceptionId) &&
      !startedOpenPool.includes(darkKnightId),
    JSON.stringify({
      status: startedOpenState.status,
      current: startedOpenState.current_movie?.id,
      pool: startedOpenPool,
      strategy: startedOpenState.pool_strategy,
    }),
  );
  await openContext.close();

  const claimerContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const claimer = await claimerContext.newPage();
  watch(claimer, "list claimer");
  await register(claimer, claimerUsername);
  const claimerHeaders = await csrfHeaders(claimerContext);
  const seedClaimerEntry = async (movieId, body) => {
    const response = await claimerContext.request.put(`${base}/api/me/list/${movieId}`, {
      headers: claimerHeaders,
      data: body,
    });
    if (!response.ok()) {
      throw new Error(`PUT /api/me/list/${movieId}: ${response.status()} ${await response.text()}`);
    }
  };
  await seedClaimerEntry(darkKnightId, { status: "want_to_watch" });
  await seedClaimerEntry(interstellarId, { status: "watched", score: 9.0 });

  const guestContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const guestPage = await guestContext.newPage();
  watch(guestPage, "list guest");
  await guestPage.goto(`${base}/start`, { waitUntil: "networkidle" });
  await guestPage.getByLabel("Display name", { exact: true }).fill("Riley");
  await guestPage.getByRole("button", { name: /Open a room/i }).click();
  await guestPage.waitForURL(/\/lobby\/[0-9a-f-]{36}$/, { timeout: 15_000 });
  const guestLobbyId = new URL(guestPage.url()).pathname.split("/").pop();
  lobbyIds.push(guestLobbyId);
  setLobbyPool(guestLobbyId, [inceptionId, darkKnightId, interstellarId]);
  await guestPage.getByText("What should we watch?").waitFor({ timeout: 10_000 });
  await guestPage.getByRole("button", { name: /you, waiting/ }).click();
  await guestPage.getByRole("button", { name: /Start the night|Start with/i }).click();
  await guestPage.getByRole("heading", { name: "The reel." }).waitFor({ timeout: 10_000 });

  const guestTitles = ["Inception", "Interstellar", "The Dark Knight"];
  for (const [index, title] of guestTitles.entries()) {
    await guestPage.getByRole("heading", { name: title, exact: true }).waitFor({ timeout: 10_000 });
    await guestPage.locator(".reel-choice", { hasText: "Seen it" }).click();
    await guestPage.getByText("Not everyone was in.").waitFor({ timeout: 10_000 });
    check(
      `guest Seen it for ${title} shows no score strip`,
      (await guestPage.locator(".reel-score-strip").count()) === 0 &&
        (await guestPage.getByLabel(`Score for ${title}`).count()) === 0,
    );
    if (index < guestTitles.length - 1) {
      const nextTitle = guestTitles[index + 1];
      await guestPage
        .getByRole("heading", { name: nextTitle, exact: true })
        .waitFor({ timeout: 10_000 });
    }
  }

  await guestPage.getByText("Save this night").click();
  await guestPage.waitForURL(/\/auth\?next=/, { timeout: 10_000 });
  await guestPage.getByLabel(/^Username( or email)?$/).fill(claimerUsername);
  await guestPage.getByLabel("Password", { exact: true }).fill("testpass123");
  await guestPage.getByRole("button", { name: "Sign in", exact: true }).click();
  await guestPage.waitForURL(new RegExp(`/lobby/${guestLobbyId}$`), { timeout: 15_000 });
  await guestPage.goto(`${base}/list`, { waitUntil: "networkidle" });
  await guestPage.getByRole("heading", { name: "My list", level: 1 }).waitFor({ timeout: 10_000 });
  const guestWant = guestPage.getByRole("region", { name: "Want to watch" });
  const guestSeen = guestPage.getByRole("region", { name: "Seen" });
  const guestWatched = guestPage.getByRole("region", { name: "Watched" });
  await guestSeen.locator(".personal-card").first().waitFor({ timeout: 10_000 });
  const guestSeenText = (await guestSeen.locator(".personal-card").allInnerTexts()).join(" ");
  check(
    "guest claim merges absent and want-to-watch seen movies into Seen",
    (await guestWant.locator(".list-section-count").innerText()).trim() === "0" &&
      (await guestWant.locator(".reels-add-tile").isVisible()) &&
      (await guestWant.locator(".list-empty-hint").count()) === 0 &&
      (await guestSeen.locator(".list-section-count").innerText()).trim() === "2" &&
      guestSeenText.includes("Inception") &&
      guestSeenText.includes("The Dark Knight"),
  );
  check(
    "guest claim preserves an existing watched score without downgrade",
    (await guestWatched.locator(".list-section-count").innerText()).trim() === "1" &&
      (await guestWatched.locator(".personal-card").innerText()).includes("Interstellar") &&
      (await guestWatched.locator(".personal-card-score").innerText()).includes("9.0"),
  );
  await settle(guestPage);
  await runAxe(guestPage, check, "claimed guest My list");
  await guestPage.screenshot({ path: `${out}/06-guest-claim-list.png`, fullPage: true });
  await guestContext.close();
  await claimerContext.close();

  const meaningful = unexpectedErrors(errors);
  check("no unexpected console or page errors", meaningful.length === 0, meaningful.join(" | "));
  completed = true;
} finally {
  try {
    deleteVerifyMovieEmbeddings();
    deleteLobbies(lobbyIds);
    deleteGroups(groups.map((group) => group.id));
    deleteUsers([username, memberUsername, claimerUsername, openUsername]);
  } finally {
    await browser.close();
  }
}

console.log(JSON.stringify({ checks, errors, screenshots: out, completed }, null, 2));
if (unexpectedErrors(errors).length) process.exitCode = 1;
