import {
  base,
  createGroupFromApi,
  createRecorder,
  csrfHeaders,
  DEFAULT_TITLE,
  deleteGroups,
  deleteLobbies,
  launchBrowser,
  login,
  OLD_DEFAULT_DESCRIPTION,
  outputDir,
  SITE_URL,
  settle,
  startGroupNight,
  startOpenNight,
  unexpectedErrors,
} from "./lib/verify.mjs";

const out = await outputDir("meta");
const browser = await launchBrowser();
const { checks, errors, check, watch } = createRecorder();
const createdGroups = [];
const lobbyIds = [];
const descriptions = new Map();

function rememberDescription(label, description) {
  check(
    `${label} has a route-specific description`,
    Boolean(description) && description !== OLD_DEFAULT_DESCRIPTION,
    String(description),
  );
  const duplicate = descriptions.get(description);
  check(
    `${label} has a unique description`,
    !duplicate,
    duplicate ? `${description} also used by ${duplicate}` : String(description),
  );
  descriptions.set(description, label);
}

async function readMetadata(page) {
  return page.evaluate(() => {
    const meta = (selector) =>
      document.head.querySelector(selector)?.getAttribute("content") ?? null;
    return {
      title: document.title,
      description: meta('meta[name="description"]'),
      robots: meta('meta[name="robots"]'),
      canonical: document.head.querySelector('link[rel="canonical"]')?.getAttribute("href") ?? null,
      ogTitle: meta('meta[property="og:title"]'),
      ogDescription: meta('meta[property="og:description"]'),
      ogUrl: meta('meta[property="og:url"]'),
      twitterTitle: meta('meta[name="twitter:title"]'),
      twitterDescription: meta('meta[name="twitter:description"]'),
    };
  });
}

async function assertSocialMetadata(label, metadata) {
  check(
    `${label} updates OG and Twitter metadata`,
    metadata.ogTitle === metadata.title &&
      metadata.ogDescription === metadata.description &&
      metadata.twitterTitle === metadata.title &&
      metadata.twitterDescription === metadata.description,
    JSON.stringify(metadata),
  );
}

async function assertIndexable(page, label, path, expectedTitle, extraCheck) {
  const metadata = await readMetadata(page);
  check(`${label} title`, metadata.title === expectedTitle, `${metadata.title}`);
  check(`${label} has no noindex`, metadata.robots === null, String(metadata.robots));
  check(
    `${label} canonical`,
    metadata.canonical === `${SITE_URL}${path}`,
    String(metadata.canonical),
  );
  check(`${label} og:url`, metadata.ogUrl === `${SITE_URL}${path}`, String(metadata.ogUrl));
  await assertSocialMetadata(label, metadata);
  rememberDescription(label, metadata.description);
  if (extraCheck) extraCheck(metadata);
  return metadata;
}

async function assertNoindex(page, label, expectedTitle, extraCheck) {
  const metadata = await readMetadata(page);
  check(`${label} title`, metadata.title === expectedTitle, `${metadata.title}`);
  check(`${label} is noindex`, metadata.robots === "noindex", String(metadata.robots));
  check(`${label} drops canonical`, metadata.canonical === null, String(metadata.canonical));
  check(`${label} drops og:url`, metadata.ogUrl === null, String(metadata.ogUrl));
  await assertSocialMetadata(label, metadata);
  rememberDescription(label, metadata.description);
  if (extraCheck) extraCheck(metadata);
  return metadata;
}

try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const page = await context.newPage();
  watch(page, "meta");

  const publicRoutes = [
    { path: "/", title: DEFAULT_TITLE },
    { path: "/auth", title: "Sign in · watchlog" },
    { path: "/start", title: "Start a movie night · watchlog" },
    { path: "/about", title: "About & credits · watchlog" },
    { path: "/privacy", title: "Privacy · watchlog" },
    { path: "/terms", title: "Terms · watchlog" },
  ];
  for (const route of publicRoutes) {
    await page.goto(`${base}${route.path}`, { waitUntil: "networkidle" });
    await page.waitForFunction((title) => document.title === title, route.title, {
      timeout: 10_000,
    });
    await settle(page);
    await assertIndexable(page, `public ${route.path}`, route.path, route.title);
  }

  const notFoundResponse = await page.goto(`${base}/not-a-page`, { waitUntil: "networkidle" });
  check(
    "unknown path returns HTTP 404 in the browser",
    notFoundResponse?.status() === 404,
    String(notFoundResponse?.status()),
  );
  await page.getByText("This page isn't in the log.").waitFor();
  await settle(page);
  await assertNoindex(page, "not found", "Page not found · watchlog");

  for (const path of ["//about", "//lobby/abc"]) {
    const response = await page.goto(`${base}${path}`, { waitUntil: "networkidle" });
    check(
      `double-leading-slash path ${path} returns HTTP 404 in the browser`,
      response?.status() === 404,
      String(response?.status()),
    );
    await page.getByText("This page isn't in the log.").waitFor();
  }

  await page.getByRole("link", { name: "Back home" }).click();
  await page.waitForURL(`${base}/`, { timeout: 10_000 });
  await page.getByRole("heading", { name: /The lobby is open/i }).waitFor({ timeout: 10_000 });
  await settle(page);
  const cleaned = await readMetadata(page);
  check(
    "client navigation from noindex removes stale robots and restores canonical",
    cleaned.robots === null &&
      cleaned.canonical === `${SITE_URL}/` &&
      cleaned.ogUrl === `${SITE_URL}/` &&
      cleaned.title === DEFAULT_TITLE,
    JSON.stringify(cleaned),
  );

  const utilityRoutes = [
    { path: "/verify-email", title: "Confirm email · watchlog" },
    { path: "/forgot-password", title: "Reset password · watchlog" },
    { path: "/reset-password", title: "Choose a new password · watchlog" },
  ];
  for (const route of utilityRoutes) {
    await page.goto(`${base}${route.path}`, { waitUntil: "networkidle" });
    await page.waitForFunction((title) => document.title === title, route.title, {
      timeout: 10_000,
    });
    await settle(page);
    await assertNoindex(page, `utility ${route.path}`, route.title);
  }

  await login(page, "alice");
  await settle(page);
  await assertIndexable(page, "home", "/", "Home · watchlog");

  await page.goto(`${base}/groups`, { waitUntil: "networkidle" });
  await settle(page);
  await assertIndexable(page, "groups", "/groups", "Groups · watchlog");

  await page.goto(`${base}/search`, { waitUntil: "networkidle" });
  await settle(page);
  await assertIndexable(page, "search", "/search", "Search · watchlog");

  await page.goto(`${base}/list`, { waitUntil: "networkidle" });
  await settle(page);
  await assertNoindex(page, "list", "My list · watchlog");

  await page.goto(`${base}/account`, { waitUntil: "networkidle" });
  await settle(page);
  await assertNoindex(page, "account", "Account · watchlog");

  const group = await createGroupFromApi(context, `Metadata Crew ${Date.now()}`);
  createdGroups.push(group);
  await page.goto(`${base}/groups/${group.id}`, { waitUntil: "networkidle" });
  await page.waitForFunction((name) => document.title === `${name} · watchlog`, group.name, {
    timeout: 10_000,
  });
  await settle(page);
  await assertIndexable(
    page,
    "group",
    `/groups/${group.id}`,
    `${group.name} · watchlog`,
    (metadata) => {
      check(
        "group description includes the loaded group name",
        metadata.description?.includes(group.name),
        String(metadata.description),
      );
    },
  );

  const inviteResponse = await context.request.post(`${base}/api/groups/${group.id}/invite`, {
    headers: await csrfHeaders(context),
  });
  check("group invite link is available", inviteResponse.ok(), String(inviteResponse.status()));
  const invitePath = new URL((await inviteResponse.json()).invite_link).pathname;
  await page.goto(`${base}${invitePath}`, { waitUntil: "networkidle" });
  await page.waitForFunction((name) => document.title === `Join ${name} · watchlog`, group.name, {
    timeout: 10_000,
  });
  await settle(page);
  await assertNoindex(page, "group join", `Join ${group.name} · watchlog`, (metadata) => {
    check(
      "group join keeps its invite description",
      metadata.description?.includes("watchlog group"),
      String(metadata.description),
    );
  });

  const groupLobbyId = await startGroupNight(page);
  lobbyIds.push(groupLobbyId);
  await page.getByText("What should we watch?").waitFor({ timeout: 10_000 });
  await page.waitForFunction(() => /^Waiting room · .+ · watchlog$/.test(document.title), null, {
    timeout: 10_000,
  });
  await settle(page);
  const lobbyTitle = await page.title();
  const lobbyRoom = lobbyTitle.replace(/^Waiting room · /, "").replace(/ · watchlog$/, "");
  check(
    "group lobby title includes the stage and loaded group",
    lobbyRoom.length > 0 && lobbyRoom !== "Open room",
    lobbyTitle,
  );
  await assertNoindex(page, "group lobby", lobbyTitle, (metadata) => {
    check(
      "lobby description includes the stage and group",
      /waiting room/i.test(metadata.description ?? "") &&
        (metadata.description ?? "").includes(lobbyRoom),
      String(metadata.description),
    );
  });
  await page.locator(".room-exit").click();
  await page.waitForURL(`${base}/`, { timeout: 10_000 });

  const openLobbyId = await startOpenNight(page);
  lobbyIds.push(openLobbyId);
  await page.goto(`${base}/join/${openLobbyId}`, { waitUntil: "networkidle" });
  await page.waitForFunction(() => document.title === "Join Alice's movie night · watchlog", {
    timeout: 10_000,
  });
  await settle(page);
  await assertNoindex(page, "lobby join", "Join Alice's movie night · watchlog");

  const meaningful = unexpectedErrors(errors, ["404 (Not Found)"]);
  check("no unexpected console or page errors", meaningful.length === 0, meaningful.join(" | "));
} finally {
  deleteLobbies(lobbyIds);
  deleteGroups(createdGroups.map((group) => group.id));
  await browser.close();
}

console.log(JSON.stringify({ checks, errors, screenshots: out }, null, 2));
if (unexpectedErrors(errors, ["404 (Not Found)"]).length) {
  process.exitCode = 1;
}
