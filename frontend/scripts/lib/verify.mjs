import { execFileSync } from "node:child_process";
import { mkdir } from "node:fs/promises";
import { chromium } from "playwright-core";

export const base = process.env.WATCHLOG_URL ?? "http://localhost:5173";
const outRoot = process.env.WATCHLOG_OUT ?? "/tmp/watchlog-verify";
const passwords = {
  alice: "correct horse",
  bob: "correct horse",
  carol: "correct horse",
};

export async function outputDir(name) {
  const dir = `${outRoot}/${name}`;
  await mkdir(dir, { recursive: true });
  return dir;
}

export async function launchBrowser() {
  return chromium.launch({
    executablePath: process.env.CHROME_PATH ?? "/usr/bin/google-chrome",
    headless: true,
  });
}

export function createRecorder() {
  const checks = [];
  const errors = [];

  function check(name, condition, detail = "") {
    checks.push({ name, ok: Boolean(condition), detail });
    if (!condition) throw new Error(`FAILED: ${name} ${detail}`);
  }

  function watch(page, label) {
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(`${label} console: ${message.text()}`);
    });
    page.on("pageerror", (error) => errors.push(`${label} pageerror: ${error.message}`));
  }

  return { checks, errors, check, watch };
}

export function unexpectedErrors(errors, ignore = []) {
  return errors.filter(
    (error) =>
      !error.includes("401 (Unauthorized)") &&
      !error.includes("403 (Forbidden)") &&
      !error.includes("WebSocket is closed before the connection is established") &&
      !ignore.some((entry) => error.includes(entry)),
  );
}

export async function settle(page, wait = 350) {
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(wait);
}

export async function login(page, username = "alice", password = passwords[username]) {
  await page.goto(`${base}/auth`, { waitUntil: "networkidle" });
  await page.getByLabel(/^Username( or email)?$/).fill(username);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL(`${base}/`, { timeout: 10_000 });
}

export async function register(page, username, password = "testpass123") {
  await page.goto(`${base}/auth`, { waitUntil: "networkidle" });
  await page.getByRole("tab", { name: "Create account" }).click();
  await page.getByLabel("Username", { exact: true }).fill(username);
  await page.getByLabel("Email", { exact: true }).fill(`${username}@example.com`);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm password").fill(password);
  await page.getByRole("button", { name: "Create account", exact: true }).last().click();
  await page.waitForURL(`${base}/`, { timeout: 10_000 });
  markUserVerified(username);
}

export function markUserVerified(username) {
  if (!username) return;
  databaseSql(`UPDATE users SET email_verified_at=now() WHERE username='${username}'`);
}

export async function csrfHeaders(context) {
  const cookie = (await context.cookies(base)).find((entry) => entry.name === "wl_csrf");
  if (!cookie) throw new Error("No CSRF cookie in the browser context");
  return { "X-CSRF-Token": cookie.value, Origin: base };
}

export async function apiGroups(context) {
  const response = await context.request.get(`${base}/api/groups`);
  if (!response.ok()) throw new Error(`GET /api/groups: ${response.status()}`);
  return (await response.json()).groups;
}

export async function apiGroupWatchlist(context, groupId) {
  const response = await context.request.get(`${base}/api/groups/${groupId}/watchlist`);
  if (!response.ok()) {
    throw new Error(`GET /api/groups/${groupId}/watchlist: ${response.status()}`);
  }
  return (await response.json()).films;
}

export async function createGroupFromApi(context, name) {
  const response = await context.request.post(`${base}/api/groups`, {
    headers: await csrfHeaders(context),
    data: { name },
  });
  if (!response.ok()) {
    throw new Error(`POST /api/groups: ${response.status()} ${await response.text()}`);
  }
  return response.json();
}

export async function addFilmFromApi(context, groupId, tmdbId) {
  const response = await context.request.post(`${base}/api/groups/${groupId}/films`, {
    headers: await csrfHeaders(context),
    data: { tmdb_id: tmdbId, media_type: "movie" },
  });
  if (!response.ok()) {
    throw new Error(
      `POST /api/groups/${groupId}/films: ${response.status()} ${await response.text()}`,
    );
  }
  return response.json();
}

export async function startGroupNight(page) {
  await page.goto(`${base}/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /Start a movie night/i }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: /Start a night/i })
    .click();
  await page.waitForURL(/\/lobby\/[0-9a-f-]{36}$/, { timeout: 15_000 });
  return new URL(page.url()).pathname.split("/").pop();
}

export async function startOpenNight(page) {
  await page.goto(`${base}/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /Start a movie night/i }).click();
  const dialog = page.getByRole("dialog");
  await dialog.locator(".choice-open").click();
  await dialog.getByRole("button", { name: /Start a night/i }).click();
  await page.waitForURL(/\/lobby\/[0-9a-f-]{36}$/, { timeout: 15_000 });
  return new URL(page.url()).pathname.split("/").pop();
}

function databaseSql(sql) {
  const host = new URL(base).hostname;
  const local = new Set(["localhost", "127.0.0.1", "::1"]);
  if (!local.has(host) && process.env.WATCHLOG_ALLOW_REMOTE_VERIFY !== "1") {
    throw new Error(
      `Refusing to mutate the database behind ${base}; set WATCHLOG_ALLOW_REMOTE_VERIFY=1 to override`,
    );
  }
  return execFileSync(
    "docker",
    [
      "compose",
      "-f",
      "docker-compose.dev.yml",
      "exec",
      "-T",
      "database",
      "sh",
      "-c",
      `psql -U "$POSTGRES_USER" -d watchlog_v2 -v ON_ERROR_STOP=1 -tA -c "${sql}"`,
    ],
    { cwd: "..", stdio: "pipe", encoding: "utf8" },
  ).trim();
}

export function movieIdByTmdbId(tmdbId) {
  if (!Number.isInteger(tmdbId)) throw new TypeError(`tmdbId must be an integer, got ${tmdbId}`);
  const id = Number(
    databaseSql(`SELECT id FROM movies WHERE tmdb_id=${tmdbId} AND media_type='movie'`),
  );
  if (!Number.isSafeInteger(id) || id <= 0) {
    throw new Error(`No movie for tmdb_id ${tmdbId}; run \`just seed\` first`);
  }
  return id;
}

export function setLobbyPool(lobbyId, movieIds) {
  if (!movieIds.length) throw new Error("setLobbyPool needs at least one movie id");
  databaseSql(`UPDATE lobbies SET pool='[${movieIds.join(",")}]'::jsonb WHERE id='${lobbyId}'`);
}

export function removeGroupFilm(groupId, movieId) {
  if (!Number.isInteger(movieId)) throw new TypeError(`movieId must be an integer, got ${movieId}`);
  databaseSql(`DELETE FROM group_movies WHERE group_id='${groupId}' AND movie_id=${movieId}`);
}

export function seedWatchProviders(movieId, region = "PL") {
  if (!Number.isInteger(movieId)) throw new TypeError(`movieId must be an integer, got ${movieId}`);
  const tmdbId = Number(databaseSql(`SELECT tmdb_id FROM movies WHERE id=${movieId}`));
  if (!Number.isSafeInteger(tmdbId) || tmdbId <= 0) {
    throw new Error(`No TMDB id for movie ${movieId}`);
  }
  const tmdbLink = `https://www.themoviedb.org/movie/${tmdbId}/watch?locale=${region}`;
  databaseSql(`DELETE FROM movie_watch_providers WHERE movie_id=${movieId} AND region='${region}'`);
  databaseSql(`DELETE FROM movie_watch_regions WHERE movie_id=${movieId} AND region='${region}'`);
  databaseSql(
    `INSERT INTO movie_watch_regions (movie_id, region, tmdb_link, fetched_at, offer_count) VALUES (${movieId}, '${region}', '${tmdbLink}', now(), 1)`,
  );
  databaseSql(
    `INSERT INTO movie_watch_providers (movie_id, region, offer_type, provider_id, provider_name, logo_path, display_priority) VALUES (${movieId}, '${region}', 'flatrate', 8, 'Netflix', '/netflix.jpg', 1)`,
  );
}

export function deleteWatchProviders(movieId, region = "PL") {
  if (!Number.isInteger(movieId)) throw new TypeError(`movieId must be an integer, got ${movieId}`);
  databaseSql(`DELETE FROM movie_watch_providers WHERE movie_id=${movieId} AND region='${region}'`);
  databaseSql(`DELETE FROM movie_watch_regions WHERE movie_id=${movieId} AND region='${region}'`);
}

export function deleteLobbies(lobbyIds) {
  const ids = lobbyIds.filter(Boolean);
  if (!ids.length) return;
  databaseSql(`DELETE FROM lobbies WHERE id IN (${ids.map((id) => `'${id}'`).join(",")})`);
}

export function deleteGroups(groupIds) {
  const ids = groupIds.filter(Boolean);
  if (!ids.length) return;
  databaseSql(`DELETE FROM groups WHERE id IN (${ids.map((id) => `'${id}'`).join(",")})`);
}

export function deleteUsers(usernames) {
  const names = usernames.filter(Boolean);
  if (!names.length) return;
  databaseSql(
    `DELETE FROM users WHERE username IN (${names.map((name) => `'${name}'`).join(",")})`,
  );
}

export function resetLobbies() {
  // Keep developer lobbies outside the demo fixtures.
  databaseSql(`
    DELETE FROM lobbies
    WHERE group_id IN (SELECT id FROM groups WHERE name = 'Friday Film Club')
       OR host_participant_id IN (
         SELECT participants.id
         FROM lobby_participants AS participants
         JOIN users ON users.id = participants.user_id
         WHERE users.username IN ('alice', 'bob', 'carol')
       )
  `);
}
