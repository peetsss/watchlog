import {
  apiGroups,
  apiGroupWatchlist,
  assertFocusVisible,
  assertHoverChanges,
  assertRatingTargets,
  assertReducedMotionHover,
  assertTargets,
  base,
  createRecorder,
  csrfHeaders,
  deleteLobbies,
  deleteWatchProviders,
  launchBrowser,
  login,
  maxBottom,
  minBottomClearance,
  movieIdByTmdbId,
  outputDir,
  rectsOverlap,
  removeGroupFilm,
  resetLobbies,
  runAxe,
  seedWatchProviders,
  setLobbyPool,
  settle,
  unexpectedErrors,
} from "./lib/verify.mjs";

const out = await outputDir("flow");
const browser = await launchBrowser();
const { checks, errors, check, watch } = createRecorder();
const lobbyIds = [];
const inceptionId = movieIdByTmdbId(27205);
const darkKnightId = movieIdByTmdbId(155);
const interstellarId = movieIdByTmdbId(157336);
seedWatchProviders(inceptionId);
seedWatchProviders(interstellarId);

const watchlistSnapshot = (films) =>
  films
    .map((film) => ({
      id: film.movie.id,
      status: film.status,
      source: film.source,
      addedBy: film.added_by?.username ?? null,
      addedAt: film.added_at,
    }))
    .sort((a, b) => a.id - b.id);

const assertWinnerPoster = async (page, label) => {
  const raw = await page.evaluate(() => {
    const toRect = (rect) =>
      rect
        ? {
            left: rect.left,
            right: rect.right,
            top: rect.top,
            bottom: rect.bottom,
            width: rect.width,
            height: rect.height,
          }
        : null;
    const img = document.querySelector(".premiere-winner-poster img");
    if (!img) return { missing: true };
    const rect = img.getBoundingClientRect();
    const wrapper = img.parentElement?.getBoundingClientRect() ?? rect;
    const style = getComputedStyle(img);
    const title = document.querySelector(".premiere-title");
    const titleRect = title?.getBoundingClientRect() ?? null;
    const titleStyle = title ? getComputedStyle(title) : null;
    return {
      width: Math.round(rect.width),
      height: Math.round(rect.height),
      ratio: rect.height > 0 ? Number((rect.width / rect.height).toFixed(3)) : 0,
      objectFit: style.objectFit,
      rect: toRect(rect),
      wrapperRect: toRect(wrapper),
      titleRect: toRect(titleRect),
      titleVisible: Boolean(
        titleRect &&
          titleRect.width > 0 &&
          titleRect.height > 0 &&
          titleStyle &&
          titleStyle.visibility !== "hidden" &&
          titleStyle.display !== "none" &&
          Number(titleStyle.opacity) > 0,
      ),
      viewportWidth: innerWidth,
      viewportHeight: innerHeight,
    };
  });
  const centerX = raw.rect ? (raw.rect.left + raw.rect.right) / 2 : 0;
  const data = raw.missing
    ? raw
    : {
        ...raw,
        withinViewport: Boolean(
          raw.rect &&
            raw.rect.left >= -0.5 &&
            raw.rect.right <= raw.viewportWidth + 0.5 &&
            raw.rect.top >= -0.5 &&
            raw.rect.bottom <= raw.viewportHeight + 0.5,
        ),
        centeredInColumn: Boolean(
          raw.rect &&
            raw.wrapperRect &&
            Math.abs(centerX - (raw.wrapperRect.left + raw.wrapperRect.right) / 2) <= 1,
        ),
        centeredInViewport: Boolean(raw.rect && Math.abs(centerX - raw.viewportWidth / 2) <= 1),
        titleInViewport: Boolean(
          raw.titleRect &&
            raw.titleRect.top >= -0.5 &&
            raw.titleRect.bottom <= raw.viewportHeight + 0.5,
        ),
        titleClearOfPoster: Boolean(
          raw.rect && raw.titleRect && !rectsOverlap(raw.rect, raw.titleRect),
        ),
        titleBelowPoster: Boolean(
          raw.rect && raw.titleRect && raw.titleRect.top >= raw.rect.bottom - 0.5,
        ),
      };
  const mobile = data.viewportWidth <= 760;
  check(
    `${label} winner poster shows the full 2:3 poster inside the viewport`,
    !data.missing &&
      data.width > 0 &&
      data.height > 0 &&
      Math.abs(data.ratio - 2 / 3) <= 0.02 &&
      data.objectFit === "contain" &&
      data.withinViewport &&
      data.centeredInColumn &&
      data.titleVisible &&
      data.titleInViewport &&
      data.titleClearOfPoster &&
      (!mobile ||
        (data.centeredInViewport &&
          data.titleBelowPoster &&
          data.height <= data.viewportHeight * 0.42 + 1)),
    JSON.stringify(data),
  );
};

const resetScroll = async (page) => {
  await page.evaluate(() => {
    window.scrollTo(0, 0);
    document.querySelector(".lobby-shell")?.scrollTo(0, 0);
  });
  await page.waitForTimeout(250);
};

const tabToFinalBarButton = async (page) => {
  await page.evaluate(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    window.scrollTo(0, 0);
  });
  for (let step = 0; step < 60; step += 1) {
    await page.keyboard.press("Tab");
    const active = await page.evaluate(() => {
      const element = document.activeElement;
      if (!(element instanceof HTMLElement)) return null;
      const style = getComputedStyle(element);
      return {
        inBar: Boolean(element.closest(".premiere-bar")),
        isButton: element.classList.contains("btn"),
        text: element.textContent?.replace(/\s+/g, " ").trim() ?? "",
        focusVisible: element.matches(":focus-visible"),
        outlineStyle: style.outlineStyle,
        outlineWidth: Number.parseFloat(style.outlineWidth) || 0,
      };
    });
    if (active?.inBar && active.isButton) return active;
  }
  return null;
};

const readReelStamp = async (page) => {
  const raw = await page.evaluate(() => {
    const toRect = (rect) =>
      rect
        ? {
            left: rect.left,
            right: rect.right,
            top: rect.top,
            bottom: rect.bottom,
            width: rect.width,
            height: rect.height,
          }
        : null;
    const poster = document.querySelector(".reel-poster");
    const stamp = document.querySelector(".reel-stamp");
    const stampStyle = stamp ? getComputedStyle(stamp) : null;
    const posterRect = poster?.getBoundingClientRect();
    const stampRect = stamp?.getBoundingClientRect();
    const titleRect = document.querySelector(".reel-copy h2")?.getBoundingClientRect();
    return {
      hasStamp: Boolean(stamp),
      stampVisible: Boolean(
        stamp &&
          stampStyle &&
          stampRect &&
          stampRect.width > 0 &&
          stampRect.height > 0 &&
          stampStyle.display !== "none" &&
          stampStyle.visibility !== "hidden",
      ),
      stampOutsidePoster: Boolean(stamp && poster && !poster.contains(stamp)),
      stampRect: toRect(stampRect),
      posterRect: toRect(posterRect),
      titleRect: toRect(titleRect),
    };
  });
  const { stampRect, posterRect, titleRect, ...rest } = raw;
  return {
    ...rest,
    stampClear: Boolean(
      stampRect &&
        posterRect &&
        titleRect &&
        !rectsOverlap(stampRect, posterRect) &&
        !rectsOverlap(stampRect, titleRect),
    ),
  };
};

const assertReelFits = async (page, label, { expectStamp = false } = {}) => {
  await resetScroll(page);
  const layoutData = await page.evaluate(() => {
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
  const data = { ...layoutData, ...(await readReelStamp(page)) };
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
  if (expectStamp) {
    check(
      `${label} reel stamp is visible outside the poster and title`,
      data.hasStamp && data.stampVisible && data.stampOutsidePoster && data.stampClear,
      JSON.stringify(data),
    );
  }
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
  const layoutData = await page.evaluate(() => {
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
  const data = { ...layoutData, ...(await readReelStamp(page)) };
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
  check(
    `${label} reveal stamp is visible outside the poster and title`,
    data.hasStamp && data.stampVisible && data.stampOutsidePoster && data.stampClear,
    JSON.stringify(data),
  );
};

const assertFinalFits = async (page, label) => {
  await resetScroll(page);
  const raw = await page.evaluate(() => {
    const rectsOf = (selector) =>
      [...document.querySelectorAll(selector)].map((element) => {
        const rect = element.getBoundingClientRect();
        return {
          left: rect.left,
          right: rect.right,
          top: rect.top,
          bottom: rect.bottom,
          width: rect.width,
          height: rect.height,
        };
      });
    const bar = document.querySelector(".premiere-bar");
    const barRect = bar.getBoundingClientRect();
    const shell = document.querySelector(".lobby-shell");
    const lede = document.querySelector(".premiere-final-head .lede");
    const ledeStyle = lede ? getComputedStyle(lede) : null;
    const ledeRect = lede?.getBoundingClientRect();
    return {
      barTop: Math.round(barRect.top),
      barBottom: Math.round(barRect.bottom),
      ledeVisible: Boolean(
        lede &&
          ledeStyle &&
          ledeRect &&
          ledeStyle.display !== "none" &&
          ledeStyle.visibility !== "hidden" &&
          Number(ledeStyle.opacity) > 0 &&
          ledeRect.width > 1 &&
          ledeRect.height > 1 &&
          ledeRect.top >= 0 &&
          ledeRect.bottom <= innerHeight,
      ),
      aboutRects: rectsOf(".premiere-about"),
      copyRects: rectsOf(".premiere-card-copy"),
      watchRects: rectsOf(".premiere-watch"),
      cardRects: rectsOf(".premiere-card"),
      viewport: innerHeight,
      width: innerWidth,
      scrollY: window.scrollY,
      shellScroll: shell?.scrollTop ?? 0,
      docScrollWidth: document.documentElement.scrollWidth,
    };
  });
  const { aboutRects, copyRects, watchRects, cardRects, ...layout } = raw;
  const data = {
    ...layout,
    aboutBottom: maxBottom(aboutRects),
    copyBottom: maxBottom(copyRects),
    watchBottom: maxBottom(watchRects),
    cardBottom: maxBottom(cardRects),
  };
  check(
    `${label} final bar sits fully inside the viewport`,
    data.barTop >= 0 &&
      data.barBottom <= data.viewport + 1 &&
      data.viewport - data.barBottom >= minBottomClearance(data.width) - 1 &&
      data.docScrollWidth <= data.width,
    JSON.stringify(data),
  );
  check(
    `${label} final bar clears the cards`,
    data.barTop >=
      Math.max(data.aboutBottom, data.copyBottom, data.watchBottom, data.cardBottom) - 1 &&
      data.scrollY === 0 &&
      data.shellScroll === 0,
    JSON.stringify(data),
  );
  check(`${label} final lede is visible`, data.ledeVisible, JSON.stringify(data));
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
  await assertFocusVisible(alice, check, "home primary button", ".hub-board-actions .btn-primary");
  await assertFocusVisible(alice, check, "home side nav link", ".side-nav-link:not(.is-active)");

  await assertTargets(alice, check, "hub utility links are 24x24", [
    ".side-label-link",
    ".side-signout",
    ".side-group",
    ".sidebar .legal-links-nav > a",
    ".hub-board-crews",
  ]);
  await assertHoverChanges(alice, check, "hub sign-out", ".side-signout");
  await assertHoverChanges(alice, check, "active home nav", ".side-nav-link.is-active");
  await assertHoverChanges(alice, check, "inactive home nav", ".side-nav-link:not(.is-active)");
  await assertHoverChanges(alice, check, "sidebar groups link", ".side-label-link");
  await assertHoverChanges(alice, check, "sidebar legal link", ".sidebar .legal-links a");
  await assertHoverChanges(alice, check, "home crews link", ".hub-board-crews");
  if ((await alice.locator(".hub-board-last.is-link").count()) > 0) {
    await assertHoverChanges(alice, check, "home last watched", ".hub-board-last.is-link");
  }
  await runAxe(alice, check, "hub");

  const seedGroup = (await apiGroups(aliceContext)).find(
    (group) => group.name === "Friday Film Club",
  );
  removeGroupFilm(seedGroup.id, inceptionId);
  removeGroupFilm(seedGroup.id, interstellarId);
  removeGroupFilm(seedGroup.id, darkKnightId);
  await alice.goto(`${base}/groups`, { waitUntil: "networkidle" });
  await alice.getByText("Friday Film Club").first().waitFor();
  await assertTargets(alice, check, "groups page watchlist link is 24x24", [".group-open-link"]);
  await assertHoverChanges(alice, check, "group name link", ".group-name-link h2");
  await assertHoverChanges(alice, check, "groups open link", ".group-open-link");
  await alice.goto(`${base}/groups/${seedGroup.id}`, { waitUntil: "networkidle" });
  await alice.getByRole("heading", { name: "Friday Film Club" }).waitFor();
  await assertTargets(alice, check, "group crumb link is 24x24", [".group-crumbs a"]);
  await alice.locator(".group-search input").fill("Inception");
  await assertHoverChanges(alice, check, "group search clear", ".search-clear");
  await alice.locator(".group-search input").fill("");
  await alice.goto(`${base}/about`, { waitUntil: "networkidle" });
  await alice.getByRole("heading", { name: "A quieter place for movie people." }).waitFor();
  await assertFocusVisible(alice, check, "legal text link", ".legal-body a:not(.legal-anchor)");
  await assertFocusVisible(alice, check, "legal back link", ".legal-back");
  await assertTargets(alice, check, "legal links are 24x24", [
    ".legal-body a",
    ".legal-links-nav > a",
  ]);
  await alice.goto(`${base}/search?group=${seedGroup.id}`, { waitUntil: "networkidle" });
  await alice.getByRole("heading", { name: "Search", exact: true }).waitFor();
  await alice.getByLabel("Search movies and series by title").fill("Inception");
  await alice.locator(".search-card").first().waitFor({ timeout: 10_000 });
  await assertReducedMotionHover(
    alice,
    check,
    "search result card",
    ".search-card",
    ".search-card",
    [".search-card .search-poster img"],
  );
  await alice.locator(".filter-chip").first().waitFor({ timeout: 10_000 });
  await assertHoverChanges(alice, check, "search active filter chip", ".filter-chip.is-active");
  await assertHoverChanges(alice, check, "search filter chip", ".filter-chip:not(.is-active)");
  await alice.locator(".search-clear").waitFor({ timeout: 10_000 });
  await assertHoverChanges(alice, check, "search page clear", ".search-clear");
  await alice.getByLabel("Search movies and series by title").fill("");
  await assertHoverChanges(alice, check, "active search nav", ".side-nav-link.is-active");
  await assertHoverChanges(alice, check, "search back link", ".search-back-link");
  await alice.goto(`${base}/`, { waitUntil: "networkidle" });
  await alice.getByRole("button", { name: /Start a movie night/i }).waitFor();
  await assertHoverChanges(alice, check, "hub primary button", ".hub-board-actions .btn-primary");
  await assertHoverChanges(
    alice,
    check,
    "hub secondary button",
    ".hub-board-actions .btn-secondary",
  );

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
  await dialog.locator(".choice.is-selected").waitFor({ timeout: 10_000 });
  await assertHoverChanges(
    alice,
    check,
    "start dialog selected choice",
    dialog.locator(".choice.is-selected"),
  );
  await assertHoverChanges(
    alice,
    check,
    "start dialog cancel",
    dialog.locator(".dialog-footer .btn-ghost"),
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
  setLobbyPool(lobbyId, [inceptionId, interstellarId]);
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
  const initialStamp = await readReelStamp(alice);
  check(
    "reel has no vote stamp before voting",
    !initialStamp.hasStamp,
    JSON.stringify(initialStamp),
  );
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
  await assertRatingTargets(alice, check, "390x844 playing", ".reel-copy .movie-rating-link");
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
  await assertFocusVisible(alice, check, "reel vote choice", ".reel-choice");
  await assertHoverChanges(alice, check, "lobby poster", ".reel-poster");
  await assertHoverChanges(alice, check, "lobby End", ".room-exit");
  await assertHoverChanges(alice, check, "lobby skip film", ".reel-panel .text-button.subtle");
  await assertHoverChanges(alice, check, "lobby rating link", ".reel-copy .movie-rating-link");
  await runAxe(alice, check, "lobby");

  const reelPanelVoteHeight = await alice
    .locator(".reel-panel")
    .evaluate((panel) => Math.round(panel.getBoundingClientRect().height));

  await alice.locator(".reel-choice", { hasText: "I'm in" }).click();
  await alice.getByText(/You chose/).waitFor({ timeout: 10_000 });
  check(
    "vote choices remain available after voting",
    (await alice.locator(".reel-choice").count()) === 3,
  );
  check(
    "selected vote choice is marked pressed",
    (await alice.locator(".reel-choice.is-selected").getAttribute("aria-pressed")) === "true",
  );
  await assertHoverChanges(alice, check, "selected vote choice", ".reel-choice.is-selected");
  await assertReducedMotionHover(alice, check, "selected vote choice", ".reel-choice.is-selected");

  await alice.setViewportSize({ width: 390, height: 844 });
  await assertReelFits(alice, "390x844 voted", { expectStamp: true });
  await alice.setViewportSize({ width: 375, height: 667 });
  await assertReelFits(alice, "375x667 voted", { expectStamp: true });
  await alice.setViewportSize({ width: 568, height: 320 });
  await assertReelFits(alice, "568x320 voted", { expectStamp: true });
  await alice.setViewportSize({ width: 844, height: 390 });
  await assertReelFits(alice, "844x390 voted", { expectStamp: true });
  await alice.setViewportSize({ width: 1440, height: 900 });
  await assertReelFits(alice, "1440x900 voted", { expectStamp: true });
  await alice.setViewportSize({ width: 1440, height: 1000 });
  await settle(alice);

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
  const namedFinalist = await alice
    .getByRole("button", {
      name: /^01 Inception 2010 · 148 min · Action, Science Fiction Select Inception$/,
    })
    .count();
  check(
    "finalist buttons name their visible card text and pick action",
    namedFinalist > 0,
    String(namedFinalist),
  );
  await assertHoverChanges(
    alice,
    check,
    "finalist card",
    ".premiere-card:not(.is-selected) .premiere-select",
  );
  await assertHoverChanges(alice, check, "finalist About", ".premiere-about");
  await runAxe(alice, check, "final");

  await alice.setViewportSize({ width: 1440, height: 900 });
  await assertFinalFits(alice, "1440x900");
  await alice.setViewportSize({ width: 1024, height: 768 });
  await assertFinalFits(alice, "1024x768");
  await alice.setViewportSize({ width: 900, height: 900 });
  await assertFinalFits(alice, "900x900");
  await alice.setViewportSize({ width: 390, height: 844 });
  await assertFinalFits(alice, "390x844");
  await assertTargets(alice, check, "390x844 final bar buttons are 24x24", [".premiere-bar .btn"]);
  const finalBarPointer = await alice.evaluate(() =>
    [...document.querySelectorAll(".premiere-bar .btn")].map((button) => {
      const rect = button.getBoundingClientRect();
      const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2);
      return {
        text: button.textContent?.replace(/\s+/g, " ").trim() ?? "",
        reachable: Boolean(hit && (hit === button || button.contains(hit))),
      };
    }),
  );
  check(
    "390x844 final bar buttons are reachable by pointer",
    finalBarPointer.length > 0 && finalBarPointer.every((button) => button.reachable),
    JSON.stringify(finalBarPointer),
  );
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
  await alice.setViewportSize({ width: 1440, height: 600 });
  await settle(alice);
  const finalScrollBefore = await alice.evaluate(() => {
    const shell = document.querySelector(".lobby-shell");
    return { clientHeight: shell?.clientHeight ?? 0, scrollHeight: shell?.scrollHeight ?? 0 };
  });
  await alice.mouse.move(720, 300);
  await alice.mouse.wheel(0, 400);
  await alice.waitForTimeout(100);
  const finalScroll = await alice.evaluate(() => ({
    shell: document.querySelector(".lobby-shell")?.scrollTop ?? 0,
    window: window.scrollY,
  }));
  check(
    "final round scrolls internally with the mouse wheel",
    finalScrollBefore.scrollHeight > finalScrollBefore.clientHeight &&
      finalScroll.shell > 0 &&
      finalScroll.window === 0,
    JSON.stringify({ finalScrollBefore, finalScroll }),
  );
  await alice.setViewportSize({ width: 1440, height: 1000 });
  await alice.evaluate(() => {
    const shell = document.querySelector(".lobby-shell");
    if (shell) shell.scrollTop = 0;
  });

  const aliceInception = alice.getByRole("button", { name: "Select Inception" });
  const aliceInterstellar = alice.getByRole("button", { name: "Select Interstellar" });
  check(
    "final lock is disabled with no selection",
    await alice.getByRole("button", { name: "Lock in 0 movies" }).isDisabled(),
  );
  check(
    "final status asks for at least one pick",
    (await alice.locator(".premiere-status").innerText()).includes(
      "Pick at least one movie to lock in.",
    ),
  );
  await aliceInception.click();
  check(
    "final card toggles on",
    (await aliceInception.getAttribute("aria-pressed")) === "true" &&
      (await aliceInception.locator(".premiere-check").count()) === 1,
  );
  check(
    "final lock counts one selected movie",
    await alice.getByRole("button", { name: "Lock in 1 movie" }).isEnabled(),
  );
  await aliceInterstellar.click();
  check(
    "final lock counts two selected movies",
    (await aliceInception.getAttribute("aria-pressed")) === "true" &&
      (await aliceInterstellar.getAttribute("aria-pressed")) === "true" &&
      (await alice.getByRole("button", { name: "Lock in 2 movies" }).isEnabled()),
  );
  check(
    "final status counts two selected movies",
    (await alice.locator(".premiere-status").innerText()).includes(
      "2 selected. Lock in when you're ready.",
    ),
  );
  await aliceInception.click();
  check(
    "final card toggles off on a second click",
    (await aliceInception.getAttribute("aria-pressed")) === "false" &&
      (await aliceInception.locator(".premiere-check").count()) === 0 &&
      (await alice.getByRole("button", { name: "Lock in 1 movie" }).isEnabled()),
  );
  await aliceInception.click();
  check(
    "final card toggles back on",
    (await aliceInception.getAttribute("aria-pressed")) === "true" &&
      (await aliceInception.locator(".premiere-check").count()) === 1 &&
      (await alice.getByRole("button", { name: "Lock in 2 movies" }).isEnabled()),
  );
  await assertHoverChanges(
    alice,
    check,
    "selected finalist card",
    ".premiere-card.is-selected .premiere-select",
  );
  const lockIn = await tabToFinalBarButton(alice);
  check(
    "final bar lock-in is reachable by keyboard and focus-visible",
    lockIn?.text.includes("Lock in 2 movies") &&
      lockIn.focusVisible &&
      lockIn.outlineStyle !== "none" &&
      lockIn.outlineWidth >= 2,
    JSON.stringify(lockIn),
  );
  await alice.keyboard.press("Enter");
  await alice.getByText(/Locked in\. 1 of 2 picks are in/).waitFor({ timeout: 10_000 });
  check(
    "final cards disable after locking",
    (await aliceInception.isDisabled()) && (await aliceInterstellar.isDisabled()),
  );
  const lockedFinalists = await alice.evaluate(() =>
    [...document.querySelectorAll(".premiere-card")].map((card) => {
      const select = card.querySelector(".premiere-select");
      return {
        title: card.querySelector(".premiere-card-copy strong")?.textContent?.trim() ?? "",
        selected: card.classList.contains("is-selected"),
        pressed: select?.getAttribute("aria-pressed"),
        disabled: select?.disabled === true,
        opacity: select instanceof HTMLElement ? Number(getComputedStyle(select).opacity) : 0,
      };
    }),
  );
  const lockedInception = lockedFinalists.find((card) => card.title === "Inception");
  const lockedInterstellar = lockedFinalists.find((card) => card.title === "Interstellar");
  check(
    "locked finalist selection marks both chosen cards pressed and disables every pick",
    lockedFinalists.length === 2 &&
      lockedInception?.selected === true &&
      lockedInception?.pressed === "true" &&
      lockedInterstellar?.selected === true &&
      lockedInterstellar?.pressed === "true" &&
      lockedFinalists.every((card) => card.disabled),
    JSON.stringify(lockedFinalists),
  );
  check(
    "locked finalist selection keeps selected cards undimmed",
    lockedFinalists.length === 2 &&
      lockedFinalists.every((card) => card.selected && card.opacity === 1),
    JSON.stringify(lockedFinalists),
  );
  await bob.getByRole("button", { name: /Inception.*Select Inception/ }).click();
  await bob.getByRole("button", { name: /Interstellar.*Select Interstellar/ }).click();
  await bob.getByRole("button", { name: "Lock in 2 movies" }).click();
  await alice.getByText("Everyone has picked. Roll the premiere.").waitFor({ timeout: 10_000 });
  const revealedPickCounts = (await alice.locator(".premiere-pick-count").allInnerTexts()).map(
    (text) => text.trim(),
  );
  check(
    "revealed finalists show their pick counts",
    revealedPickCounts.length === 2 && revealedPickCounts.every((text) => text === "2 picks"),
    JSON.stringify(revealedPickCounts),
  );
  const revealedFinalist = await alice
    .getByRole("button", {
      name: /^01 Inception 2010 · 148 min · Action, Science Fiction 2 picks Select Inception$/,
    })
    .count();
  check(
    "revealed finalist buttons include their visible pick count",
    revealedFinalist > 0,
    String(revealedFinalist),
  );
  check(
    "locked cards stay disabled after reveal",
    (await aliceInception.isDisabled()) && (await aliceInterstellar.isDisabled()),
  );
  await alice.waitForTimeout(2500);
  check(
    "the final roll stays manual",
    await alice.getByRole("button", { name: /Roll the pick/ }).isVisible(),
  );
  check(
    "the winners are not rolled automatically",
    (await alice.locator(".premiere-winner").count()) === 0,
  );
  await alice.screenshot({ path: `${out}/06-final-picks.png`, fullPage: true });

  const rollPick = await tabToFinalBarButton(alice);
  check(
    "final bar roll action is reachable by keyboard and focus-visible",
    rollPick?.text.includes("Roll the pick") &&
      rollPick.focusVisible &&
      rollPick.outlineStyle !== "none" &&
      rollPick.outlineWidth >= 2,
    JSON.stringify(rollPick),
  );
  await alice.keyboard.press("Space");
  await alice.locator(".premiere-winner-entry").first().waitFor({ timeout: 10_000 });
  await bob.locator(".premiere-winner-entry").first().waitFor({ timeout: 10_000 });
  const winnerEntries = alice.locator(".premiere-winner-entry");
  const winnerTitles = (await winnerEntries.locator(".premiere-title").allInnerTexts()).map(
    (text) => text.trim(),
  );
  check(
    "finished room shows both unanimous winners equally",
    (await winnerEntries.count()) === 2 &&
      JSON.stringify(winnerTitles) === JSON.stringify(["Inception", "Interstellar"]),
    JSON.stringify(winnerTitles),
  );
  const winnerHeadings = await winnerEntries
    .locator(".premiere-title")
    .evaluateAll((nodes) => nodes.map((node) => node.tagName));
  check(
    "every winner uses the same heading level",
    winnerHeadings.length === 2 && winnerHeadings.every((tag) => tag === "H2"),
    JSON.stringify(winnerHeadings),
  );
  const winnerPicks = (await winnerEntries.locator(".premiere-picked").allInnerTexts()).map(
    (text) => text.trim(),
  );
  check(
    "both winners show two of two picks",
    winnerPicks.length === 2 && winnerPicks.every((text) => text.includes("2 of 2 picked it")),
    JSON.stringify(winnerPicks),
  );
  const winnerWatch = (await winnerEntries.locator(".watch-compact").allInnerTexts()).map((text) =>
    text.trim(),
  );
  check(
    "both winners show watch availability",
    winnerWatch.length === 2 &&
      winnerWatch.every(
        (text) => text.toLowerCase().includes("where to watch") && text.includes("Netflix"),
      ),
    JSON.stringify(winnerWatch),
  );
  const winnerWatchlistLinks = alice.getByRole("link", { name: /On the watchlist/ });
  check(
    "winner room has one group watchlist link",
    (await winnerWatchlistLinks.count()) === 1 &&
      (await winnerWatchlistLinks.getAttribute("href")) === `/groups/${seedGroup.id}`,
  );
  check(
    "winner room has no tie banner",
    (await alice.locator(".premiere-winner").getByText(/tie/i).count()) === 0,
  );
  check(
    "both winners offer About",
    (await alice.getByRole("button", { name: "About the movie" }).count()) === 2,
  );
  for (const [index, title] of ["Inception", "Interstellar"].entries()) {
    await winnerEntries.nth(index).getByRole("button", { name: "About the movie" }).click();
    const winnerDialog = alice.getByRole("dialog");
    await winnerDialog.waitFor({ timeout: 10_000 });
    check(
      `${title} opens from the winner room with the winner badge`,
      (await winnerDialog.getByRole("heading", { name: title }).isVisible()) &&
        (await winnerDialog.getByText("Tonight's pick", { exact: true }).isVisible()) &&
        (await winnerDialog.getByText("The room has spoken", { exact: true }).isVisible()),
    );
    await alice.keyboard.press("Escape");
    await winnerDialog.waitFor({ state: "detached" });
  }
  await settle(alice);
  const winnerViewport = await alice.evaluate(() => {
    const shell = document.querySelector(".lobby-shell");
    return {
      shellClientHeight: shell?.clientHeight ?? 0,
      shellScrollHeight: shell?.scrollHeight ?? 0,
      documentScrollHeight: document.documentElement.scrollHeight,
      innerHeight: window.innerHeight,
    };
  });
  check(
    "winner room fits the viewport without scrolling",
    winnerViewport.shellScrollHeight <= winnerViewport.shellClientHeight &&
      winnerViewport.documentScrollHeight <= winnerViewport.innerHeight,
    JSON.stringify(winnerViewport),
  );
  await alice.mouse.move(720, 500);
  await alice.mouse.wheel(0, 600);
  await alice.waitForTimeout(100);
  const winnerScroll = await alice.evaluate(() => ({
    shell: document.querySelector(".lobby-shell")?.scrollTop ?? 0,
    window: window.scrollY,
  }));
  check(
    "winner room ignores mouse wheel scrolling",
    winnerScroll.shell === 0 && winnerScroll.window === 0,
    JSON.stringify(winnerScroll),
  );
  await alice.screenshot({ path: `${out}/07-winner.png`, fullPage: true });
  await runAxe(alice, check, "winner");
  await assertHoverChanges(alice, check, "winner About the movie", ".premiere-about-film");
  await assertHoverChanges(alice, check, "winner Start another night", ".premiere-again");
  await assertWinnerPoster(alice, "1440x1000");
  await alice.setViewportSize({ width: 390, height: 844 });
  await settle(alice);
  await assertWinnerPoster(alice, "390x844");
  await alice.screenshot({ path: `${out}/07-winner-mobile.png`, fullPage: true });
  await alice.setViewportSize({ width: 375, height: 667 });
  await settle(alice);
  await assertWinnerPoster(alice, "375x667");
  await alice.setViewportSize({ width: 1440, height: 1000 });
  await settle(alice);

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
  for (const title of ["Inception", "Interstellar"]) {
    const winnerCard = alice.locator(".watch-card").filter({ hasText: title }).first();
    await winnerCard.waitFor({ timeout: 10_000 });
    const winnerAdded = await winnerCard.locator(".watch-card-added").innerText();
    check(
      `group watchlist labels ${title} as a movie-night winner`,
      winnerAdded.includes("Winner ·") && !winnerAdded.includes("alice"),
      winnerAdded,
    );
    check(
      `group watchlist does not credit the lobby creator for ${title}`,
      (await winnerCard.locator(".watch-card-added .avatar").count()) === 0,
      winnerAdded,
    );
  }
  const winnerFilms = await apiGroupWatchlist(aliceContext, seedGroup.id);
  const winnerFilmById = new Map(winnerFilms.map((film) => [film.movie.id, film]));
  check(
    "both unanimous winners were added as movie-night entries",
    [inceptionId, interstellarId].every((movieId) => {
      const film = winnerFilmById.get(movieId);
      return film?.source === "movie_night" && film.added_by === null;
    }),
    JSON.stringify(watchlistSnapshot(winnerFilms)),
  );
  const winnerCard = alice.locator(".watch-card").filter({ hasText: "Inception" }).first();
  await runAxe(alice, check, "group-winner");
  await winnerCard.getByRole("button", { name: /About Inception/ }).click();
  const winnerSheet = alice.getByRole("dialog");
  await winnerSheet.waitFor({ timeout: 10_000 });
  check(
    "group sheet labels the movie-night winner",
    await winnerSheet.getByText(/Winner ·/).isVisible(),
  );
  await runAxe(alice, check, "group-winner-sheet");
  await alice.keyboard.press("Escape");
  await winnerSheet.waitFor({ state: "detached" });

  const watchlistBeforeSplit = watchlistSnapshot(winnerFilms);
  await alice.goto(`${base}/`, { waitUntil: "networkidle" });
  await alice.getByRole("button", { name: /Start a movie night/i }).click();
  const splitDialog = alice.getByRole("dialog");
  await splitDialog.waitFor();
  await splitDialog.locator('fieldset[aria-label="Choose a group"] .choice').first().click();
  await splitDialog.getByRole("button", { name: /Start a night/i }).click();
  await alice.waitForURL(/\/lobby\/[0-9a-f-]{36}$/, { timeout: 15_000 });
  const splitLobbyId = new URL(alice.url()).pathname.split("/").pop();
  lobbyIds.push(splitLobbyId);
  setLobbyPool(splitLobbyId, [darkKnightId, inceptionId]);
  await alice.getByText("What should we watch?").waitFor();
  await bob.goto(`${base}/lobby/${splitLobbyId}`, { waitUntil: "networkidle" });
  await bob.getByText("What should we watch?").waitFor();

  await alice.getByRole("button", { name: /alice you, waiting/ }).click();
  await bob.getByRole("button", { name: "I'm in", exact: true }).click();
  await alice.locator(".players-head").getByText("2 of 3 ready").waitFor({ timeout: 10_000 });
  await alice.getByRole("button", { name: /Start with 2 ready/i }).click();
  await alice.getByRole("heading", { name: "The reel." }).waitFor({ timeout: 10_000 });
  await bob.getByRole("heading", { name: "The reel." }).waitFor({ timeout: 10_000 });

  await alice.locator(".reel-choice", { hasText: "I'm in" }).click();
  await bob.locator(".reel-choice", { hasText: "I'm in" }).click();
  await alice.getByText("Everyone was in.").waitFor({ timeout: 10_000 });
  await alice
    .locator(".reel-copy")
    .getByRole("heading", { name: "Inception", exact: true })
    .waitFor({
      timeout: 10_000,
    });
  await bob.locator(".reel-copy").getByRole("heading", { name: "Inception", exact: true }).waitFor({
    timeout: 10_000,
  });
  await alice.locator(".reel-choice", { hasText: "I'm in" }).click();
  await bob.locator(".reel-choice", { hasText: "I'm in" }).click();
  await alice.getByText("Everyone was in.").waitFor({ timeout: 10_000 });
  await alice.getByRole("heading", { name: /2 movies. One stage./ }).waitFor({ timeout: 10_000 });
  await bob.getByRole("heading", { name: /2 movies. One stage./ }).waitFor({ timeout: 10_000 });

  await alice.getByRole("button", { name: "Select Inception" }).click();
  await alice.getByRole("button", { name: "Lock in 1 movie" }).click();
  await bob.getByRole("button", { name: "Select The Dark Knight" }).click();
  await bob.getByRole("button", { name: "Lock in 1 movie" }).click();
  await alice.getByText("Everyone has picked. Roll the premiere.").waitFor({ timeout: 10_000 });
  await bob.getByText("Everyone has picked. Roll the premiere.").waitFor({ timeout: 10_000 });
  const splitPickCounts = (await alice.locator(".premiere-pick-count").allInnerTexts()).map(
    (text) => text.trim(),
  );
  check(
    "split finalists each show one pick",
    splitPickCounts.length === 2 && splitPickCounts.every((text) => text === "1 pick"),
    JSON.stringify(splitPickCounts),
  );
  await alice.getByRole("button", { name: /Roll the pick/ }).click();
  await alice.getByRole("heading", { name: "No unanimous pick." }).waitFor({ timeout: 10_000 });
  await bob.getByRole("heading", { name: "No unanimous pick." }).waitFor({ timeout: 10_000 });
  const noWinnerBody =
    "No movie got everyone's pick tonight, so nothing was added to the watchlist.";
  check(
    "no-unanimous room shows the group copy",
    await alice.getByText(noWinnerBody, { exact: true }).isVisible(),
  );
  check(
    "no-unanimous room has no winner entries or watchlist link",
    (await alice.locator(".premiere-winner-entry").count()) === 0 &&
      (await alice.getByRole("link", { name: /On the watchlist/ }).count()) === 0,
  );
  const filmsAfterSplit = await apiGroupWatchlist(aliceContext, seedGroup.id);
  check(
    "split night leaves the group watchlist unchanged",
    JSON.stringify(watchlistSnapshot(filmsAfterSplit)) === JSON.stringify(watchlistBeforeSplit) &&
      !filmsAfterSplit.some((film) => film.movie.id === darkKnightId),
    JSON.stringify(watchlistSnapshot(filmsAfterSplit)),
  );
  await settle(alice);
  await alice.screenshot({ path: `${out}/09-no-unanimous.png`, fullPage: true });
  await bob.getByRole("button", { name: "Back home" }).click();
  await bob.waitForURL(`${base}/`, { timeout: 10_000 });
  await alice.getByRole("button", { name: "Back home" }).click();
  await alice.waitForURL(`${base}/`, { timeout: 10_000 });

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
  await runAxe(alice, check, "join-group");

  const meaningful = unexpectedErrors(errors);
  check("no unexpected console or page errors", meaningful.length === 0, meaningful.join(" | "));
} finally {
  deleteLobbies(lobbyIds);
  deleteWatchProviders(inceptionId);
  deleteWatchProviders(interstellarId);
  await browser.close();
}

console.log(JSON.stringify({ checks, errors, screenshots: out }, null, 2));
if (unexpectedErrors(errors).length) process.exitCode = 1;
