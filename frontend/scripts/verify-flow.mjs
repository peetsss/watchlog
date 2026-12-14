import fs from "node:fs";
import { createRequire } from "node:module";
import {
  apiGroups,
  base,
  createRecorder,
  csrfHeaders,
  deleteLobbies,
  launchBrowser,
  login,
  movieIdByTmdbId,
  outputDir,
  removeGroupFilm,
  resetLobbies,
  setLobbyPool,
  settle,
  unexpectedErrors,
} from "./lib/verify.mjs";

const out = await outputDir("flow");
const browser = await launchBrowser();
const { checks, errors, check, watch } = createRecorder();
const lobbyIds = [];
const axeSource = fs.readFileSync(
  createRequire(import.meta.url).resolve("axe-core/axe.min.js"),
  "utf8",
);

const visualStyle = (page, selector) =>
  page.locator(selector).evaluate((element) => {
    const style = getComputedStyle(element);
    return [
      style.backgroundColor,
      style.borderColor,
      style.color,
      style.transform,
      style.textDecorationLine,
      style.opacity,
    ].join("|");
  });

const assertHoverChanges = async (page, label, selector) => {
  await page.mouse.move(0, 0);
  await page.waitForTimeout(120);
  const before = await visualStyle(page, selector);
  await page.locator(selector).hover();
  await page.waitForTimeout(300);
  const after = await visualStyle(page, selector);
  await page.mouse.move(0, 0);
  check(`${label} hover is visible`, before !== after, `${selector}: ${before} -> ${after}`);
};

const assertTargets = async (page, label, selectors) => {
  const targets = await page.evaluate((selectors) => {
    return selectors.flatMap((selector) => {
      const elements = Array.from(document.querySelectorAll(selector));
      if (!elements.length) return [{ selector, missing: true }];
      return elements.map((element) => {
        const rect = element.getBoundingClientRect();
        return { selector, width: Math.round(rect.width), height: Math.round(rect.height) };
      });
    });
  }, selectors);
  check(
    label,
    targets.every((target) => !target.missing && target.width >= 24 && target.height >= 24),
    JSON.stringify(targets),
  );
};

const runAxe = async (page, label) => {
  await page.addScriptTag({ content: axeSource });
  const violations = await page.evaluate(async () => {
    const result = await window.axe.run(document, {
      runOnly: {
        type: "tag",
        values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"],
      },
    });
    return result.violations.map((violation) => ({
      id: violation.id,
      impact: violation.impact,
      nodes: violation.nodes.map((node) => node.target),
    }));
  });
  const serious = violations.filter(
    (violation) => violation.impact === "serious" || violation.impact === "critical",
  );
  check(`${label} has no serious axe violations`, serious.length === 0, JSON.stringify(serious));
};

const resetScroll = async (page) => {
  await page.evaluate(() => {
    window.scrollTo(0, 0);
    document.querySelector(".lobby-shell")?.scrollTo(0, 0);
  });
  await page.waitForTimeout(250);
};

const assertReelFits = async (page, label) => {
  await resetScroll(page);
  const data = await page.evaluate(() => {
    const choices = document.querySelector(".reel-choices");
    const info = document.querySelector(".reel-synopsis");
    const panel = document.querySelector(".reel-panel");
    const poster = document.querySelector(".reel-poster");
    const copy = document.querySelector(".reel-copy");
    const hint = document.querySelector(".reel-hint");
    const shell = document.querySelector(".lobby-shell");
    const choicesRect = choices.getBoundingClientRect();
    const posterRect = poster?.getBoundingClientRect();
    const copyRect = copy?.getBoundingClientRect();
    const layout =
      posterRect && copyRect
        ? posterRect.bottom <= copyRect.top + 1
          ? "stacked"
          : posterRect.right <= copyRect.left + 1
            ? "row"
            : "overlap"
        : "missing";
    return {
      bottom: Math.round(choicesRect.bottom),
      height: Math.round(choicesRect.height),
      infoHeight: Math.round(info?.getBoundingClientRect().height ?? 0),
      panelHeight: Math.round(panel?.getBoundingClientRect().height ?? 0),
      posterWidth: Math.round(posterRect?.width ?? 0),
      posterHeight: Math.round(posterRect?.height ?? 0),
      layout,
      width: innerWidth,
      hintDisplay: hint ? getComputedStyle(hint).display : "",
      hintAriaLive: hint?.getAttribute("aria-live") ?? "",
      viewport: innerHeight,
      scrollY: window.scrollY,
      shellScroll: shell?.scrollTop ?? 0,
      shellClientHeight: shell?.clientHeight ?? 0,
      shellScrollHeight: shell?.scrollHeight ?? 0,
    };
  });
  const expectsInfo = data.viewport > 400;
  const posterFloor = data.viewport > 400 ? { width: 80, height: 120 } : { width: 24, height: 36 };
  check(
    `${label} reel shows a usable poster and the vote controls`,
    data.height > 0 &&
      data.panelHeight > 0 &&
      data.posterWidth >= posterFloor.width &&
      data.posterHeight >= posterFloor.height &&
      (!expectsInfo || data.infoHeight > 0),
    JSON.stringify(data),
  );
  if (data.width >= 1000 && data.viewport > 520) {
    check(`${label} keeps the poster beside the copy`, data.layout === "row", JSON.stringify(data));
  }
  check(
    `${label} reel keeps the live vote status`,
    data.hintDisplay !== "none" && data.hintAriaLive === "polite",
    JSON.stringify(data),
  );
  check(
    `${label} lobby vote choices fit the first screen`,
    data.bottom <= data.viewport + 1 &&
      data.scrollY === 0 &&
      data.shellScroll === 0 &&
      data.shellScrollHeight <= data.shellClientHeight + 1,
    JSON.stringify(data),
  );
};

const assertReelScale = async (page, label, { poster, posterMax, card, title, synopsis }) => {
  const data = await page.evaluate(() => ({
    poster: Math.round(document.querySelector(".reel-poster")?.getBoundingClientRect().width ?? 0),
    card: Math.round(
      document.querySelector(".reel-card.is-current")?.getBoundingClientRect().width ?? 0,
    ),
    title: Number.parseFloat(getComputedStyle(document.querySelector(".reel-copy h2")).fontSize),
    synopsis: Number.parseFloat(
      getComputedStyle(document.querySelector(".reel-synopsis")).fontSize,
    ),
  }));
  check(
    `${label} reel uses the expected scale`,
    (poster == null || Math.abs(data.poster - poster) <= 2) &&
      (posterMax == null || data.poster <= posterMax) &&
      Math.abs(data.card - card) <= 2 &&
      Math.abs(data.title - title) <= 0.5 &&
      Math.abs(data.synopsis - synopsis) <= 0.5,
    JSON.stringify(data),
  );
};

const assertReelDetails = async (page, label) => {
  const details = page.locator(".reel-details");
  await details.waitFor({ timeout: 5_000 }).catch(() => {});
  const text = await details.innerText().catch(() => "");
  check(
    `${label} keeps the ratings and watch links`,
    (await details.isVisible()) && text.trim().length > 0,
    JSON.stringify({ text }),
  );
};

const assertRevealFits = async (page, label) => {
  await resetScroll(page);
  const data = await page.evaluate(() => {
    const result = document.querySelector(".reel-result");
    const next = result?.querySelector(".btn");
    const panel = document.querySelector(".reel-panel");
    const shell = document.querySelector(".lobby-shell");
    return {
      resultBottom: Math.round(result?.getBoundingClientRect().bottom ?? Number.POSITIVE_INFINITY),
      nextBottom: Math.round(next?.getBoundingClientRect().bottom ?? Number.POSITIVE_INFINITY),
      panelBottom: Math.round(panel?.getBoundingClientRect().bottom ?? Number.POSITIVE_INFINITY),
      viewport: innerHeight,
      scrollY: window.scrollY,
      shellScroll: shell?.scrollTop ?? 0,
      shellClientHeight: shell?.clientHeight ?? 0,
      shellScrollHeight: shell?.scrollHeight ?? 0,
    };
  });
  check(
    `${label} reel reveal controls fit the first screen`,
    data.resultBottom <= data.viewport + 1 &&
      data.nextBottom <= data.viewport + 1 &&
      data.panelBottom <= data.viewport + 1 &&
      data.scrollY === 0 &&
      data.shellScroll === 0 &&
      data.shellScrollHeight <= data.shellClientHeight + 1,
    JSON.stringify(data),
  );
};

const assertFinalFits = async (page, label) => {
  await resetScroll(page);
  const data = await page.evaluate(() => {
    const bar = document.querySelector(".premiere-bar");
    const about = document.querySelector(".premiere-about");
    const copy = document.querySelector(".premiere-card-copy");
    const watch = document.querySelector(".premiere-watch");
    const shell = document.querySelector(".lobby-shell");
    return {
      barTop: Math.round(bar.getBoundingClientRect().top),
      aboutBottom: Math.round(about.getBoundingClientRect().bottom),
      copyBottom: Math.round(copy.getBoundingClientRect().bottom),
      watchBottom: Math.round(watch?.getBoundingClientRect().bottom ?? 0),
      scrollY: window.scrollY,
      shellScroll: shell?.scrollTop ?? 0,
    };
  });
  check(
    `${label} final bar clears the cards`,
    data.barTop >= Math.max(data.aboutBottom, data.copyBottom, data.watchBottom) &&
      data.scrollY === 0 &&
      data.shellScroll === 0,
    JSON.stringify(data),
  );
};

const assertSkipLink = async (page, label) => {
  await page.evaluate(() => {
    window.scrollTo(0, 0);
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
  });
  await page.keyboard.press("Tab");
  const first = await page.evaluate(() => ({
    text: document.activeElement?.textContent?.trim() ?? "",
    tag: document.activeElement?.tagName ?? "",
  }));
  check(
    `${label} skip link is the first stop`,
    first.text.includes("Skip to content"),
    JSON.stringify(first),
  );
  await page.keyboard.press("Enter");
  await page.waitForTimeout(120);
  const mainId = await page.evaluate(() => document.activeElement?.id ?? "");
  check(`${label} skip link targets main`, mainId === "main-content", mainId);
  await page.keyboard.press("Tab");
  const next = await page.evaluate(() => document.activeElement?.textContent?.trim() ?? "");
  check(`${label} next Tab leaves the skip link`, !next.includes("Skip to content"), next);
};

try {
  resetLobbies();

  const aliceContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const alice = await aliceContext.newPage();
  watch(alice, "alice");
  const bobContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const bob = await bobContext.newPage();
  watch(bob, "bob");

  await login(alice, "alice");
  await alice.getByText("Friday Film Club").first().waitFor();
  const upNextTitle = alice.locator(".hub-board-up-next strong").first();
  await upNextTitle.waitFor({ timeout: 10_000 });
  check(
    "home shows the featured club's next film",
    (await upNextTitle.innerText()).trim().length > 0,
  );
  await settle(alice);
  await alice.screenshot({ path: `${out}/01-home.png`, fullPage: true });

  await assertTargets(alice, "hub utility links are 24x24", [
    ".side-label-link",
    ".side-signout",
    ".side-group",
    ".sidebar .legal-links-nav > a",
    ".hub-board-crews",
  ]);
  await assertHoverChanges(alice, "hub sign-out", ".side-signout");
  await runAxe(alice, "hub");

  const seedGroup = (await apiGroups(aliceContext)).find(
    (group) => group.name === "Friday Film Club",
  );
  removeGroupFilm(seedGroup.id, movieIdByTmdbId(27205));
  removeGroupFilm(seedGroup.id, movieIdByTmdbId(157336));
  await alice.goto(`${base}/groups`, { waitUntil: "networkidle" });
  await alice.getByText("Friday Film Club").first().waitFor();
  await assertTargets(alice, "groups page watchlist link is 24x24", [".group-open-link"]);
  await alice.goto(`${base}/groups/${seedGroup.id}`, { waitUntil: "networkidle" });
  await alice.getByRole("heading", { name: "Friday Film Club" }).waitFor();
  await assertTargets(alice, "group crumb link is 24x24", [".group-crumbs a"]);
  await alice.goto(`${base}/about`, { waitUntil: "networkidle" });
  await alice.getByRole("heading", { name: "A quieter place for movie people." }).waitFor();
  await assertTargets(alice, "legal links are 24x24", [".legal-body a", ".legal-links-nav > a"]);
  await alice.goto(`${base}/`, { waitUntil: "networkidle" });
  await alice.getByRole("button", { name: /Start a movie night/i }).waitFor();

  let releaseGroups;
  const groupsGate = new Promise((resolve) => {
    releaseGroups = resolve;
  });
  let groupsIntercepted = false;
  await alice.route("**/api/groups*", async (route) => {
    if (!groupsIntercepted) {
      groupsIntercepted = true;
      await groupsGate;
      const response = await route.fetch();
      const body = await response.json();
      if (Array.isArray(body.groups) && body.groups.length) {
        body.groups[0].name = `${body.groups[0].name} (refetched)`;
      }
      await route.fulfill({ response, json: body });
      return;
    }
    await route.continue();
  });

  await alice.getByRole("button", { name: /Start a movie night/i }).click();
  const dialog = alice.getByRole("dialog");
  await dialog.waitFor();
  const groupChoices = dialog.locator('fieldset[aria-label="Choose a group"] .choice');
  check("start dialog lists the seed group", (await groupChoices.count()) === 1);
  check(
    "start dialog has no pool chooser",
    (await dialog.getByText(/How should we pick/).count()) === 0,
  );

  for (let attempt = 0; attempt < 40 && !groupsIntercepted; attempt += 1) {
    await alice.waitForTimeout(50);
  }
  check("start dialog refetch was intercepted", groupsIntercepted);
  await dialog.locator(".choice-open").click();
  const groupsResponse = alice.waitForResponse(
    (response) => response.url().includes("/api/groups") && response.request().method() === "GET",
    { timeout: 10_000 },
  );
  releaseGroups();
  await groupsResponse;
  await dialog.getByText(/\(refetched\)/).waitFor({ timeout: 10_000 });
  check(
    "open mode survives a group refetch",
    (await dialog.locator(".choice-open").getAttribute("aria-pressed")) === "true",
  );
  await alice.unroute("**/api/groups*");

  await groupChoices.first().click();
  await dialog.getByRole("button", { name: /Start a night/i }).click();
  await alice.waitForURL(/\/lobby\/[0-9a-f-]{36}$/, { timeout: 15_000 });
  const lobbyId = new URL(alice.url()).pathname.split("/").pop();
  lobbyIds.push(lobbyId);
  setLobbyPool(lobbyId, [movieIdByTmdbId(27205), movieIdByTmdbId(157336)]);
  await alice.getByText("What should we watch?").waitFor();

  const roomUrl = alice.url();
  await alice.goto(`${base}/`, { waitUntil: "networkidle" });
  await alice.getByRole("button", { name: /Start a movie night/i }).click();
  const reopenDialog = alice.getByRole("dialog");
  await reopenDialog
    .getByRole("button", { name: /Reopen the night/i })
    .waitFor({ timeout: 10_000 });
  check(
    "existing group room is offered as reopen",
    await reopenDialog.getByRole("button", { name: /Reopen the night/i }).isVisible(),
  );
  await reopenDialog.getByRole("button", { name: /Reopen the night/i }).click();
  await alice.waitForURL(roomUrl, { timeout: 10_000 });
  await alice.getByText("What should we watch?").waitFor();

  await login(bob, "bob");
  await bob.goto(`${base}/lobby/${lobbyId}`, { waitUntil: "networkidle" });
  await bob.getByText("What should we watch?").waitFor();
  await settle(alice);
  await alice.screenshot({ path: `${out}/02-waiting.png`, fullPage: true });

  await alice.getByRole("button", { name: /alice you, waiting/ }).click();
  await bob.getByRole("button", { name: "I'm in", exact: true }).click();
  await alice.locator(".players-head").getByText("2 of 3 ready").waitFor({ timeout: 10_000 });
  await bob.locator(".players-head").getByText("2 of 3 ready").waitFor({ timeout: 10_000 });
  await alice.screenshot({ path: `${out}/03-waiting-ready.png`, fullPage: true });

  await alice.getByRole("button", { name: /Start with 2 ready/i }).click();
  await alice.getByRole("heading", { name: "The reel." }).waitFor({ timeout: 10_000 });
  await bob.getByRole("heading", { name: "The reel." }).waitFor({ timeout: 10_000 });
  check(
    "start keeps only ready players",
    (await bob.locator(".reel-head").innerText()).toLowerCase().includes("2 in the room"),
  );

  await alice.setViewportSize({ width: 1440, height: 900 });
  check(
    "reel disables pull-to-refresh",
    (await alice.locator(".reel-room").getAttribute("data-no-pull")) !== null,
  );
  check("lobby top bar has no room meta", (await alice.locator(".room-meta").count()) === 0);
  await assertReelFits(alice, "1440x900");
  await assertReelScale(alice, "1440x900", { poster: 307, card: 1007, title: 57, synopsis: 17 });
  await alice.setViewportSize({ width: 1440, height: 1200 });
  await assertReelScale(alice, "1440x1200", {
    poster: 450,
    card: 1150,
    title: 57,
    synopsis: 17,
  });
  await alice.setViewportSize({ width: 390, height: 844 });
  await assertReelScale(alice, "390x844", {
    posterMax: 200,
    card: 358,
    title: 24,
    synopsis: 11.5,
  });
  await assertReelFits(alice, "390x844");
  await assertReelDetails(alice, "390x844");
  await alice.setViewportSize({ width: 375, height: 667 });
  await assertReelFits(alice, "375x667");
  await alice.screenshot({ path: `${out}/04-playing-phone.png`, fullPage: true });
  await alice.setViewportSize({ width: 667, height: 375 });
  await assertReelFits(alice, "667x375");
  await alice.setViewportSize({ width: 568, height: 320 });
  await assertReelFits(alice, "568x320");
  await alice.setViewportSize({ width: 844, height: 390 });
  await assertReelFits(alice, "844x390");
  await alice.setViewportSize({ width: 1024, height: 500 });
  await assertReelFits(alice, "1024x500");
  await alice.setViewportSize({ width: 1024, height: 768 });
  await assertReelFits(alice, "1024x768");
  await assertReelScale(alice, "1024x768", {
    poster: 232,
    card: 932,
    title: 46.08,
    synopsis: 17,
  });
  await assertReelDetails(alice, "1024x768");
  await alice.setViewportSize({ width: 1024, height: 600 });
  await assertReelFits(alice, "1024x600");
  await alice.setViewportSize({ width: 1440, height: 1000 });

  await alice.goto(roomUrl, { waitUntil: "networkidle" });
  await alice.getByRole("heading", { name: "The reel." }).waitFor({ timeout: 10_000 });
  await assertSkipLink(alice, "lobby");
  await assertHoverChanges(alice, "lobby poster", ".reel-poster");
  await assertHoverChanges(alice, "lobby End", ".room-exit");
  await assertHoverChanges(alice, "lobby skip film", ".reel-panel .text-button.subtle");
  await runAxe(alice, "lobby");

  const reelPanelVoteHeight = await alice
    .locator(".reel-panel")
    .evaluate((panel) => Math.round(panel.getBoundingClientRect().height));

  await alice.locator(".reel-choice", { hasText: "I'm in" }).click();
  await alice.getByText(/You chose/).waitFor({ timeout: 10_000 });
  check(
    "vote choices remain available after voting",
    (await alice.locator(".reel-choice").count()) === 3,
  );

  await alice.locator(".reel-choice", { hasText: "I'm in" }).click();
  await alice.locator(".reel-choice", { hasText: "Seen it" }).click();
  await alice.locator('.reel-choice[aria-pressed="true"]', { hasText: "Seen it" }).waitFor();
  await alice.getByText(/You chose “Seen it”/).waitFor();
  check(
    "vote can change before the reveal",
    await alice.getByText(/You chose “Seen it”/).isVisible(),
  );

  await alice.locator(".reel-choice", { hasText: "I'm in" }).click();
  await alice.locator('.reel-choice[aria-pressed="true"]', { hasText: "I'm in" }).waitFor();
  await bob.locator(".reel-choice", { hasText: "I'm in" }).click();
  await alice.getByText("Everyone was in.").waitFor({ timeout: 10_000 });
  await bob.getByText("Everyone was in.").waitFor({ timeout: 10_000 });
  const reelPanelRevealHeight = await alice
    .locator(".reel-panel")
    .evaluate((panel) => Math.round(panel.getBoundingClientRect().height));
  check(
    "reel panel keeps its height through the reveal",
    reelPanelRevealHeight === reelPanelVoteHeight,
    JSON.stringify({ vote: reelPanelVoteHeight, reveal: reelPanelRevealHeight }),
  );
  check(
    "reveal keeps the manual next fallback",
    await alice.getByRole("button", { name: /Next movie/ }).isVisible(),
  );
  await alice.setViewportSize({ width: 375, height: 667 });
  await assertRevealFits(alice, "375x667");
  await settle(alice);
  await alice.screenshot({ path: `${out}/05-playing-reveal-phone.png`, fullPage: true });
  await alice.setViewportSize({ width: 1440, height: 1000 });
  await settle(alice);
  await alice.screenshot({ path: `${out}/04-playing-reveal.png`, fullPage: true });

  const secondFilm = bob
    .locator(".reel-copy")
    .getByRole("heading", { name: "Interstellar", exact: true });
  await secondFilm.waitFor({ timeout: 10_000 });
  check("second reel film is Interstellar after the auto-advance", await secondFilm.isVisible());
  await alice.waitForTimeout(500);
  const advanceToasts = await alice.locator(".toast-message").allInnerTexts();
  check(
    "auto-advance leaves no error toast",
    advanceToasts.every((text) => !/revealed|not available/i.test(text)),
    JSON.stringify(advanceToasts),
  );
  const reelPanelNextHeight = await alice
    .locator(".reel-panel")
    .evaluate((panel) => Math.round(panel.getBoundingClientRect().height));
  check(
    "reel panel keeps its height on the next movie",
    reelPanelNextHeight === reelPanelVoteHeight,
    JSON.stringify({ vote: reelPanelVoteHeight, next: reelPanelNextHeight }),
  );
  await alice.locator(".reel-choice", { hasText: "I'm in" }).click();
  await bob.locator(".reel-choice", { hasText: "I'm in" }).click();
  await alice.getByText("Everyone was in.").waitFor({ timeout: 10_000 });

  await alice.getByRole("heading", { name: /2 movies. One stage./ }).waitFor({ timeout: 10_000 });
  await bob.getByRole("heading", { name: /2 movies. One stage./ }).waitFor({ timeout: 10_000 });
  check(
    "final eyebrow keeps the group context",
    (await alice.locator(".premiere-final-head .eyebrow").innerText())
      .toLowerCase()
      .includes("friday film club"),
  );
  await alice.waitForTimeout(500);
  const finalAdvanceToasts = await alice.locator(".toast-message").allInnerTexts();
  check(
    "the last auto-advance leaves no error toast",
    finalAdvanceToasts.every((text) => !/revealed|not available/i.test(text)),
    JSON.stringify(finalAdvanceToasts),
  );
  await settle(alice);
  await alice.screenshot({ path: `${out}/05-final.png`, fullPage: true });

  await alice.setViewportSize({ width: 1440, height: 900 });
  await assertFinalFits(alice, "1440x900");
  await alice.setViewportSize({ width: 1024, height: 768 });
  await assertFinalFits(alice, "1024x768");
  await alice.setViewportSize({ width: 900, height: 900 });
  await assertFinalFits(alice, "900x900");
  await alice.setViewportSize({ width: 390, height: 844 });
  await assertFinalFits(alice, "390x844");
  const mobileFinal = await alice.evaluate(() => {
    const lineup = document.querySelector(".premiere-lineup");
    const style = lineup ? getComputedStyle(lineup) : null;
    const cards = [...document.querySelectorAll(".premiere-card")].map((card) => {
      const rect = card.getBoundingClientRect();
      return { left: Math.round(rect.left), right: Math.round(rect.right) };
    });
    const posters = [...document.querySelectorAll(".premiere-poster img")].map(
      (poster) => getComputedStyle(poster).objectFit,
    );
    return {
      display: style?.display ?? "",
      overflowX: style?.overflowX ?? "",
      cards,
      posters,
      innerWidth,
      scrollWidth: document.documentElement.scrollWidth,
    };
  });
  check(
    "390x844 finalists are a contained grid",
    mobileFinal.display === "grid" &&
      mobileFinal.overflowX === "visible" &&
      mobileFinal.cards.every((card) => card.left >= 0 && card.right <= mobileFinal.innerWidth) &&
      mobileFinal.posters.every((fit) => fit === "contain") &&
      mobileFinal.scrollWidth <= mobileFinal.innerWidth,
    JSON.stringify(mobileFinal),
  );

  const touchContext = await browser.newContext({
    viewport: { width: 390, height: 844 },
    hasTouch: true,
    isMobile: true,
    storageState: await aliceContext.storageState(),
  });
  const touchPage = await touchContext.newPage();
  watch(touchPage, "final-touch");
  await touchPage.goto(roomUrl, { waitUntil: "networkidle" });
  await touchPage
    .getByRole("heading", { name: /movies\. One stage\./ })
    .waitFor({ timeout: 10_000 });
  await touchPage.evaluate(() => window.scrollTo(0, 0));
  const touchSession = await touchContext.newCDPSession(touchPage);
  await touchSession.send("Input.dispatchTouchEvent", {
    type: "touchStart",
    touchPoints: [{ x: 195, y: 600 }],
  });
  for (let swipeY = 560; swipeY >= 260; swipeY -= 40) {
    await touchSession.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: [{ x: 195, y: swipeY }],
    });
    await touchPage.waitForTimeout(24);
  }
  await touchSession.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  await touchPage.waitForTimeout(600);
  const touchScroll = await touchPage.evaluate(() => ({
    scrollY: window.scrollY,
    contentTaller: document.documentElement.scrollHeight > window.innerHeight,
  }));
  check(
    "final room scrolls by touch on a phone",
    touchScroll.contentTaller && touchScroll.scrollY > 0,
    JSON.stringify(touchScroll),
  );
  await touchContext.close();
  await alice.setViewportSize({ width: 1440, height: 1000 });

  await alice.getByRole("button", { name: "Select Inception" }).click();
  await alice.getByRole("button", { name: /Lock in Inception/ }).click();
  await bob.getByRole("button", { name: "Select Inception" }).click();
  await bob.getByRole("button", { name: /Lock in Inception/ }).click();
  await alice.getByText("Everyone has picked. Roll the premiere.").waitFor({ timeout: 10_000 });
  await alice.waitForTimeout(2500);
  check(
    "the final pick stays manual",
    await alice.getByRole("button", { name: /Roll the pick/ }).isVisible(),
  );
  check(
    "the winner is not rolled automatically",
    (await alice.locator(".premiere-winner").count()) === 0,
  );
  await alice.screenshot({ path: `${out}/06-final-picks.png`, fullPage: true });

  await alice.getByRole("button", { name: /Roll the pick/ }).click();
  await alice
    .locator(".premiere-winner")
    .getByRole("heading", { name: "Inception" })
    .waitFor({ timeout: 10_000 });
  await bob
    .locator(".premiere-winner")
    .getByRole("heading", { name: "Inception" })
    .waitFor({ timeout: 10_000 });
  check(
    "winner shows two picks",
    (await alice.locator(".premiere-picked").innerText()).includes("2 of 2"),
  );
  check("group winner is on the watchlist", await alice.getByText("On the watchlist").isVisible());
  await settle(alice);
  await alice.screenshot({ path: `${out}/07-winner.png`, fullPage: true });

  const oldPath = new URL(alice.url()).pathname;
  await alice.getByRole("button", { name: /Start another night/ }).click();
  await alice.waitForURL(
    (url) => url.pathname !== oldPath && /\/lobby\/[0-9a-f-]{36}$/.test(url.pathname),
    { timeout: 10_000 },
  );
  await bob.waitForURL(
    (url) => url.pathname !== oldPath && /\/lobby\/[0-9a-f-]{36}$/.test(url.pathname),
    { timeout: 10_000 },
  );
  lobbyIds.push(new URL(alice.url()).pathname.split("/").pop());
  await alice.getByText("What should we watch?").waitFor();
  check("restart opens a fresh room for both players", true);

  await alice.locator(".room-exit").click();
  await alice.waitForURL(`${base}/`, { timeout: 10_000 });
  await alice.getByRole("heading", { name: "The log." }).waitFor({ timeout: 10_000 });
  check(
    "ending the room returns home",
    await alice.getByText("Friday Film Club").first().isVisible(),
  );
  await settle(alice);
  await alice.screenshot({ path: `${out}/08-home-after-night.png`, fullPage: true });

  const groups = await apiGroups(aliceContext);
  check(
    "seed club still exists",
    groups.some((group) => group.name === "Friday Film Club"),
  );

  await alice.goto(`${base}/groups/${seedGroup.id}`, { waitUntil: "networkidle" });
  const winnerCard = alice.locator(".watch-card").filter({ hasText: "Inception" }).first();
  await winnerCard.waitFor({ timeout: 10_000 });
  const winnerAdded = await winnerCard.locator(".watch-card-added").innerText();
  check(
    "group watchlist labels the movie-night winner",
    winnerAdded.includes("Winner ·"),
    winnerAdded,
  );
  check(
    "group watchlist does not credit the lobby creator",
    !winnerAdded.includes("alice") &&
      (await winnerCard.locator(".watch-card-added .avatar").count()) === 0,
    winnerAdded,
  );
  await runAxe(alice, "group-winner");
  await winnerCard.getByRole("button", { name: /About Inception/ }).click();
  const winnerSheet = alice.getByRole("dialog");
  await winnerSheet.waitFor({ timeout: 10_000 });
  check(
    "group sheet labels the movie-night winner",
    await winnerSheet.getByText(/Winner ·/).isVisible(),
  );
  await runAxe(alice, "group-winner-sheet");
  await alice.keyboard.press("Escape");
  await winnerSheet.waitFor({ state: "detached" });

  const inviteResponse = await aliceContext.request.post(
    `${base}/api/groups/${seedGroup.id}/invite`,
    { headers: await csrfHeaders(aliceContext) },
  );
  check("group invite link is available", inviteResponse.ok(), `${inviteResponse.status()}`);
  const invitePath = new URL((await inviteResponse.json()).invite_link).pathname;
  await alice.goto(`${base}${invitePath}`, { waitUntil: "networkidle" });
  await alice.getByRole("heading", { name: "A seat in Friday Film Club." }).waitFor({
    timeout: 10_000,
  });
  await assertSkipLink(alice, "join-group");
  await runAxe(alice, "join-group");

  const meaningful = unexpectedErrors(errors);
  check("no unexpected console or page errors", meaningful.length === 0, meaningful.join(" | "));
} finally {
  deleteLobbies(lobbyIds);
  await browser.close();
}

console.log(JSON.stringify({ checks, errors, screenshots: out }, null, 2));
if (unexpectedErrors(errors).length) process.exitCode = 1;
