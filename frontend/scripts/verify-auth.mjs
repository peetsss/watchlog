import {
  assertHoverChanges,
  assertReducedMotionHover,
  base,
  createRecorder,
  deleteUsers,
  launchBrowser,
  markUserVerified,
  outputDir,
  settle,
  unexpectedErrors,
} from "./lib/verify.mjs";

const out = await outputDir("auth");
const browser = await launchBrowser();
const { checks, errors, check, watch } = createRecorder();
const username = `verify_auth_${Date.now()}`;
const expectedErrors = ["503 (Service Unavailable)"];

try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const page = await context.newPage();
  watch(page, "auth");

  const anchorPage = await context.newPage();
  watch(anchorPage, "landing anchor");
  await anchorPage.goto(`${base}/#the-log`, { waitUntil: "networkidle" });
  await anchorPage.getByRole("heading", { name: /The night ends/i }).waitFor({
    timeout: 10_000,
  });
  await anchorPage.waitForTimeout(500);
  const deepLinkAnchor = await anchorPage.evaluate(() => ({
    hash: window.location.hash,
    sectionTop: Math.round(document.querySelector("#the-log").getBoundingClientRect().top),
    headerHeight: Math.round(document.querySelector(".landing-top").getBoundingClientRect().height),
  }));
  check(
    "deep link lands on the log section",
    deepLinkAnchor.hash === "#the-log" &&
      deepLinkAnchor.sectionTop >= deepLinkAnchor.headerHeight - 1,
    JSON.stringify(deepLinkAnchor),
  );

  await anchorPage.goto(`${base}/`, { waitUntil: "networkidle" });
  await anchorPage.getByRole("link", { name: "The log", exact: true }).click();
  await anchorPage.waitForFunction(() => window.location.hash === "#the-log");
  await anchorPage.waitForTimeout(300);
  const clickedAnchor = await anchorPage.evaluate(() => ({
    sectionTop: Math.round(document.querySelector("#the-log").getBoundingClientRect().top),
    headerHeight: Math.round(document.querySelector(".landing-top").getBoundingClientRect().height),
  }));
  check(
    "section anchor clears the sticky header",
    clickedAnchor.sectionTop >= clickedAnchor.headerHeight - 1,
    JSON.stringify(clickedAnchor),
  );
  await anchorPage.close();

  const assertNoOverflow = async (label) => {
    const result = await page.evaluate(() => {
      const selectors = [
        ".landing-top-inner",
        ".landing-top-actions",
        ".landing-nav",
        ".landing-hero",
        ".landing-title",
        ".landing-actions",
        ".landing-room",
        ".landing-room-panel",
        ".landing-vote",
        ".landing-vote-row",
        ".landing-vote-button",
        ".landing-film",
        ".landing-finalists",
        ".landing-finalist",
        ".landing-pick-foot",
        ".landing-pick-lock",
        ".landing-pick-winner",
        ".landing-winner-copy",
        ".landing-winner-poster",
        ".landing-proof",
        ".landing-proof-grid",
        ".landing-after",
        ".landing-after-grid",
        ".landing-log",
        ".landing-cta",
        ".landing-cta-inner",
        ".landing-foot",
      ];
      const width = document.documentElement.clientWidth;
      const clipped = [];
      for (const selector of selectors) {
        for (const element of document.querySelectorAll(selector)) {
          const rect = element.getBoundingClientRect();
          if (rect.left < -1 || rect.right > width + 1) {
            clipped.push({
              selector,
              kind: "viewport",
              left: Math.round(rect.left),
              right: Math.round(rect.right),
            });
          }
          if (element.scrollWidth > element.clientWidth + 1) {
            clipped.push({
              selector,
              kind: "content",
              clientWidth: element.clientWidth,
              scrollWidth: element.scrollWidth,
            });
          }
        }
      }
      return {
        documentOverflow: document.documentElement.scrollWidth > width,
        clipped,
      };
    });
    check(label, !result.documentOverflow && result.clipped.length === 0, JSON.stringify(result));
  };

  const assertTapTargets = async (label, selectors) => {
    const targets = await page.evaluate((selectors) => {
      return selectors.flatMap((selector) => {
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
      });
    }, selectors);
    check(
      label,
      targets.every(
        (target) => !target.missing && Number(target.width) >= 44 && Number(target.height) >= 44,
      ),
      JSON.stringify(targets),
    );
  };

  await page.goto(`${base}/`, { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: /The lobby is open/i }).waitFor({ timeout: 10_000 });
  check("anonymous home shows the landing page", new URL(page.url()).pathname === "/");
  const startLinks = page.getByRole("link", { name: /Start a movie night/i });
  check("landing page offers both start CTAs", (await startLinks.count()) === 2);
  check(
    "landing start CTAs use the guest flow",
    (await startLinks.first().getAttribute("href")) === "/start",
  );
  await settle(page);
  await page.screenshot({ path: `${out}/01-landing-desktop.png`, fullPage: true });
  await assertReducedMotionHover(
    page,
    check,
    "landing wordmark",
    ".landing-top .wordmark",
    ".landing-top .wordmark",
    [".landing-top .wordmark-icon", ".landing-top .wordmark-text"],
  );

  await page.emulateMedia({ reducedMotion: "reduce" });
  const reducedAnimations = await page.evaluate(() =>
    [".landing-copy", ".landing-room-wrap", ".landing-stage"].map((selector) => ({
      selector,
      animationName: getComputedStyle(document.querySelector(selector)).animationName,
    })),
  );
  check(
    "landing honors reduced motion",
    reducedAnimations.every((entry) => entry.animationName === "none"),
    JSON.stringify(reducedAnimations),
  );
  await page.emulateMedia({ reducedMotion: "no-preference" });

  for (const viewport of [
    { name: "desktop", width: 1440, height: 1000 },
    { name: "landscape-tablet", width: 1024, height: 768 },
    { name: "tablet", width: 834, height: 1000 },
    { name: "mobile", width: 390, height: 844 },
    { name: "narrow", width: 320, height: 800 },
  ]) {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await page.reload({ waitUntil: "networkidle" });
    await page.getByRole("heading", { name: /The lobby is open/i }).waitFor({ timeout: 10_000 });

    await assertNoOverflow(`landing initial layout stays in the viewport at ${viewport.name}`);

    await page.evaluate(() => window.scrollTo(0, 900));
    const stickyTop = await page
      .locator(".landing-top")
      .evaluate((element) => Math.round(element.getBoundingClientRect().top));
    check(`landing header stays sticky at ${viewport.name}`, stickyTop === 0, String(stickyTop));
    await page.evaluate(() => window.scrollTo(0, 1500));
    await page.locator(".landing-top .wordmark").click();
    await page.waitForTimeout(250);
    const wordmarkScroll = await page.evaluate(() => window.scrollY);
    check(
      `landing wordmark returns to the top at ${viewport.name}`,
      wordmarkScroll === 0,
      String(wordmarkScroll),
    );

    if (viewport.name === "mobile" || viewport.name === "narrow") {
      if (viewport.name === "mobile") {
        await settle(page);
        await page.screenshot({ path: `${out}/01-landing-mobile.png`, fullPage: true });
      } else {
        await page.screenshot({ path: `${out}/01-landing-320.png`, fullPage: true });
      }
    }

    if (viewport.name !== "desktop") {
      await assertTapTargets(`landing ready-stage tap targets at ${viewport.name}`, [
        ".landing-top .wordmark",
        ".landing-signin",
        ".landing-top-actions .btn",
        ".landing-actions .btn",
        ".landing-room-tab",
        ".landing-room-primary",
        ".landing-after-link .text-link",
        ".landing-cta-actions .btn",
        ".landing-foot .legal-links-nav > a",
      ]);
    }

    if (viewport.name === "landscape-tablet") {
      await assertTapTargets("landing nav tap targets at landscape tablet", [".landing-nav a"]);
    }

    await page.getByRole("button", { name: "Vote", exact: true }).click();
    await assertNoOverflow(`landing vote stage stays in the viewport at ${viewport.name}`);
    if (viewport.name !== "desktop") {
      await assertTapTargets(`landing vote-stage tap targets at ${viewport.name}`, [
        ".landing-vote-button",
      ]);
    }

    if (viewport.name === "narrow") {
      const voteLayout = await page.evaluate(() => {
        const row = document.querySelector(".landing-vote-row");
        const buttons = [...document.querySelectorAll(".landing-vote-button")];
        return {
          columns: getComputedStyle(row).gridTemplateColumns.split(" ").filter(Boolean).length,
          tops: buttons.map((button) => Math.round(button.getBoundingClientRect().top)),
        };
      });
      check(
        "narrow vote options stack in one column",
        voteLayout.columns === 1 || new Set(voteLayout.tops).size === 3,
        JSON.stringify(voteLayout),
      );
    }

    await page.getByRole("button", { name: "The pick", exact: true }).click();
    await page.getByRole("button", { name: "Select The Grand Budapest Hotel" }).click();
    await assertNoOverflow(`landing pick stage stays in the viewport at ${viewport.name}`);

    if (viewport.name !== "desktop") {
      await assertTapTargets(`landing pick-stage tap targets at ${viewport.name}`, [
        ".landing-finalist",
        ".landing-pick-lock",
      ]);
    }

    await page.getByRole("button", { name: "Lock in The Grand Budapest Hotel" }).click();
    await page.getByRole("button", { name: "Roll the pick" }).click();
    await page.getByRole("button", { name: "Start another night" }).waitFor();
    await assertNoOverflow(`landing winner stage stays in the viewport at ${viewport.name}`);
    if (viewport.name !== "desktop") {
      await assertTapTargets(`landing winner-stage tap targets at ${viewport.name}`, [
        ".landing-winner-reset",
      ]);
    }
  }

  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.reload({ waitUntil: "networkidle" });
  await page.getByRole("heading", { name: /The lobby is open/i }).waitFor({ timeout: 10_000 });
  await assertHoverChanges(page, check, "landing nav link", ".landing-nav a");
  await assertHoverChanges(page, check, "landing sign in", ".landing-signin");
  await assertHoverChanges(
    page,
    check,
    "landing active stage tab",
    '.landing-room-tab[aria-pressed="true"]',
  );
  await assertHoverChanges(
    page,
    check,
    "landing stage tab",
    '.landing-room-tab:not([aria-pressed="true"])',
  );
  await page.getByRole("button", { name: "Vote", exact: true }).click();
  await assertHoverChanges(
    page,
    check,
    "landing vote option",
    '.landing-vote-button[aria-pressed="false"]',
  );
  await page.locator(".landing-vote-button").first().click();
  await assertHoverChanges(
    page,
    check,
    "landing selected vote",
    '.landing-vote-button[aria-pressed="true"]',
  );
  await page.getByRole("button", { name: "The pick", exact: true }).click();
  await assertHoverChanges(
    page,
    check,
    "landing finalist",
    '.landing-finalist[aria-pressed="false"]',
  );
  await page.locator(".landing-finalist").first().click();
  await assertHoverChanges(
    page,
    check,
    "landing selected finalist",
    '.landing-finalist[aria-pressed="true"]',
  );
  await page.getByRole("button", { name: /^Lock in / }).click();
  await page.getByRole("button", { name: "Roll the pick" }).click();
  await page.locator(".landing-winner-reset").waitFor({ timeout: 10_000 });
  await assertHoverChanges(page, check, "landing winner reset", ".landing-winner-reset");

  const malformedResponse = await page.goto(`${base}/lobby/%E0%A4%A`, { waitUntil: "networkidle" });
  await page.waitForURL((url) => url.pathname === "/auth", { timeout: 10_000 });
  await page.getByText(/members' entrance/i).waitFor({ timeout: 10_000 });
  const malformed = await page.evaluate(() => ({
    pathname: window.location.pathname,
    next: new URLSearchParams(window.location.search).get("next"),
    bootShell: Boolean(document.querySelector(".boot-shell")),
    heading: document.querySelector("h1")?.textContent?.trim() ?? "",
  }));
  check(
    "malformed lobby URL routes signed-out visitors to auth without a stuck boot shell",
    malformedResponse?.status() === 200 &&
      malformed.pathname === "/auth" &&
      malformed.next === "/lobby/%E0%A4%A" &&
      !malformed.bootShell &&
      malformed.heading.length > 0,
    JSON.stringify({ status: malformedResponse?.status(), ...malformed }),
  );

  await page.goto(`${base}/start`, { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: /Start a night/i }).waitFor({ timeout: 10_000 });
  await assertHoverChanges(page, check, "guest start sign in link", ".auth-top .text-link");
  await page.goto(`${base}/`, { waitUntil: "networkidle" });
  await page.getByRole("heading", { name: /The lobby is open/i }).waitFor({ timeout: 10_000 });

  await page.getByRole("link", { name: "Sign in", exact: true }).click();
  await page.waitForURL(`${base}/auth`, { timeout: 10_000 });
  await page.getByText(/members' entrance/i).waitFor({ timeout: 10_000 });
  check(
    "auth page has the members entrance",
    await page.getByText(/members' entrance/i).isVisible(),
  );
  await settle(page);
  await page.screenshot({ path: `${out}/01-auth-desktop.png`, fullPage: true });
  await assertHoverChanges(page, check, "auth forgot password", ".auth-forgot .text-link");
  await assertHoverChanges(page, check, "auth show password", ".auth-reveal");
  await assertHoverChanges(page, check, "auth active tab", ".auth-tab.is-active");
  await assertHoverChanges(page, check, "auth inactive tab", ".auth-tab:not(.is-active)");
  await assertHoverChanges(page, check, "auth switch mode", ".auth-switch");
  await assertReducedMotionHover(page, check, "auth switch mode", ".auth-switch");
  await page.getByRole("link", { name: "Forgot password?" }).click();
  await page.waitForURL(`${base}/forgot-password`, { timeout: 10_000 });
  await page.getByRole("heading", { name: /Forgot your password/i }).waitFor({ timeout: 10_000 });
  await assertHoverChanges(page, check, "forgot password back link", ".auth-top .text-link");
  await page.getByRole("link", { name: "Back to sign in" }).click();
  await page.waitForURL(`${base}/auth`, { timeout: 10_000 });
  await page.getByText(/members' entrance/i).waitFor({ timeout: 10_000 });

  await page.getByLabel(/^Username( or email)?$/).fill("alice");
  await page.getByLabel("Password", { exact: true }).fill("wrong password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByText("That login and password don't match.").waitFor({ timeout: 10_000 });
  check("bad credentials show an error", true);

  await page.getByLabel(/^Username( or email)?$/).fill("alice@example.com");
  await page.getByRole("tab", { name: "Create account" }).click();
  check(
    "email identifier moves to the email field",
    (await page.getByLabel("Email", { exact: true }).inputValue()) === "alice@example.com",
  );
  check(
    "username field is left empty",
    (await page.getByLabel("Username", { exact: true }).inputValue()) === "",
  );
  await page.getByRole("tab", { name: "Sign in" }).click();
  check(
    "email returns to the sign-in identifier",
    (await page.getByLabel(/^Username( or email)?$/).inputValue()) === "alice@example.com",
  );

  await page.getByRole("tab", { name: "Create account" }).click();
  await page.getByLabel("Username", { exact: true }).fill(username);
  await page.getByLabel("Email", { exact: true }).fill(`${username}@example.com`);
  await page.getByLabel("Password", { exact: true }).fill("testpass123");
  await page.getByLabel("Confirm password").fill("testpass123");
  await page.getByRole("button", { name: "Create account", exact: true }).last().click();
  await page.waitForURL(`${base}/`, { timeout: 10_000 });
  markUserVerified(username);
  await page
    .locator(".side-user strong")
    .getByText(username, { exact: true })
    .waitFor({ timeout: 10_000 });
  await page.getByRole("heading", { name: /What are we watching/i }).waitFor({ timeout: 10_000 });
  check("registration signs the member in to the hub", true);
  check("member UI has no guest copy", (await page.getByText(/guest/i).count()) === 0);

  await page.reload({ waitUntil: "networkidle" });
  await page
    .locator(".side-user strong")
    .getByText(username, { exact: true })
    .waitFor({ timeout: 10_000 });
  check("session survives a reload", true);
  const cookies = await context.cookies(base);
  check(
    "session cookie is present",
    cookies.some((cookie) => cookie.name === "wl_session"),
  );
  check(
    "csrf cookie is present",
    cookies.some((cookie) => cookie.name === "wl_csrf"),
  );

  await page.route("**/api/auth/logout", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 800));
    await route.continue();
  });
  const logoutResponse = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/auth/logout") && response.request().method() === "POST",
    { timeout: 15_000 },
  );
  await page.locator(".side-signout").click();
  await page.getByText("Signing out…").waitFor({ timeout: 3_000 });
  check(
    "landing is gated while sign-out is in flight",
    (await page.getByRole("heading", { name: /The lobby is open/i }).count()) === 0,
  );
  await logoutResponse;
  await page.getByRole("heading", { name: /The lobby is open/i }).waitFor({ timeout: 10_000 });
  await page.unroute("**/api/auth/logout");
  const afterLogout = await context.cookies(base);
  check("sign out returns to the landing page", new URL(page.url()).pathname === "/");
  check("sign out clears the session", !afterLogout.some((cookie) => cookie.name === "wl_session"));

  await page.goto(`${base}/groups?probe=1`, { waitUntil: "networkidle" });
  await page.waitForURL(/\/auth\?next=/, { timeout: 10_000 });
  const deepLinkNext = new URL(page.url()).searchParams.get("next");
  check("deep link keeps the return path", deepLinkNext === "/groups?probe=1", deepLinkNext ?? "");
  await page.getByLabel(/^Username( or email)?$/).fill(username);
  await page.getByLabel("Password", { exact: true }).fill("testpass123");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL(`${base}/groups?probe=1`, { timeout: 10_000 });
  check("sign in restores the return path", new URL(page.url()).search === "?probe=1", page.url());

  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator(".mobile-icon-button").click();
  await page.waitForURL(`${base}/auth`, { timeout: 10_000 });
  await page.getByRole("heading", { name: /Your seat is waiting/i }).waitFor({ timeout: 10_000 });
  await settle(page);
  await page.screenshot({ path: `${out}/02-auth-mobile.png`, fullPage: true });
  check(
    "mobile sign out works",
    new URL(page.url()).pathname === "/auth" && new URL(page.url()).search === "",
    page.url(),
  );

  await context.addCookies([{ name: "wl_csrf", value: "stale", url: base }]);
  await page.getByLabel(/^Username( or email)?$/).fill(username);
  await page.getByLabel("Password", { exact: true }).fill("testpass123");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByText("Your session expired. Try again.").waitFor({ timeout: 10_000 });
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL(`${base}/`, { timeout: 10_000 });
  check("a stale csrf cookie recovers on retry", true);

  await page.goto(`${base}/account`, { waitUntil: "networkidle" });
  await page.locator("#account-current-password").fill("testpass123");
  await page.locator("#account-new-password").fill("testpass456");
  await page.locator("#account-confirm-password").fill("testpass456");
  await page.getByRole("button", { name: "Change password", exact: true }).click();
  await page.waitForURL(`${base}/auth`, { timeout: 10_000 });
  check(
    "a password change signs the member out",
    new URL(page.url()).pathname === "/auth",
    page.url(),
  );
  await page.getByLabel(/^Username( or email)?$/).fill(username);
  await page.getByLabel("Password", { exact: true }).fill("testpass456");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL(`${base}/`, { timeout: 10_000 });
  check("the new password signs the member in", true);

  await page.goto(`${base}/account`, { waitUntil: "networkidle" });
  await page.route("**/api/auth/logout", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 1_200));
    await route.continue();
  });
  await page
    .locator(".account-page")
    .getByRole("button", { name: "Sign out", exact: true })
    .click();
  await page.getByText("Signing out…").waitFor({ timeout: 5_000 });
  check(
    "the auth form is gated while signing out",
    (await page.getByLabel("Password").count()) === 0,
  );
  await page.getByRole("heading", { name: /Your seat is waiting/i }).waitFor({ timeout: 15_000 });
  await page.unroute("**/api/auth/logout");
  check(
    "the account sign-out button returns to auth",
    new URL(page.url()).pathname === "/auth" && new URL(page.url()).search === "",
    page.url(),
  );
  await page.getByLabel(/^Username( or email)?$/).fill(username);
  await page.getByLabel("Password", { exact: true }).fill("testpass456");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL(`${base}/`, { timeout: 10_000 });

  const revocationMessage = "Password changed, but sessions could not be revoked.";
  await page.goto(`${base}/account`, { waitUntil: "networkidle" });
  await page.route("**/api/auth/change-password", async (route) => {
    await route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({
        error: { code: "session_revocation_failed", message: revocationMessage },
      }),
    });
  });
  await page.locator("#account-current-password").fill("testpass456");
  await page.locator("#account-new-password").fill("testpass789");
  await page.locator("#account-confirm-password").fill("testpass789");
  await page.getByRole("button", { name: "Change password", exact: true }).click();
  await page.getByText(revocationMessage).waitFor({ timeout: 10_000 });
  await page.waitForURL(`${base}/auth`, { timeout: 10_000 });
  check(
    "a revocation failure still signs the member out",
    new URL(page.url()).pathname === "/auth",
    page.url(),
  );
  await page.unroute("**/api/auth/change-password");

  await page.getByLabel(/^Username( or email)?$/).fill(username);
  await page.getByLabel("Password", { exact: true }).fill("testpass456");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL(`${base}/`, { timeout: 10_000 });

  await page.route("**/api/auth/reset-password", async (route) => {
    await context.clearCookies();
    await route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({
        error: { code: "session_revocation_failed", message: revocationMessage },
      }),
    });
  });
  await page.goto(`${base}/reset-password?token=verify-token`, { waitUntil: "networkidle" });
  await page.locator("#reset-password").fill("testpass789");
  await page.locator("#reset-confirm").fill("testpass789");
  await page.getByRole("button", { name: "Change password", exact: true }).click();
  await page.getByText("Password changed, with a warning").waitFor({ timeout: 10_000 });
  await page.getByText(revocationMessage).waitFor();
  check("a reset revocation failure shows the warning", true);
  await page.getByRole("link", { name: /^Sign in/ }).click();
  await page.waitForURL(`${base}/auth`, { timeout: 10_000 });
  await page.getByRole("heading", { name: /Your seat is waiting/i }).waitFor({ timeout: 10_000 });
  check("a reset revocation failure clears the cached session", true);
  await page.unroute("**/api/auth/reset-password");

  await page.getByLabel(/^Username( or email)?$/).fill(username);
  await page.getByLabel("Password", { exact: true }).fill("testpass456");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.waitForURL(`${base}/`, { timeout: 10_000 });

  await page.route("**/api/auth/reset-password", async (route) => {
    await context.clearCookies();
    await route.fulfill({ status: 204, body: "" });
  });
  await page.goto(`${base}/reset-password?token=verify-token`, { waitUntil: "networkidle" });
  await page.locator("#reset-password").fill("testpass999");
  await page.locator("#reset-confirm").fill("testpass999");
  await page.getByRole("button", { name: "Change password", exact: true }).click();
  await page.getByText("Password changed", { exact: true }).waitFor({ timeout: 10_000 });
  await page.getByRole("link", { name: /^Sign in/ }).click();
  await page.waitForURL(`${base}/auth`, { timeout: 10_000 });
  await page.getByRole("heading", { name: /Your seat is waiting/i }).waitFor({ timeout: 10_000 });
  check("a successful reset clears the cached session", true);
  await page.unroute("**/api/auth/reset-password");

  const meaningful = unexpectedErrors(errors, expectedErrors);
  check("no unexpected console or page errors", meaningful.length === 0, meaningful.join(" | "));
} finally {
  deleteUsers([username]);
  await browser.close();
}

console.log(JSON.stringify({ checks, errors, screenshots: out }, null, 2));
if (unexpectedErrors(errors, expectedErrors).length) process.exitCode = 1;
