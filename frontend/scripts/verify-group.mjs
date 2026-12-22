import {
  addFilmFromApi,
  assertHoverChanges,
  base,
  createGroupFromApi,
  createRecorder,
  csrfHeaders,
  deleteGroups,
  deleteUsers,
  launchBrowser,
  outputDir,
  register,
  settle,
  unexpectedErrors,
} from "./lib/verify.mjs";

const out = await outputDir("group");
const browser = await launchBrowser();
const { checks, errors, check, watch } = createRecorder();
const created = [];
const username = `verify_group_${Date.now()}`;
let context;
let completed = false;

try {
  context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const page = await context.newPage();
  watch(page, "group");

  await register(page, username);
  await page.waitForLoadState("networkidle");

  const suffix = Date.now();
  const first = await createGroupFromApi(context, `Verify First ${suffix}`);
  created.push(first);
  const second = await createGroupFromApi(context, `Verify Second ${suffix}`);
  created.push(second);

  await addFilmFromApi(context, first.id, 27205);
  await addFilmFromApi(context, second.id, 27205);
  await addFilmFromApi(context, second.id, 157336);

  await page.goto(`${base}/groups/${first.id}`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /About Inception/ }).waitFor({ timeout: 10_000 });
  await assertHoverChanges(page, check, "group crumb link", ".group-crumbs a");
  await assertHoverChanges(page, check, "active group filter tab", ".group-tab.is-active");
  await assertHoverChanges(page, check, "group filter tab", ".group-tab:not(.is-active)");
  await assertHoverChanges(page, check, "active group sidebar link", ".side-group.is-active");
  await page.getByRole("button", { name: /About Inception/ }).click();
  const firstDialog = page.getByRole("dialog");
  await firstDialog.locator(".detail-groups").waitFor({ timeout: 10_000 });
  const firstLinks = firstDialog.locator(".detail-group-link");
  check(
    "current group is excluded from In your groups",
    (await firstLinks.filter({ hasText: first.name }).count()) === 0,
  );
  check(
    "other group is listed in In your groups",
    (await firstLinks.filter({ hasText: second.name }).count()) === 1,
  );
  await assertHoverChanges(page, check, "detail group link", ".detail-group-link");
  await page.keyboard.press("Escape");

  await page.goto(`${base}/groups/${second.id}`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /About Interstellar/ }).click();
  const secondDialog = page.getByRole("dialog");
  await secondDialog.getByText("Only in this group so far.").waitFor({ timeout: 10_000 });
  check(
    "solo film shows the single-group empty state",
    (await secondDialog.locator(".detail-group-link").count()) === 0,
  );

  await secondDialog.getByRole("button", { name: /Score this movie/ }).click();
  const scoreDialog = page.getByRole("dialog").last();
  const scoreRange = scoreDialog.locator(".group-score-dialog-range");
  await scoreRange.waitFor({ timeout: 10_000 });
  const scoreRangeBox = await scoreRange.boundingBox();
  const scoreFiveBox = await scoreDialog
    .locator(".group-score-dialog-scale span")
    .nth(1)
    .boundingBox();
  await page.mouse.click(
    scoreFiveBox.x + scoreFiveBox.width / 2,
    scoreRangeBox.y + scoreRangeBox.height / 2,
  );
  check(
    "the 5 score marker sets 5.0",
    (await scoreDialog.locator(".group-score-dialog-value").innerText()).trim() === "5.0",
    await scoreDialog.locator(".group-score-dialog-value").innerText(),
  );
  await page.keyboard.press("Escape");

  const inviteResponse = await context.request.post(`${base}/api/groups/${first.id}/invite`, {
    headers: await csrfHeaders(context),
  });
  check("group invite link is available", inviteResponse.ok(), `${inviteResponse.status()}`);
  const inviteLink = (await inviteResponse.json()).invite_link;

  await page.goto(`${base}/`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Join with a link" }).click();
  await page.getByLabel("Invite link").fill(inviteLink);
  await page.getByRole("button", { name: /Continue/ }).click();
  await page.waitForURL(/\/join\/group\//, { timeout: 10_000 });
  await page
    .getByRole("heading", { name: `A seat in ${first.name}.` })
    .waitFor({ timeout: 10_000 });
  check(
    "group invite token opens the group join page",
    new URL(page.url()).pathname.startsWith("/join/group/"),
    page.url(),
  );
  await page.goto(`${base}/search?group=${second.id}`, { waitUntil: "networkidle" });
  const selectedGroup = await page.getByLabel("Choose a group to add movies to").inputValue();
  check("search preselects the requested group", selectedGroup === second.id, selectedGroup);
  const searchFieldBox = await page.locator(".search-field").boundingBox();
  const searchSelectBox = await page.locator(".select-wrap select").boundingBox();
  check(
    "search group selector aligns with the search field",
    Boolean(searchFieldBox && searchSelectBox) &&
      Math.abs(searchFieldBox.y - searchSelectBox.y) <= 1 &&
      Math.abs(searchFieldBox.height - searchSelectBox.height) <= 1,
    JSON.stringify({ searchFieldBox, searchSelectBox }),
  );
  await page.getByLabel("Search movies and series by title").fill("Inception");
  await page.locator(".search-card").first().waitFor({ timeout: 15_000 });
  await page.setViewportSize({ width: 320, height: 844 });
  await settle(page, 200);
  const narrowGroupColumns = await page
    .locator(".search-grid")
    .evaluate((grid) => getComputedStyle(grid).gridTemplateColumns.split(" ").length);
  check(
    "group Search keeps its two-column grid at 320px",
    narrowGroupColumns === 2,
    JSON.stringify({ narrowGroupColumns }),
  );
  await page.setViewportSize({ width: 1440, height: 1000 });

  const meaningful = unexpectedErrors(errors);
  check("no unexpected console or page errors", meaningful.length === 0, meaningful.join(" | "));
  completed = true;
} finally {
  try {
    deleteGroups(created.map((group) => group.id));
    if (completed && context) {
      const response = await context.request.get(`${base}/api/groups`);
      const remaining = response.ok() ? (await response.json()).groups : null;
      check(
        "cleanup removes the throwaway groups",
        Array.isArray(remaining) && remaining.length === 0,
        JSON.stringify(remaining),
      );
    }
  } finally {
    deleteUsers([username]);
    await browser.close();
  }
}

console.log(JSON.stringify({ checks, errors, screenshots: out }, null, 2));
if (unexpectedErrors(errors).length) process.exitCode = 1;
