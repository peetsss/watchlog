import fs from "node:fs";
import { createRequire } from "node:module";
import {
  base,
  createRecorder,
  csrfHeaders,
  deleteLobbies,
  deleteUsers,
  launchBrowser,
  outputDir,
  register,
  settle,
  startOpenNight,
  unexpectedErrors,
} from "./lib/verify.mjs";

const out = await outputDir("ideas");
const browser = await launchBrowser();
const { checks, errors, check, watch } = createRecorder();
const axeSource = fs.readFileSync(
  createRequire(import.meta.url).resolve("axe-core/axe.min.js"),
  "utf8",
);
const hostName = `verify_ideas_host_${Date.now()}`;
const guestName = `verify_ideas_guest_${Date.now()}`;
const lobbies = [];
let hostContext;
let guestContext;
let completed = false;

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

try {
  hostContext = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
    hasTouch: true,
  });
  guestContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const hostPage = await hostContext.newPage();
  const guestPage = await guestContext.newPage();
  watch(hostPage, "ideas-host");
  watch(guestPage, "ideas-guest");

  await register(hostPage, hostName);
  await register(guestPage, guestName);

  const lobbyId = await startOpenNight(hostPage);
  lobbies.push(lobbyId);
  await hostPage.getByRole("heading", { name: "What should we watch?" }).waitFor();

  const join = await guestContext.request.post(`${base}/api/lobby/${lobbyId}/join/`, {
    headers: await csrfHeaders(guestContext),
  });
  check("the guest joins the open room", join.ok(), `${join.status()}`);
  await guestPage.goto(`${base}/lobby/${lobbyId}`, { waitUntil: "networkidle" });
  await guestPage.getByRole("heading", { name: "What should we watch?" }).waitFor();
  check(
    "the empty-room note and grey legend are shown at the start",
    (await hostPage.locator(".cloud-empty-note").count()) === 1 &&
      (await hostPage.getByText("grey = tap to put forward").count()) === 1,
  );

  const greyGenre = hostPage.locator('.word.is-grey[data-kind="genre"]').first();
  await greyGenre.waitFor({ timeout: 10_000 });
  const greyLabel = (await greyGenre.locator(".word-label").textContent()) ?? "";
  const hostGenre = greyLabel.split(",")[0];
  check("a grey genre word is on offer in the empty-start cloud", hostGenre.length > 0, greyLabel);
  await greyGenre.focus();
  await hostPage.keyboard.press("Enter");
  await hostPage.getByRole("list", { name: "Your ideas" }).getByText(hostGenre).waitFor();

  await guestPage.getByLabel("Movie title or exact year").fill("Incep");
  await guestPage.getByRole("option", { name: /^Inception 2010$/ }).waitFor({ timeout: 10_000 });
  await guestPage.getByRole("option", { name: /^Inception 2010$/ }).click();
  await guestPage.getByRole("list", { name: "Your ideas" }).getByText("Inception").waitFor();

  await hostPage
    .locator(".word:not(.is-grey)")
    .filter({ hasText: "Inception" })
    .waitFor({ timeout: 10_000 });
  const votedCount = await hostPage.evaluate(
    () => document.querySelectorAll(".word:not(.is-grey)").length,
  );
  check("the cloud updates live for the other participant", votedCount === 2, `${votedCount}`);
  const cloudCountText = await hostPage.locator(".cloud-count").textContent();
  check(
    "the host sees the room idea count",
    Boolean(cloudCountText?.includes("2 ideas in the cloud")),
    cloudCountText ?? "",
  );

  const inceptionWord = hostPage.getByRole("button", {
    name: /^Inception\s*×1\s*, movie title, suggested by 1 person\. Tap to adopt\.$/,
  });
  await inceptionWord.focus();
  await hostPage.keyboard.press("Enter");
  await hostPage
    .getByRole("button", { name: /^Inception\s*×2\s*, movie title, suggested by 2 people/ })
    .waitFor({ timeout: 10_000 });
  check("tapping a cloud word adopts it from the other participant", true);

  await runAxe(hostPage, "the idea waiting room");

  await hostPage.setViewportSize({ width: 1440, height: 1000 });
  const desktop = await hostPage.evaluate(() => {
    const dock = document.querySelector(".dock")?.getBoundingClientRect();
    const rects = [...document.querySelectorAll(".word:not(.is-grey)")].map((el) =>
      el.getBoundingClientRect(),
    );
    return {
      dockLeft: dock?.left ?? 0,
      votedRight: rects.length ? Math.max(...rects.map((rect) => rect.right)) : 0,
      votedVisible: rects.length > 0 && rects.every((rect) => rect.width > 0),
    };
  });
  check(
    "on PC the cloud floats beside the dock column",
    desktop.votedVisible && desktop.votedRight <= desktop.dockLeft + 16,
    JSON.stringify(desktop),
  );

  const heldWord = hostPage.locator(".word:not(.is-grey)").first();
  const otherWord = hostPage.locator(".word:not(.is-grey)").nth(1);
  let heldTransform = null;
  let heldStable = false;
  let otherStart = null;
  for (let attempt = 0; attempt < 8 && !heldStable; attempt++) {
    const box = await heldWord.boundingBox();
    if (!box) continue;
    if (attempt === 0) {
      otherStart = await otherWord.evaluate((el) => el.closest(".word-pos")?.style.transform);
    }
    await hostPage.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await hostPage.waitForTimeout(220);
    const current = await heldWord.evaluate((el) => el.closest(".word-pos")?.style.transform);
    if (current && current === heldTransform) heldStable = true;
    heldTransform = current;
  }
  const otherEnd = await otherWord.evaluate((el) => el.closest(".word-pos")?.style.transform);
  await hostPage.mouse.move(10, 10);
  check(
    "hovering a word holds only that word",
    heldStable && otherStart !== null && otherEnd !== otherStart,
    `${heldTransform} / other ${otherStart} -> ${otherEnd}`,
  );

  await hostPage.setViewportSize({ width: 390, height: 844 });
  await settle(hostPage);
  const mobile = await hostPage.evaluate(() => {
    const dock = document.querySelector(".dock");
    const dockRect = dock?.getBoundingClientRect();
    const pills = document.querySelector(".person-pills");
    const pillsRect = pills?.getBoundingClientRect();
    const actionbar = document.querySelector(".room-actionbar");
    const invite = document.querySelector(".invite-pill");
    const votedRects = [...document.querySelectorAll(".word:not(.is-grey)")].map((el) =>
      el.getBoundingClientRect(),
    );
    const grey = document.querySelector(".word.is-grey")?.getBoundingClientRect();
    return {
      dockVisible: Boolean(dockRect && dockRect.width > 0 && dockRect.height > 0),
      dockWithinViewport: Boolean(dockRect && dockRect.bottom <= 844 && dockRect.bottom > 0),
      addVisible: Boolean(dock?.querySelector(".title-row .btn")?.getBoundingClientRect().width),
      pillsVisible: Boolean(pillsRect && pillsRect.height > 0),
      actionbarPosition: actionbar ? getComputedStyle(actionbar).position : "",
      inviteVisible: Boolean(invite?.getBoundingClientRect().width),
      votedInBand: Boolean(
        votedRects.length &&
          votedRects.every((rect) => rect.top > 0 && rect.bottom < (dockRect?.top ?? 844)),
      ),
      greyPresent: Boolean(grey && grey.width > 0),
    };
  });
  check(
    "the dock fits on a phone screen",
    mobile.dockVisible && mobile.dockWithinViewport,
    JSON.stringify(mobile),
  );
  check(
    "the title field and Add button are reachable on a phone",
    mobile.addVisible,
    JSON.stringify(mobile),
  );
  check("the player pills are visible on a phone", mobile.pillsVisible, JSON.stringify(mobile));
  check(
    "the action bar stays fixed on a phone",
    mobile.actionbarPosition === "fixed",
    JSON.stringify(mobile),
  );
  check("the invite link stays reachable on a phone", mobile.inviteVisible, JSON.stringify(mobile));
  check(
    "voted words float in the band above the dock on a phone",
    mobile.votedInBand && mobile.greyPresent,
    JSON.stringify(mobile),
  );

  const inceptionMobile = hostPage.getByRole("button", {
    name: /^Inception\s*×2\s*, movie title, suggested by 2 people/,
  });
  await inceptionMobile.waitFor({ timeout: 10_000 });
  const inceptionBox = await inceptionMobile.boundingBox();
  check(
    "cloud words are touch-sized on a phone",
    Boolean(inceptionBox && inceptionBox.width >= 44 && inceptionBox.height >= 40),
    JSON.stringify(inceptionBox),
  );
  const center = await hostPage.evaluate(() => {
    const el = [...document.querySelectorAll(".word")].find((word) =>
      word.textContent.startsWith("Inception"),
    );
    if (!el) return null;
    const rect = el.getBoundingClientRect();
    for (const fx of [0.5, 0.3, 0.7, 0.15, 0.85]) {
      for (const fy of [0.5, 0.3, 0.7]) {
        const x = rect.x + rect.width * fx;
        const y = rect.y + rect.height * fy;
        const at = document.elementFromPoint(x, y);
        if (at && el.contains(at)) return { x, y };
      }
    }
    return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
  });
  check("a drifting word center is available to tap on a phone", center !== null);
  await hostPage.touchscreen.tap(center.x, center.y);
  await hostPage
    .getByRole("button", {
      name: /^Inception\s*×1\s*, movie title, suggested by 1 person\. Tap to adopt\.$/,
    })
    .waitFor({ timeout: 10_000 });
  check("touchscreen tap on a drifting word toggles it on a phone (first attempt)", true);

  const ideasToggle = hostPage.locator(".ideas-toggle");
  await ideasToggle.waitFor({ timeout: 10_000 });
  check(
    "the ideas expander shows the remaining count on a phone",
    (await ideasToggle.getAttribute("aria-label"))?.includes("1 of 3") ?? false,
  );
  await ideasToggle.click();
  check(
    "the ideas expander opens the panel on a phone",
    (await ideasToggle.getAttribute("aria-expanded")) === "true" &&
      (await hostPage.locator(".dock-panel").isVisible()),
  );
  await ideasToggle.click();
  check(
    "the ideas expander collapses the panel on a phone",
    (await ideasToggle.getAttribute("aria-expanded")) === "false" &&
      !(await hostPage.locator(".dock-panel").isVisible()),
  );

  await hostPage.setViewportSize({ width: 1440, height: 1000 });

  await guestPage.getByRole("button", { name: "I'm in" }).click();
  await guestPage
    .getByText(/You're in\./)
    .first()
    .waitFor({ timeout: 10_000 });
  await hostPage.locator(".person-check").first().waitFor({ timeout: 10_000 });
  check("ready state shows as a pill check for the other participant", true);
  await hostPage.getByRole("button", { name: /Start (the night|with \d+ ready)/ }).click();
  await hostPage.locator(".reel-copy h2").waitFor({ timeout: 15_000 });
  const firstMovie = (await hostPage.locator(".reel-copy h2").innerText()).trim();
  check("the requested title leads the idea deck", firstMovie === "Inception", firstMovie);

  const stateResponse = await hostContext.request.get(`${base}/api/lobby/${lobbyId}/`);
  check("the started room still loads", stateResponse.ok(), `${stateResponse.status()}`);
  const state = (await stateResponse.json()).lobby;
  check("the night is playing", state.status === "playing", state.status);
  const closed = await hostContext.request.put(`${base}/api/lobby/${lobbyId}/ideas/`, {
    headers: await csrfHeaders(hostContext),
    data: { ideas: [] },
  });
  check("idea submission closes after start", closed.status() === 409, `${closed.status()}`);

  const meaningful = unexpectedErrors(errors);
  check("no unexpected console or page errors", meaningful.length === 0, meaningful.join(" | "));
  completed = true;
} finally {
  try {
    deleteLobbies(lobbies);
    if (completed && hostContext) {
      const response = await hostContext.request.get(`${base}/api/lobby/active/`);
      const active = response.ok() ? (await response.json()).active : "unreadable";
      check("cleanup removes the throwaway room", active === null, JSON.stringify(active));
    }
  } finally {
    deleteUsers([hostName, guestName]);
    await browser.close();
  }
}

console.log(JSON.stringify({ checks, errors, screenshots: out }, null, 2));
if (unexpectedErrors(errors).length) process.exitCode = 1;
