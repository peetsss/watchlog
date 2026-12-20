import fs from "node:fs";
import { createRequire } from "node:module";
import {
  addFilmFromApi,
  base,
  createGroupFromApi,
  createRecorder,
  deleteGroups,
  deleteUsers,
  launchBrowser,
  outputDir,
  register,
  settle,
  unexpectedErrors,
} from "./lib/verify.mjs";

const out = await outputDir("list");
const browser = await launchBrowser();
const { checks, errors, check, watch } = createRecorder();
const username = `verify_list_${Date.now()}`;
const groups = [];
const axeSource = fs.readFileSync(
  createRequire(import.meta.url).resolve("axe-core/axe.min.js"),
  "utf8",
);

const runAxe = async (page, label) => {
  if (!(await page.evaluate(() => Boolean(window.axe)))) {
    await page.addScriptTag({ content: axeSource });
  }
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

const assertNoOverflow = async (page, label) => {
  const result = await page.evaluate(() => ({
    documentOverflow: document.documentElement.scrollWidth > window.innerWidth + 1,
    width: window.innerWidth,
    scrollWidth: document.documentElement.scrollWidth,
  }));
  check(label, !result.documentOverflow, JSON.stringify(result));
};

const assertTargets = async (page, label, selectors, minSize = 44) => {
  const targets = await page.evaluate(
    (selectors) =>
      selectors.flatMap((selector) => {
        const elements = Array.from(document.querySelectorAll(selector));
        if (!elements.length) return [{ selector, missing: true }];
        return elements.map((element) => {
          const rect = element.getBoundingClientRect();
          return {
            selector,
            width: Math.round(rect.width),
            height: Math.round(rect.height),
          };
        });
      }),
    selectors,
  );
  check(
    label,
    targets.every(
      (target) =>
        !target.missing && Number(target.width) >= minSize && Number(target.height) >= minSize,
    ),
    JSON.stringify(targets),
  );
};

const setRangeValue = async (locator, value) => {
  await locator.evaluate((element, next) => {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
    setter?.call(element, String(next));
    element.dispatchEvent(new Event("input", { bubbles: true }));
    element.dispatchEvent(new Event("change", { bubbles: true }));
  }, value);
};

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
  context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  page = await context.newPage();
  watch(page, "list");

  await register(page, username);
  await page.waitForLoadState("networkidle");

  const group = await createGroupFromApi(context, `Verify List ${Date.now()}`);
  groups.push(group);
  await addFilmFromApi(context, group.id, 157336);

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
    check(
      "empty My list section shows an empty hint",
      await section.locator(".list-empty-hint").isVisible(),
    );
  }
  await settle(page);
  await runAxe(page, "My list empty");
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
  await assertTargets(page, "mobile bottom nav targets are 44px", [".bottom-nav-link"]);
  await page.setViewportSize({ width: 1440, height: 1000 });

  await page.goto(`${base}/search`, { waitUntil: "networkidle" });
  await page.getByLabel("Search movies and series by title").fill("Inception");
  const inceptionCard = page.locator(".search-card").filter({ hasText: "Inception" }).first();
  await inceptionCard.waitFor({ timeout: 15_000 });
  const addInception = inceptionCard.getByRole("button", {
    name: "Add Inception to Want to watch",
  });
  const addInceptionResponse = waitForListWrite(page, "PUT");
  await addInception.click();
  await addInceptionResponse;
  await inceptionCard
    .getByRole("button", { name: "Inception is in Want to watch" })
    .waitFor({ timeout: 10_000 });
  check(
    "search result marks Inception as added to Want to watch",
    await inceptionCard.getByRole("button", { name: "Inception is in Want to watch" }).isDisabled(),
  );

  await page.getByLabel("Search movies and series by title").fill("The Dark Knight");
  const darkKnightCard = page
    .locator(".search-card")
    .filter({ hasText: "The Dark Knight" })
    .first();
  await darkKnightCard.waitFor({ timeout: 15_000 });
  await darkKnightCard.getByRole("button", { name: "Details for The Dark Knight" }).click();
  const searchDialog = page.getByRole("dialog");
  await searchDialog.waitFor({ timeout: 10_000 });
  const addDarkKnight = searchDialog.getByRole("button", {
    name: "Add The Dark Knight to Want to watch",
  });
  const addDarkKnightResponse = waitForListWrite(page, "PUT");
  await addDarkKnight.click();
  await addDarkKnightResponse;
  await searchDialog
    .getByRole("button", { name: "The Dark Knight is in Want to watch" })
    .waitFor({ timeout: 10_000 });
  check(
    "search dialog adds The Dark Knight to Want to watch",
    await searchDialog
      .getByRole("button", { name: "The Dark Knight is in Want to watch" })
      .isDisabled(),
  );
  await searchDialog.getByRole("button", { name: "Close", exact: true }).click();
  await searchDialog.waitFor({ state: "detached" });

  await page.goto(`${base}/groups/${group.id}`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /About Interstellar/ }).click();
  const detailDialog = page.getByRole("dialog");
  await detailDialog.waitFor({ timeout: 10_000 });
  check(
    "movie detail sheet shows the My list section",
    await detailDialog.getByRole("heading", { name: "My list" }).isVisible(),
  );
  const addInterstellar = detailDialog.getByRole("button", {
    name: "Add Interstellar to Want to watch",
  });
  const addInterstellarResponse = waitForListWrite(page, "PUT");
  await addInterstellar.click();
  await addInterstellarResponse;
  await detailDialog
    .getByRole("button", { name: "Interstellar is in Want to watch" })
    .waitFor({ timeout: 10_000 });

  await detailDialog.getByRole("button", { name: "Score Interstellar" }).click();
  const detailScoreRange = detailDialog.getByLabel("Score for Interstellar");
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
    .getByRole("button", { name: /Edit score for Interstellar \(9\.0\)/ })
    .waitFor({ timeout: 10_000 });
  check(
    "scoring from the detail sheet moves Interstellar to Watched",
    await detailDialog
      .getByRole("button", { name: /Edit score for Interstellar \(9\.0\)/ })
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
  await runAxe(page, "My list populated");
  await assertNoOverflow(page, "populated My list has no horizontal overflow on desktop");
  await page.screenshot({ path: `${out}/03-list-populated.png`, fullPage: true });

  const wantInceptionCard = wantSection.locator(".personal-card").filter({ hasText: "Inception" });
  const markSeenResponse = waitForListWrite(page, "PUT");
  await wantInceptionCard.getByRole("button", { name: "Mark Inception as seen" }).click();
  await markSeenResponse;
  const seenInceptionCard = seenSection.locator(".personal-card").filter({ hasText: "Inception" });
  await seenInceptionCard.waitFor({ timeout: 10_000 });
  check(
    "marking seen moves Inception to Seen",
    (await wantSection.locator(".list-section-count").innerText()).trim() === "1" &&
      (await seenSection.locator(".list-section-count").innerText()).trim() === "1",
  );

  await seenInceptionCard.getByRole("button", { name: "Score Inception" }).click();
  const seenScoreRange = seenInceptionCard.getByLabel("Score for Inception");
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
  const editScoreRange = watchedInceptionCard.getByLabel("Score for Inception");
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
  await wantSection.locator(".list-empty-hint").waitFor({ timeout: 10_000 });
  check(
    "removing an entry clears it from the section",
    (await wantSection.locator(".list-section-count").innerText()).trim() === "0" &&
      (await wantSection.locator(".list-empty-hint").isVisible()),
  );

  await page.getByLabel("Search titles to add to My list").fill("The Dark Knight");
  const searchResult = page
    .locator(".list-search-item")
    .filter({ hasText: "The Dark Knight" })
    .first();
  await searchResult.waitFor({ timeout: 15_000 });
  const searchAddResponse = waitForListWrite(page, "PUT");
  await searchResult.getByRole("button", { name: "Add The Dark Knight to Want to watch" }).click();
  await searchAddResponse;
  await page
    .locator(".list-search-state")
    .filter({ hasText: "On your list · Want to watch" })
    .waitFor({ timeout: 10_000 });
  await wantSection
    .locator(".personal-card")
    .filter({ hasText: "The Dark Knight" })
    .waitFor({ timeout: 10_000 });
  check(
    "My list search adds a title to Want to watch",
    (await wantSection.locator(".list-section-count").innerText()).trim() === "1",
  );

  await page.reload({ waitUntil: "networkidle" });
  await page.getByRole("heading", { name: "My list", level: 1 }).waitFor({ timeout: 10_000 });
  check(
    "My list state persists after reload",
    (await wantSection.locator(".list-section-count").innerText()).trim() === "1" &&
      (await seenSection.locator(".list-section-count").innerText()).trim() === "1" &&
      (await watchedSection.locator(".list-section-count").innerText()).trim() === "1" &&
      (await watchedSection.locator(".personal-card").innerText()).includes("9.0"),
  );

  await page.setViewportSize({ width: 390, height: 844 });
  await settle(page, 400);
  await page.locator(".bottom-nav").waitFor({ state: "visible" });
  check(
    "mobile bottom nav shows My list as active",
    (await page.locator(".bottom-nav-link.is-active").innerText()).trim() === "My list",
  );
  await assertNoOverflow(page, "populated My list has no horizontal overflow on mobile");
  await assertTargets(page, "mobile My list controls are 44px targets", [
    ".bottom-nav-link",
    ".personal-card-actions .btn",
  ]);
  await runAxe(page, "My list populated mobile");
  await page.screenshot({ path: `${out}/04-list-mobile.png`, fullPage: true });

  const meaningful = unexpectedErrors(errors);
  check("no unexpected console or page errors", meaningful.length === 0, meaningful.join(" | "));
  completed = true;
} finally {
  try {
    deleteGroups(groups.map((group) => group.id));
    deleteUsers([username]);
  } finally {
    await browser.close();
  }
}

console.log(JSON.stringify({ checks, errors, screenshots: out, completed }, null, 2));
if (unexpectedErrors(errors).length) process.exitCode = 1;
