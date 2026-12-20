import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { mkdir } from "node:fs/promises";
import { createRequire } from "node:module";
import { chromium } from "playwright-core";
import metadataPolicy from "../../src/lib/metadata-policy.json" with { type: "json" };

export const SITE_URL = metadataPolicy.siteUrl;
export const DEFAULT_TITLE = metadataPolicy.defaultTitle;
export const OLD_DEFAULT_DESCRIPTION = metadataPolicy.defaultDescription;

const axeSource = readFileSync(
  createRequire(import.meta.url).resolve("axe-core/axe.min.js"),
  "utf8",
);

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

export const rectsOverlap = (a, b) =>
  Boolean(
    a && b && !(a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top),
  );

export const maxBottom = (rects) =>
  rects.length ? Math.round(Math.max(...rects.map((rect) => rect.bottom))) : 0;

export const minBottomClearance = (width) => (width >= 761 ? 24 : 12);

export async function settle(page, wait = 350) {
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(wait);
}

const targetOf = (page, target) =>
  typeof target === "string" ? page.locator(target).first() : target;

export const visualStyle = (page, target) =>
  targetOf(page, target).evaluate((element) => {
    const readStyle = (pseudo) => {
      const style = getComputedStyle(element, pseudo);
      return {
        animationDuration: style.animationDuration,
        backgroundColor: style.backgroundColor,
        backgroundImage: style.backgroundImage,
        backgroundSize: style.backgroundSize,
        borderColor: style.borderColor,
        borderStyle: style.borderStyle,
        borderWidth: style.borderWidth,
        boxShadow: style.boxShadow,
        color: style.color,
        cursor: style.cursor,
        filter: style.filter,
        opacity: style.opacity,
        outlineColor: style.outlineColor,
        outlineStyle: style.outlineStyle,
        outlineWidth: style.outlineWidth,
        textDecorationColor: style.textDecorationColor,
        textDecorationLine: style.textDecorationLine,
        textDecorationThickness: style.textDecorationThickness,
        textUnderlineOffset: style.textUnderlineOffset,
        transform: style.transform,
        transitionDuration: style.transitionDuration,
      };
    };
    return {
      self: readStyle(null),
      before: readStyle("::before"),
      after: readStyle("::after"),
    };
  });

export const visualStyleSignature = (style) => JSON.stringify(style);

const nonColorKeys = [
  "backgroundImage",
  "backgroundSize",
  "boxShadow",
  "filter",
  "opacity",
  "transform",
  "textDecorationLine",
  "textDecorationThickness",
  "textUnderlineOffset",
];

const staticKeys = [
  "backgroundColor",
  "backgroundImage",
  "backgroundSize",
  "boxShadow",
  "textDecorationLine",
  "textDecorationThickness",
  "textUnderlineOffset",
];

const pickStyle = (style, keys) => Object.fromEntries(keys.map((key) => [key, style[key]]));

export const nonColorHoverSignature = (style) =>
  JSON.stringify({
    self: pickStyle(style.self, nonColorKeys),
    before: pickStyle(style.before, nonColorKeys),
    after: pickStyle(style.after, nonColorKeys),
  });

export const staticHoverSignature = (style) =>
  JSON.stringify({
    self: pickStyle(style.self, staticKeys),
    before: pickStyle(style.before, staticKeys),
    after: pickStyle(style.after, staticKeys),
  });

export const assertHoverChanges = async (page, check, label, selector) => {
  await page.mouse.move(0, 0);
  await page.waitForTimeout(120);
  const before = await visualStyle(page, selector);
  await targetOf(page, selector).hover();
  await page.waitForTimeout(300);
  const after = await visualStyle(page, selector);
  await page.mouse.move(0, 0);
  await page.waitForTimeout(220);
  check(
    `${label} hover changes a non-colour property`,
    nonColorHoverSignature(before) !== nonColorHoverSignature(after),
    `${label}: ${JSON.stringify(before)} -> ${JSON.stringify(after)}`,
  );
};

const maxDurationSeconds = (value) => {
  let max = 0;
  for (const part of String(value).split(",")) {
    const trimmed = part.trim();
    const amount = Number.parseFloat(trimmed);
    if (!Number.isFinite(amount)) continue;
    const seconds = trimmed.endsWith("ms") ? amount / 1000 : amount;
    if (seconds > max) max = seconds;
  }
  return max;
};

export const durationsEffectivelyZero = (style) =>
  ["self", "before", "after"].every(
    (pseudo) =>
      maxDurationSeconds(style[pseudo].transitionDuration) <= 0.001 &&
      maxDurationSeconds(style[pseudo].animationDuration) <= 0.001,
  );

export const assertReducedMotionHover = async (
  page,
  check,
  label,
  selector,
  feedbackSelector = selector,
  childSelectors = [],
) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.mouse.move(0, 0);
  await page.waitForTimeout(120);
  const before = await visualStyle(page, selector);
  const feedbackBefore = await visualStyle(page, feedbackSelector);
  const childrenBefore = await Promise.all(childSelectors.map((child) => visualStyle(page, child)));
  await targetOf(page, selector).hover();
  await page.waitForTimeout(120);
  const after = await visualStyle(page, selector);
  const feedbackAfter = await visualStyle(page, feedbackSelector);
  const childrenAfter = await Promise.all(childSelectors.map((child) => visualStyle(page, child)));
  await page.waitForTimeout(80);
  const settled = await visualStyle(page, selector);
  const settledChildren = await Promise.all(
    childSelectors.map((child) => visualStyle(page, child)),
  );
  await page.mouse.move(0, 0);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.waitForTimeout(100);
  check(
    `${label} hover keeps static feedback under reduced motion`,
    staticHoverSignature(feedbackBefore) !== staticHoverSignature(feedbackAfter),
    `${feedbackSelector}: ${JSON.stringify(feedbackBefore)} -> ${JSON.stringify(feedbackAfter)}`,
  );
  check(
    `${label} hover does not change transform under reduced motion`,
    before.self.transform === after.self.transform &&
      before.before.transform === after.before.transform &&
      before.after.transform === after.after.transform,
    `${selector}: ${JSON.stringify(before)} -> ${JSON.stringify(after)}`,
  );
  if (childSelectors.length) {
    check(
      `${label} children keep their transforms under reduced motion`,
      childSelectors.every((_child, index) => {
        const beforeChild = childrenBefore[index];
        const afterChild = childrenAfter[index];
        const settledChild = settledChildren[index];
        if (!beforeChild || !afterChild || !settledChild) return false;
        return ["self", "before", "after"].every(
          (pseudo) =>
            beforeChild[pseudo].transform === afterChild[pseudo].transform &&
            afterChild[pseudo].transform === settledChild[pseudo].transform,
        );
      }),
      JSON.stringify({ before: childrenBefore, after: childrenAfter, settled: settledChildren }),
    );
  }
  check(
    `${label} hover has effectively zero transition and animation durations under reduced motion`,
    durationsEffectivelyZero(after),
    `${selector}: ${JSON.stringify({
      transition: after.self.transitionDuration,
      animation: after.self.animationDuration,
      beforeTransition: after.before.transitionDuration,
      beforeAnimation: after.before.animationDuration,
      afterTransition: after.after.transitionDuration,
      afterAnimation: after.after.animationDuration,
    })}`,
  );
  check(
    `${label} hover does not move over time under reduced motion`,
    after.self.transform === settled.self.transform &&
      after.before.transform === settled.before.transform &&
      after.after.transform === settled.after.transform,
    `${selector}: ${JSON.stringify(after)} -> ${JSON.stringify(settled)}`,
  );
};

const disabledCueKeys = [
  "backgroundColor",
  "backgroundImage",
  "borderColor",
  "boxShadow",
  "color",
  "filter",
  "opacity",
  "textDecorationLine",
  "textDecorationThickness",
  "textUnderlineOffset",
  "transform",
];

const disabledCueSignature = (style) =>
  JSON.stringify({
    self: pickStyle(style.self, disabledCueKeys),
    before: pickStyle(style.before, disabledCueKeys),
    after: pickStyle(style.after, disabledCueKeys),
  });

export const assertDisabledDistinct = async (
  page,
  check,
  label,
  disabledSelector,
  enabledSelector,
) => {
  await page.mouse.move(0, 0);
  const disabled = disabledCueSignature(await visualStyle(page, disabledSelector));
  const enabled = disabledCueSignature(await visualStyle(page, enabledSelector));
  check(
    `${label} has a visible disabled cue`,
    disabled !== enabled,
    `${label}: disabled ${disabled} enabled ${enabled}`,
  );
};

export const assertDisabledHoverStatic = async (page, check, label, selector) => {
  await page.mouse.move(0, 0);
  await page.waitForTimeout(120);
  const before = await visualStyle(page, selector);
  await targetOf(page, selector).hover();
  await page.waitForTimeout(250);
  const after = await visualStyle(page, selector);
  await page.mouse.move(0, 0);
  check(
    `${label} stays static on hover`,
    JSON.stringify(before) === JSON.stringify(after),
    `${label}: ${JSON.stringify(before)} -> ${JSON.stringify(after)}`,
  );
};

export const runAxe = async (page, check, label) => {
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

export const assertTargets = async (page, check, label, selectors) => {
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

export const assertFocusVisible = async (page, check, label, target) => {
  const locator = targetOf(page, target);
  await locator.waitFor({ timeout: 10_000 });
  const result = await locator.evaluate((element) => {
    element.scrollIntoView({ block: "center", inline: "center" });
    element.focus({ focusVisible: true });
    const style = getComputedStyle(element);
    return {
      active: document.activeElement === element,
      focusVisible: element.matches(":focus-visible"),
      outlineStyle: style.outlineStyle,
      outlineWidth: Number.parseFloat(style.outlineWidth) || 0,
      outlineColor: style.outlineColor,
    };
  });
  check(
    `${label} shows a visible focus outline`,
    result.active &&
      result.focusVisible &&
      result.outlineStyle !== "none" &&
      result.outlineWidth >= 2,
    JSON.stringify(result),
  );
};

export const assertRatingTargets = async (page, check, label, target) => {
  const locator = typeof target === "string" ? page.locator(target) : target;
  await locator.first().waitFor({ timeout: 10_000 });
  const targets = await locator.evaluateAll((elements) =>
    elements.map((element) => {
      const rect = element.getBoundingClientRect();
      return {
        label: element.textContent?.trim() ?? "",
        width: Math.round(rect.width),
        height: Math.round(rect.height),
      };
    }),
  );
  check(
    `${label} rating links are comfortably tappable`,
    targets.length > 0 && targets.every((target) => target.width >= 24 && target.height >= 32),
    JSON.stringify(targets),
  );
};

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

const VERIFY_EMBEDDING_MODEL = "harrier-0.6b:f16";
const VERIFY_EMBEDDING_MODEL_DIGEST = "harrier-0.6b-f16";
const VERIFY_EMBEDDING_SOURCE_DIGEST = "verify-personal-list";
const EMBEDDING_DIMENSIONS = 1024;

/** Seed one verify-only embedding; values fill components from index 0 and the rest stay zero. */
export function seedMovieEmbedding(movieId, values = [1]) {
  if (!Number.isInteger(movieId) || movieId <= 0) {
    throw new TypeError(`movieId must be a positive integer, got ${movieId}`);
  }
  if (!Array.isArray(values) || values.length === 0 || values.length > EMBEDDING_DIMENSIONS) {
    throw new TypeError(`values must contain 1 to ${EMBEDDING_DIMENSIONS} numbers`);
  }
  const vector = Array.from({ length: EMBEDDING_DIMENSIONS }, (_, index) => {
    const value = values[index] ?? 0;
    if (typeof value !== "number" || !Number.isFinite(value)) {
      throw new TypeError(`Embedding value at index ${index} must be a finite number`);
    }
    return value;
  });
  databaseSql(
    `INSERT INTO movie_embeddings (movie_id, model, model_digest, dimensions, source_digest, embedding)
     VALUES (${movieId}, '${VERIFY_EMBEDDING_MODEL}', '${VERIFY_EMBEDDING_MODEL_DIGEST}', ${EMBEDDING_DIMENSIONS}, '${VERIFY_EMBEDDING_SOURCE_DIGEST}', '[${vector.join(",")}]'::vector)
     ON CONFLICT (movie_id, model, model_digest) DO UPDATE SET
       dimensions = EXCLUDED.dimensions,
       source_digest = EXCLUDED.source_digest,
       embedding = EXCLUDED.embedding,
       updated_at = now()`,
  );
}

/** Remove every embedding seeded by seedMovieEmbedding; call from a finally block. */
export function deleteVerifyMovieEmbeddings() {
  databaseSql(
    `DELETE FROM movie_embeddings WHERE source_digest='${VERIFY_EMBEDDING_SOURCE_DIGEST}'`,
  );
}

export function setLobbyPool(lobbyId, movieIds) {
  if (!movieIds.length) throw new Error("setLobbyPool needs at least one movie id");
  databaseSql(`UPDATE lobbies SET pool='[${movieIds.join(",")}]'::jsonb WHERE id='${lobbyId}'`);
}

export function lobbyPool(lobbyId) {
  const raw = databaseSql(`SELECT pool FROM lobbies WHERE id='${lobbyId}'`);
  const pool = JSON.parse(raw || "[]");
  if (!Array.isArray(pool)) throw new TypeError(`Lobby ${lobbyId} pool is not an array`);
  return pool.map(Number);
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
