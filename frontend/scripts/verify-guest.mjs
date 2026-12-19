import {
  assertHoverChanges,
  base,
  createRecorder,
  deleteLobbies,
  deleteUsers,
  launchBrowser,
  movieIdByTmdbId,
  outputDir,
  setLobbyPool,
  settle,
  unexpectedErrors,
} from "./lib/verify.mjs";

const out = await outputDir("guest");
const browser = await launchBrowser();
const { checks, errors, check, watch } = createRecorder();
const username = `verify_guest_${Date.now()}`;
const email = `${username}@example.com`;
const lobbyIds = [];

try {
  const hostContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const host = await hostContext.newPage();
  watch(host, "guest host");
  const joinerContext = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const joiner = await joinerContext.newPage();
  watch(joiner, "guest joiner");

  await host.goto(`${base}/start`, { waitUntil: "networkidle" });
  await host.getByLabel("Display name", { exact: true }).fill("Riley");
  await host.getByRole("button", { name: /Open a room/i }).click();
  await host.waitForURL(/\/lobby\/[0-9a-f-]{36}$/, { timeout: 15_000 });
  const lobbyId = new URL(host.url()).pathname.split("/").pop();
  lobbyIds.push(lobbyId);
  await host.getByText("What should we watch?").waitFor();
  check("guest can open an open room", true);
  check(
    "guest sees the save-this-night prompt",
    await host.getByText("Save this night").isVisible(),
  );

  await joiner.goto(`${base}/join/${lobbyId}`, { waitUntil: "networkidle" });
  await joiner.getByLabel("Your display name", { exact: true }).waitFor({ timeout: 10_000 });
  await assertHoverChanges(joiner, check, "join Not tonight", ".join-actions .text-button");
  await joiner.getByLabel("Your display name", { exact: true }).fill("Alex");
  await joiner.getByRole("button", { name: /Join as guest/i }).click();
  await joiner.waitForURL(new RegExp(`/lobby/${lobbyId}$`), { timeout: 15_000 });
  await host.getByText("0 of 2 ready").first().waitFor({ timeout: 15_000 });
  check("second guest can join with a name only", true);

  await joiner.goto(`${base}/`, { waitUntil: "networkidle" });
  await joiner.getByRole("heading", { name: /The lobby is open/i }).waitFor({ timeout: 10_000 });
  check("guest home shows the landing page", new URL(joiner.url()).pathname === "/");
  await joiner.goto(`${base}/lobby/${lobbyId}`, { waitUntil: "networkidle" });
  await joiner.getByText("What should we watch?").waitFor({ timeout: 10_000 });
  check("guest can return to the room", new URL(joiner.url()).pathname === `/lobby/${lobbyId}`);

  await host.getByRole("button", { name: /you, waiting/ }).click();
  await joiner.getByRole("button", { name: "I'm in", exact: true }).click();
  await host.getByText("2 of 2 ready").first().waitFor({ timeout: 15_000 });
  check("both guests can ready up", true);
  await settle(host);
  await host.screenshot({ path: `${out}/01-guest-waiting.png`, fullPage: true });

  await host.getByText("Save this night").click();
  await host.waitForURL(/\/auth\?next=/, { timeout: 10_000 });
  await host.getByRole("tab", { name: "Create account" }).click();
  await host.getByLabel("Username", { exact: true }).fill(username);
  await host.getByLabel("Email", { exact: true }).fill(email);
  await host.getByLabel("Password", { exact: true }).fill("testpass123");
  await host.getByLabel("Confirm password").fill("testpass123");
  await host.getByRole("button", { name: "Create account", exact: true }).last().click();
  await host.waitForURL(new RegExp(`/lobby/${lobbyId}$`), { timeout: 15_000 });
  await host
    .getByText("Save this night")
    .waitFor({ state: "detached" })
    .catch(() => {});
  check("guest claim keeps the same room", true);
  check("claim removes the guest prompt", (await host.getByText("Save this night").count()) === 0);
  await host
    .getByRole("button", { name: /Start the night|Start with/i })
    .waitFor({ timeout: 15_000 });
  check("claim keeps the host", true);
  await host
    .locator(".person-pill", { hasText: "You" })
    .getByText(username)
    .waitFor({ timeout: 15_000 });
  check("claim keeps the account name in the room", true);

  await settle(joiner);
  await joiner.screenshot({ path: `${out}/02-guest-claimed.png`, fullPage: true });

  setLobbyPool(lobbyId, [movieIdByTmdbId(27205)]);
  await host.getByRole("button", { name: /Start with|Start the night/i }).click();
  await joiner.getByRole("heading", { name: "The reel." }).waitFor({ timeout: 10_000 });
  for (const size of [
    { width: 375, height: 667 },
    { width: 667, height: 375 },
  ]) {
    await joiner.setViewportSize(size);
    await settle(joiner);
    const guestReel = await joiner.evaluate(() => {
      const choices = document.querySelector(".reel-choices");
      const panel = document.querySelector(".reel-panel");
      const poster = document.querySelector(".reel-poster");
      const posterRect = poster?.getBoundingClientRect();
      const guestBar = document.querySelector(".room-guest-bar");
      const barRect = guestBar?.getBoundingClientRect();
      const shell = document.querySelector(".lobby-shell");
      return {
        choicesBottom: Math.round(
          choices?.getBoundingClientRect().bottom ?? Number.POSITIVE_INFINITY,
        ),
        panelBottom: Math.round(panel?.getBoundingClientRect().bottom ?? Number.POSITIVE_INFINITY),
        posterWidth: Math.round(posterRect?.width ?? 0),
        posterHeight: Math.round(posterRect?.height ?? 0),
        guestBarWidth: Math.round(barRect?.width ?? 0),
        guestBarHeight: Math.round(barRect?.height ?? 0),
        guestBarTop: Math.round(barRect?.top ?? -1),
        viewport: innerHeight,
        scrollY: window.scrollY,
        shellScroll: shell?.scrollTop ?? 0,
        shellClientHeight: shell?.clientHeight ?? 0,
        shellScrollHeight: shell?.scrollHeight ?? 0,
      };
    });
    const label = `${size.width}x${size.height}`;
    check(
      `${label} guest reel keeps the poster, vote controls and a measured guest bar in view`,
      guestReel.posterWidth >= 24 &&
        guestReel.posterHeight >= 36 &&
        guestReel.guestBarWidth >= 100 &&
        guestReel.guestBarHeight >= 24 &&
        guestReel.guestBarTop >= 0 &&
        guestReel.choicesBottom <= guestReel.viewport + 1 &&
        guestReel.panelBottom <= guestReel.viewport + 1 &&
        guestReel.scrollY === 0 &&
        guestReel.shellScroll === 0 &&
        guestReel.shellScrollHeight <= guestReel.shellClientHeight + 1,
      JSON.stringify(guestReel),
    );
  }
  await settle(joiner);
  await joiner.setViewportSize({ width: 375, height: 667 });
  await joiner.screenshot({ path: `${out}/03-guest-playing.png`, fullPage: true });

  const meaningful = unexpectedErrors(errors);
  check("no unexpected console or page errors", meaningful.length === 0, meaningful.join(" | "));
} finally {
  deleteLobbies(lobbyIds);
  deleteUsers([username]);
  await browser.close();
}

console.log(JSON.stringify({ checks, errors, screenshots: out }, null, 2));
if (unexpectedErrors(errors).length) process.exitCode = 1;
