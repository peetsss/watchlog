import {
  addFilmFromApi,
  base,
  createGroupFromApi,
  createRecorder,
  deleteGroups,
  launchBrowser,
  login,
  outputDir,
  unexpectedErrors,
} from "./lib/verify.mjs";

const out = await outputDir("group");
const browser = await launchBrowser();
const { checks, errors, check, watch } = createRecorder();
const created = [];

try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const page = await context.newPage();
  watch(page, "group");

  await login(page, "alice");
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
  await page.keyboard.press("Escape");

  await page.goto(`${base}/groups/${second.id}`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /About Interstellar/ }).click();
  const secondDialog = page.getByRole("dialog");
  await secondDialog.getByText("Only in this group so far.").waitFor({ timeout: 10_000 });
  check("solo film shows the single-group empty state", true);

  const meaningful = unexpectedErrors(errors);
  check("no unexpected console or page errors", meaningful.length === 0, meaningful.join(" | "));
} finally {
  deleteGroups(created.map((group) => group.id));
  await browser.close();
}
