import legalCopy from "./lib/legal-copy.json" with { type: "json" };
import {
  assertHoverChanges,
  assertTargets,
  base,
  createRecorder,
  launchBrowser,
  outputDir,
  runAxe,
  settle,
  unexpectedErrors,
} from "./lib/verify.mjs";

const out = await outputDir("legal");
const browser = await launchBrowser();
const { checks, errors, check, watch } = createRecorder();

const pages = Object.entries(legalCopy).map(([key, fixture]) => ({
  key,
  sections: fixture.sections,
}));

const readLegalStructure = (page) =>
  page.evaluate(() => {
    const toc = document.querySelector('.legal-toc[aria-label="On this page"]');
    const links = toc
      ? Array.from(toc.querySelectorAll("a")).map((link) => ({
          href: link.getAttribute("href"),
          text: link.textContent?.trim() ?? "",
        }))
      : [];
    const headings = Array.from(document.querySelectorAll(".legal-body h2")).map((heading) => ({
      id: heading.id,
      text: heading.querySelector("span")?.textContent?.trim() ?? heading.textContent?.trim() ?? "",
      anchorHref: heading.querySelector("a.legal-anchor")?.getAttribute("href") ?? null,
      anchorLabel: heading.querySelector("a.legal-anchor")?.getAttribute("aria-label") ?? null,
      scrollMarginTop: getComputedStyle(heading).scrollMarginTop,
    }));
    const layouts = document.querySelectorAll(".legal-layout");
    const rail = document.querySelector(".legal-rail");
    const prose = document.querySelector(".legal-body");
    const railRect = rail?.getBoundingClientRect();
    const proseRect = prose?.getBoundingClientRect();
    return {
      tocLabel: toc?.getAttribute("aria-label") ?? null,
      links,
      headings,
      ids: headings.map((heading) => heading.id),
      skipHref: document.querySelector(".skip-link")?.getAttribute("href") ?? null,
      mainId: document.querySelector("main")?.id ?? null,
      backHref: document.querySelector(".legal-back")?.getAttribute("href") ?? null,
      wordmarkPresent: Boolean(document.querySelector(".legal-top .wordmark")),
      wordmarkHref: document.querySelector(".legal-top .wordmark")?.getAttribute("href") ?? null,
      wordmarkLabel:
        document.querySelector(".legal-top .wordmark")?.getAttribute("aria-label") ?? null,
      footerLegal: Array.from(document.querySelectorAll(".public-foot .legal-links-nav > a")).map(
        (link) => ({
          href: link.getAttribute("href"),
          text: link.textContent?.trim() ?? "",
        }),
      ),
      layoutColumns: layouts[0] ? getComputedStyle(layouts[0]).gridTemplateColumns : "",
      railPosition: rail ? getComputedStyle(rail).position : "",
      railTop: railRect ? Math.round(railRect.top) : null,
      railRight: railRect ? Math.round(railRect.right) : null,
      proseLeft: proseRect ? Math.round(proseRect.left) : null,
      proseTop: proseRect ? Math.round(proseRect.top) : null,
      proseWidth: proseRect ? Math.round(proseRect.width) : null,
      railBottom: railRect ? Math.round(railRect.bottom) : null,
      viewportWidth: document.documentElement.clientWidth,
      docScrollWidth: document.documentElement.scrollWidth,
      scrollHeight: document.documentElement.scrollHeight,
      viewportHeight: innerHeight,
    };
  });

try {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  const page = await context.newPage();
  watch(page, "legal");

  for (const entry of pages) {
    const pinned = legalCopy[entry.key];
    const legal = { ...entry, path: pinned.path, title: pinned.title };
    await page.goto(`${base}${legal.path}`, { waitUntil: "networkidle" });
    await page.getByRole("heading", { level: 1, name: legal.title }).waitFor({ timeout: 10_000 });
    await settle(page);

    const section = legal.sections[legal.sections.length - 1];
    const cold = await context.newPage();
    watch(cold, `legal cold ${legal.path}`);
    await cold.goto(`${base}${legal.path}#${section.id}`, { waitUntil: "networkidle" });
    await cold.getByRole("heading", { level: 1, name: legal.title }).waitFor({ timeout: 10_000 });
    await cold
      .waitForFunction(
        (id) => {
          const target = document.getElementById(id);
          if (!target) return false;
          const rect = target.getBoundingClientRect();
          return rect.top >= 0 && rect.bottom <= innerHeight && rect.height > 0;
        },
        section.id,
        { timeout: 10_000 },
      )
      .catch(() => undefined);
    const coldAnchor = await cold.evaluate((id) => {
      const target = document.getElementById(id);
      const rect = target?.getBoundingClientRect();
      const heading = target?.closest(".legal-body h2") ?? target?.querySelector("h2");
      return {
        hash: window.location.hash,
        top: rect ? Math.round(rect.top) : null,
        bottom: rect ? Math.round(rect.bottom) : null,
        height: rect ? Math.round(rect.height) : null,
        scrollMarginTop: heading ? getComputedStyle(heading).scrollMarginTop : "",
        scrollY: Math.round(window.scrollY),
        scrollHeight: document.documentElement.scrollHeight,
        viewportHeight: innerHeight,
      };
    }, section.id);
    check(
      `${legal.path}#${section.id} cold deep link scrolls the section into view`,
      coldAnchor.hash === `#${section.id}` &&
        coldAnchor.top !== null &&
        coldAnchor.bottom !== null &&
        coldAnchor.height > 0 &&
        coldAnchor.top >= 0 &&
        coldAnchor.bottom <= coldAnchor.viewportHeight &&
        Number.parseFloat(coldAnchor.scrollMarginTop) >= 16 &&
        (coldAnchor.scrollHeight <= coldAnchor.viewportHeight || coldAnchor.scrollY > 0),
      JSON.stringify(coldAnchor),
    );
    await cold.close();
    await page.goto(`${base}${legal.path}`, { waitUntil: "networkidle" });
    await page.getByRole("heading", { level: 1, name: legal.title }).waitFor({ timeout: 10_000 });
    await settle(page);
    const label = `legal ${legal.path}`;

    const structure = await readLegalStructure(page);
    const expectedLinks = legal.sections.map((section) => ({
      href: `#${section.id}`,
      text: section.title,
    }));
    check(
      `${label} contents nav lists every section`,
      structure.tocLabel === "On this page" &&
        JSON.stringify(structure.links) === JSON.stringify(expectedLinks),
      JSON.stringify({ tocLabel: structure.tocLabel, links: structure.links }),
    );
    check(
      `${label} headings have stable ids and anchor links`,
      structure.headings.length === legal.sections.length &&
        legal.sections.every((section, index) => {
          const heading = structure.headings[index];
          return (
            heading.id === section.id &&
            heading.text === section.title &&
            heading.anchorHref === `#${section.id}` &&
            heading.anchorLabel === `Link to ${section.title}` &&
            Number.parseFloat(heading.scrollMarginTop) >= 16
          );
        }),
      JSON.stringify(structure.headings),
    );
    check(
      `${label} keeps skip link, back link, main target and footer links`,
      structure.skipHref === "#main-content" &&
        structure.mainId === "main-content" &&
        structure.backHref === "/" &&
        structure.wordmarkPresent === true &&
        structure.wordmarkHref === "/" &&
        structure.wordmarkLabel === "watchlog home" &&
        structure.footerLegal.length === 3 &&
        structure.footerLegal[0].href === "/about" &&
        structure.footerLegal[1].href === "/privacy" &&
        structure.footerLegal[2].href === "/terms",
      JSON.stringify({
        skipHref: structure.skipHref,
        mainId: structure.mainId,
        backHref: structure.backHref,
        wordmarkPresent: structure.wordmarkPresent,
        wordmarkHref: structure.wordmarkHref,
        wordmarkLabel: structure.wordmarkLabel,
        footerLegal: structure.footerLegal,
      }),
    );
    const copy = await page.evaluate(() => {
      const normalize = (value) => (value ?? "").replace(/\s+/g, " ").trim();
      const main = document.querySelector(".legal-main");
      const body = document.querySelector(".legal-body");
      return {
        mainText: normalize(main?.textContent),
        bodyText: normalize(body?.textContent),
        inlineLinks: Array.from(document.querySelectorAll(".legal-body a:not(.legal-anchor)")).map(
          (link) => ({
            text: normalize(link.textContent),
            href: link.getAttribute("href"),
            target: link.getAttribute("target"),
            rel: link.getAttribute("rel"),
          }),
        ),
      };
    });
    check(
      `${label} preserves the full pinned legal copy`,
      copy.mainText === pinned.mainText && copy.bodyText === pinned.bodyText,
      JSON.stringify({
        mainMatches: copy.mainText === pinned.mainText,
        bodyMatches: copy.bodyText === pinned.bodyText,
        actualMainText: copy.mainText,
        expectedMainText: pinned.mainText,
        actualBodyText: copy.bodyText,
        expectedBodyText: pinned.bodyText,
      }),
    );
    check(
      `${label} preserves every inline legal link exactly`,
      JSON.stringify(copy.inlineLinks) === JSON.stringify(pinned.inlineLinks),
      JSON.stringify({ expected: pinned.inlineLinks, actual: copy.inlineLinks }),
    );
    await assertHoverChanges(
      page,
      check,
      `${label} inline legal link`,
      ".legal-body a:not(.legal-anchor)",
    );
    await assertHoverChanges(page, check, `${label} contents link`, ".legal-toc a");
    await assertHoverChanges(page, check, `${label} heading anchor`, ".legal-anchor");
    await assertHoverChanges(page, check, `${label} footer legal link`, ".legal-links a");
    check(
      `${label} uses a two-column desktop editorial layout`,
      structure.layoutColumns.split(" ").filter(Boolean).length === 2 &&
        structure.railPosition === "sticky" &&
        structure.railRight <= structure.proseLeft + 1 &&
        structure.proseWidth >= 520,
      JSON.stringify({
        layoutColumns: structure.layoutColumns,
        railPosition: structure.railPosition,
        railRight: structure.railRight,
        proseLeft: structure.proseLeft,
        proseWidth: structure.proseWidth,
      }),
    );

    await page.locator(".legal-toc a").nth(1).click();
    const targetId = legal.sections[1].id;
    await page.waitForFunction((id) => window.location.hash === `#${id}`, targetId);
    await page.waitForTimeout(250);
    const anchorPosition = await page.evaluate((id) => {
      const heading = document.getElementById(id);
      const rect = heading?.getBoundingClientRect();
      const scrollMarginTop = heading ? getComputedStyle(heading).scrollMarginTop : "";
      return {
        hash: window.location.hash,
        top: rect ? Math.round(rect.top) : null,
        bottom: rect ? Math.round(rect.bottom) : null,
        scrollMarginTop,
        viewportHeight: innerHeight,
      };
    }, targetId);
    check(
      `${label} contents link jumps to the anchored heading`,
      anchorPosition.hash === `#${targetId}` &&
        anchorPosition.top !== null &&
        anchorPosition.top >= 0 &&
        anchorPosition.top < anchorPosition.viewportHeight &&
        Number.parseFloat(anchorPosition.scrollMarginTop) >= 16,
      JSON.stringify(anchorPosition),
    );

    if (structure.scrollHeight > structure.viewportHeight + 120) {
      await page.evaluate(() => window.scrollTo(0, 420));
      await page.waitForTimeout(200);
      const stickyTop = await page
        .locator(".legal-rail")
        .evaluate((element) => Math.round(element.getBoundingClientRect().top));
      check(
        `${label} rail stays sticky while scrolling`,
        stickyTop >= 0 && stickyTop <= 40,
        String(stickyTop),
      );
    }

    await runAxe(page, check, label);

    for (const viewport of [
      { name: "390x844", width: 390, height: 844 },
      { name: "320x800", width: 320, height: 800 },
    ]) {
      await page.setViewportSize({ width: viewport.width, height: viewport.height });
      await page.goto(`${base}${legal.path}`, { waitUntil: "networkidle" });
      await page.getByRole("heading", { level: 1, name: legal.title }).waitFor({
        timeout: 10_000,
      });
      await settle(page, 150);
      const mobile = await readLegalStructure(page);
      check(
        `${label} collapses to one readable column at ${viewport.name}`,
        mobile.layoutColumns.split(" ").filter(Boolean).length === 1 &&
          mobile.railPosition === "static" &&
          mobile.railBottom <= mobile.proseTop + 1 &&
          mobile.docScrollWidth <= mobile.viewportWidth &&
          mobile.proseWidth <= mobile.viewportWidth &&
          mobile.links.length === legal.sections.length,
        JSON.stringify({
          layoutColumns: mobile.layoutColumns,
          railPosition: mobile.railPosition,
          railBottom: mobile.railBottom,
          proseTop: mobile.proseTop,
          proseWidth: mobile.proseWidth,
          docScrollWidth: mobile.docScrollWidth,
          viewportWidth: mobile.viewportWidth,
        }),
      );
      const overflow = await page.evaluate(() => {
        const width = document.documentElement.clientWidth;
        const clipped = [];
        for (const selector of [
          ".legal-page",
          ".legal-top",
          ".legal-layout",
          ".legal-rail",
          ".legal-toc",
          ".legal-body",
          ".legal-credit",
          ".legal-foot",
        ]) {
          for (const element of document.querySelectorAll(selector)) {
            const rect = element.getBoundingClientRect();
            if (rect.left < -1 || rect.right > width + 1) {
              clipped.push({
                selector,
                left: Math.round(rect.left),
                right: Math.round(rect.right),
                width,
              });
            }
            if (element.scrollWidth > element.clientWidth + 1) {
              clipped.push({
                selector,
                scrollWidth: element.scrollWidth,
                clientWidth: element.clientWidth,
              });
            }
          }
        }
        return clipped;
      });
      check(
        `${label} has no horizontal overflow at ${viewport.name}`,
        overflow.length === 0,
        JSON.stringify(overflow),
      );
      await assertTargets(
        page,
        check,
        `${label} mobile legal links are 24x24 at ${viewport.name}`,
        [".legal-body a", ".legal-toc a", ".legal-links a"],
      );
    }
    await page.setViewportSize({ width: 1440, height: 1000 });
  }

  const meaningful = unexpectedErrors(errors);
  check("no unexpected console or page errors", meaningful.length === 0, meaningful.join(" | "));
} finally {
  await browser.close();
}

console.log(JSON.stringify({ checks, errors, screenshots: out }, null, 2));
if (unexpectedErrors(errors).length) process.exitCode = 1;
