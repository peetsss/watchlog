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
  hostContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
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

  await hostPage.getByLabel("Add a genre, decade or movie title").fill("Com");
  await hostPage.getByRole("button", { name: "Comedy" }).click();
  await hostPage.getByRole("list", { name: "Your ideas" }).getByText("Comedy").waitFor();

  await guestPage.getByLabel("Add a genre, decade or movie title").fill("Inception");
  await guestPage.getByLabel("Add a genre, decade or movie title").press("Enter");
  await guestPage.getByRole("list", { name: "Your ideas" }).getByText("Inception").waitFor();

  await hostPage
    .locator(".idea-cloud .idea-word")
    .filter({ hasText: "Inception" })
    .waitFor({ timeout: 10_000 });
  check(
    "the cloud updates live for the other participant",
    (await hostPage.locator(".idea-cloud .idea-word").count()) === 2,
  );
  check(
    "the host sees the room idea count",
    (await hostPage.getByText("2 ideas are in the cloud.").count()) === 1,
  );

  await runAxe(hostPage, "the idea waiting room");

  await hostPage.setViewportSize({ width: 390, height: 844 });
  await settle(hostPage);
  const mobile = await hostPage.evaluate(() => {
    const panel = document.querySelector(".idea-panel");
    const players = document.querySelector(".players-panel");
    const rail = document.querySelector(".players-rail");
    const actionbar = document.querySelector(".room-actionbar");
    const invite = document.querySelector(".players-rail-invite .btn");
    const panelRect = panel?.getBoundingClientRect();
    const railRect = rail?.getBoundingClientRect();
    return {
      panelVisible: Boolean(panelRect && panelRect.width > 0 && panelRect.height > 0),
      playersDisplay: players ? getComputedStyle(players).display : "",
      actionbarPosition: actionbar ? getComputedStyle(actionbar).position : "",
      inviteVisible: Boolean(invite?.getBoundingClientRect().width),
      panelTop: panelRect?.top ?? 0,
      railTop: railRect?.top ?? 0,
    };
  });
  check("the idea panel is visible on a phone", mobile.panelVisible, JSON.stringify(mobile));
  check(
    "the player panel collapses on a phone",
    mobile.playersDisplay === "none",
    JSON.stringify(mobile),
  );
  check(
    "the action bar stays fixed on a phone",
    mobile.actionbarPosition === "fixed",
    JSON.stringify(mobile),
  );
  check("the invite link stays reachable on a phone", mobile.inviteVisible, JSON.stringify(mobile));
  check(
    "the cloud is the first content on a phone",
    mobile.panelVisible && mobile.railTop > mobile.panelTop,
    JSON.stringify(mobile),
  );
  await hostPage.setViewportSize({ width: 1440, height: 1000 });

  await guestPage.getByRole("button", { name: "I'm in" }).click();
  await guestPage
    .getByText(/You're in\./)
    .first()
    .waitFor({ timeout: 10_000 });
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
