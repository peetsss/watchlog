import {
  apiGroups,
  base,
  createRecorder,
  deleteLobbies,
  launchBrowser,
  login,
  movieIdByTmdbId,
  outputDir,
  resetLobbies,
  setLobbyPool,
  settle,
  unexpectedErrors,
} from "./lib/verify.mjs";

const out = await outputDir("flow");
const browser = await launchBrowser();
const { checks, errors, check, watch } = createRecorder();
const lobbyIds = [];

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
  const seedFilm = alice.getByText(/The Dark Knight|Interstellar/).first();
  await seedFilm.waitFor({ timeout: 10_000 });
  check("home shows the seed club", await seedFilm.isVisible());
  await settle(alice);
  await alice.screenshot({ path: `${out}/01-home.png`, fullPage: true });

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
  check(
    "start dialog lists the seed group",
    (await dialog.locator(".choice-list .choice").count()) === 1,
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

  await dialog.locator(".choice-list .choice").first().click();
  await dialog.getByRole("button", { name: /Start the room/i }).click();
  await alice.waitForURL(/\/lobby\/[0-9a-f-]{36}$/, { timeout: 15_000 });
  const lobbyId = new URL(alice.url()).pathname.split("/").pop();
  lobbyIds.push(lobbyId);
  setLobbyPool(lobbyId, [movieIdByTmdbId(27205), movieIdByTmdbId(157336)]);
  await alice.getByText("The room is filling up.").waitFor();

  const roomUrl = alice.url();
  await alice.goto(`${base}/`, { waitUntil: "networkidle" });
  await alice.getByRole("button", { name: /Start a movie night/i }).click();
  const reopenDialog = alice.getByRole("dialog");
  await reopenDialog.getByRole("button", { name: /Reopen the room/i }).waitFor({ timeout: 10_000 });
  check(
    "existing group room is offered as reopen",
    await reopenDialog.getByRole("button", { name: /Reopen the room/i }).isVisible(),
  );
  await reopenDialog.getByRole("button", { name: /Reopen the room/i }).click();
  await alice.waitForURL(roomUrl, { timeout: 10_000 });
  await alice.getByText("The room is filling up.").waitFor();

  await login(bob, "bob");
  await bob.goto(`${base}/lobby/${lobbyId}`, { waitUntil: "networkidle" });
  await bob.getByText("The room is filling up.").waitFor();
  await settle(alice);
  await alice.screenshot({ path: `${out}/02-waiting.png`, fullPage: true });

  await alice.locator(".room-actions .text-button", { hasText: "I'm in" }).click();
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
  await settle(alice);
  await alice.screenshot({ path: `${out}/04-playing-reveal.png`, fullPage: true });

  await alice.getByRole("button", { name: /Next movie/ }).click();
  await bob
    .locator(".room-stage")
    .getByText("Movie 2 of 2", { exact: true })
    .waitFor({ timeout: 10_000 });
  const secondFilm = bob
    .locator(".reel-copy")
    .getByRole("heading", { name: "Interstellar", exact: true });
  await secondFilm.waitFor({ timeout: 10_000 });
  check("second reel film is Interstellar", await secondFilm.isVisible());
  await alice.locator(".reel-choice", { hasText: "I'm in" }).click();
  await bob.locator(".reel-choice", { hasText: "I'm in" }).click();
  await alice.getByText("Everyone was in.").waitFor({ timeout: 10_000 });
  await bob.getByRole("button", { name: /Finish the reel/ }).click();

  await alice.getByRole("heading", { name: /2 movies. One stage./ }).waitFor({ timeout: 10_000 });
  await bob.getByRole("heading", { name: /2 movies. One stage./ }).waitFor({ timeout: 10_000 });
  await settle(alice);
  await alice.screenshot({ path: `${out}/05-final.png`, fullPage: true });

  await alice.getByRole("button", { name: "Select Inception" }).click();
  await alice.getByRole("button", { name: /Lock in Inception/ }).click();
  await bob.getByRole("button", { name: "Select Inception" }).click();
  await bob.getByRole("button", { name: /Lock in Inception/ }).click();
  await alice.getByText("Everyone has picked. Roll the premiere.").waitFor({ timeout: 10_000 });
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
  await alice.getByText("The room is filling up.").waitFor();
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

  const meaningful = unexpectedErrors(errors);
  check("no unexpected console or page errors", meaningful.length === 0, meaningful.join(" | "));
} finally {
  deleteLobbies(lobbyIds);
  await browser.close();
}

console.log(JSON.stringify({ checks, errors, screenshots: out }, null, 2));
if (unexpectedErrors(errors).length) process.exitCode = 1;
