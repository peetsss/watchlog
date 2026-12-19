import { assertCloudFrameWork } from "./lib/cloud-frame-work.mjs";
import {
  base,
  createRecorder,
  csrfHeaders,
  deleteLobbies,
  deleteUsers,
  launchBrowser,
  outputDir,
  rectsOverlap,
  register,
  runAxe,
  settle,
  startOpenNight,
  unexpectedErrors,
} from "./lib/verify.mjs";

const out = await outputDir("ideas");
const browser = await launchBrowser();
const { checks, errors, check, watch } = createRecorder();
const hostName = `verify_ideas_host_${Date.now()}`;
const guestName = `verify_ideas_guest_${Date.now()}`;
const lobbies = [];
let hostContext;
let guestContext;
let completed = false;

const assertWaitingHeadingOrder = async (page, label) => {
  const data = await page.evaluate(() => {
    const headings = [...document.querySelectorAll("h1, h2, h3, h4, h5, h6")];
    const h1 = document.querySelector("h1");
    return {
      firstTag: headings[0]?.tagName ?? "",
      firstText: headings[0]?.textContent?.trim() ?? "",
      h1Index: h1 ? headings.indexOf(h1) : -1,
      firstH2: headings.findIndex((heading) => heading.tagName === "H2"),
      cloudHeadingCount: document.querySelectorAll(".cloud-head h1, .cloud-head h2, .cloud-head h3")
        .length,
      cloudLabel: document.querySelector(".cloud-head .cloud-title")?.textContent?.trim() ?? "",
    };
  });
  check(
    `${label} starts with its H1 before any H2`,
    data.firstTag === "H1" &&
      data.firstText === "What should we watch?" &&
      data.h1Index === 0 &&
      (data.firstH2 === -1 || data.h1Index < data.firstH2) &&
      data.cloudHeadingCount === 0 &&
      data.cloudLabel === "From the room",
    JSON.stringify(data),
  );
};

const assertCloudHeadClear = async (page, label) => {
  const raw = await page.evaluate(() => {
    const toRect = (rect) =>
      rect
        ? {
            left: rect.left,
            right: rect.right,
            top: rect.top,
            bottom: rect.bottom,
            width: rect.width,
            height: rect.height,
          }
        : null;
    const rect = (selector) => toRect(document.querySelector(selector)?.getBoundingClientRect());
    const legend = rect(".legend");
    const head = rect(".cloud-head");
    const sideHead = rect(".side-head");
    const title = rect(".waiting-title");
    const controls = rect(".players-mini");
    return {
      legendVisible: Boolean(legend && legend.width > 0 && legend.height > 0),
      headVisible: Boolean(head && head.width > 0 && head.height > 0),
      legend,
      head,
      sideHead,
      title,
      controls,
    };
  });
  const data = {
    ...raw,
    legendOverlapsSide: rectsOverlap(raw.legend, raw.sideHead),
    legendOverlapsTitle: rectsOverlap(raw.legend, raw.title),
    legendOverlapsControls: rectsOverlap(raw.legend, raw.controls),
    headOverlapsSide: rectsOverlap(raw.head, raw.sideHead),
    headOverlapsTitle: rectsOverlap(raw.head, raw.title),
    headOverlapsControls: rectsOverlap(raw.head, raw.controls),
    legendRight: Math.round(raw.legend?.right ?? 0),
    sideLeft: Math.round(raw.sideHead?.left ?? 0),
  };
  check(
    `${label} cloud legend and head stay inside the cloud column clear of the title and controls`,
    data.legendVisible &&
      data.headVisible &&
      !data.legendOverlapsSide &&
      !data.legendOverlapsTitle &&
      !data.legendOverlapsControls &&
      !data.headOverlapsSide &&
      !data.headOverlapsTitle &&
      !data.headOverlapsControls,
    JSON.stringify(data),
  );
};

const assertEmptyNoteClear = async (page, label) => {
  const raw = await page.evaluate(() => {
    const toRect = (rect) =>
      rect
        ? {
            left: rect.left,
            right: rect.right,
            top: rect.top,
            bottom: rect.bottom,
            width: rect.width,
            height: rect.height,
          }
        : null;
    const note = document.querySelector(".cloud-empty-note");
    const noteRect = note?.getBoundingClientRect();
    const fieldRect = document.querySelector(".cloud-field")?.getBoundingClientRect();
    const visible = (element) => {
      const rect = element.getBoundingClientRect();
      const style = getComputedStyle(element);
      return rect.width > 0 && rect.height > 0 && style.visibility !== "hidden";
    };
    return {
      noteVisible: Boolean(
        note &&
          noteRect &&
          noteRect.width > 0 &&
          noteRect.height > 0 &&
          getComputedStyle(note).visibility !== "hidden",
      ),
      noteRect: toRect(noteRect),
      fieldRect: toRect(fieldRect),
      wordCount: document.querySelectorAll(".word, .word-pos").length,
      words: [...document.querySelectorAll(".word, .word-pos")].filter(visible).map((element) => ({
        className: String(element.className),
        text: element.textContent?.trim().slice(0, 40) ?? "",
        rect: toRect(element.getBoundingClientRect()),
      })),
    };
  });
  const overlapping = raw.words
    .filter((word) => rectsOverlap(raw.noteRect, word.rect))
    .map(({ className, text, rect }) => ({
      className,
      text,
      rect: {
        left: Math.round(rect.left),
        top: Math.round(rect.top),
        right: Math.round(rect.right),
        bottom: Math.round(rect.bottom),
      },
    }));
  const tolerance = 16;
  const outOfBounds = raw.fieldRect
    ? raw.words
        .filter(
          (word) =>
            word.rect.width <= 0 ||
            word.rect.height <= 0 ||
            word.rect.left < raw.fieldRect.left - tolerance ||
            word.rect.top < raw.fieldRect.top - tolerance ||
            word.rect.right > raw.fieldRect.right + tolerance ||
            word.rect.bottom > raw.fieldRect.bottom + tolerance,
        )
        .map(({ className, text, rect }) => ({
          className,
          text,
          rect: {
            left: Math.round(rect.left),
            top: Math.round(rect.top),
            right: Math.round(rect.right),
            bottom: Math.round(rect.bottom),
          },
        }))
    : [{ missing: "cloud-field" }];
  const data = {
    noteVisible: raw.noteVisible,
    wordCount: raw.wordCount,
    overlapping,
    field: raw.fieldRect,
    outOfBounds,
  };
  check(
    `${label} empty-note copy stays clear of every cloud word`,
    data.noteVisible &&
      data.wordCount > 0 &&
      data.overlapping.length === 0 &&
      data.outOfBounds.length === 0,
    JSON.stringify(data),
  );
};

const geometryInvalidationSteps = (desktop) =>
  desktop
    ? [
        {
          name: "window scroll",
          selector: ".side-col",
          transform: "translateX(-2000px)",
          eventTarget: "window",
          eventType: "scroll",
        },
        {
          name: "document scroll",
          selector: ".cloud-head",
          transform: "translateY(150px)",
          eventTarget: "document",
          eventType: "scroll",
        },
        {
          name: "visualViewport scroll",
          selector: ".cloud-head",
          transform: "translateY(300px)",
          eventTarget: "visualViewport",
          eventType: "scroll",
        },
        {
          name: "visualViewport resize",
          selector: ".cloud-head",
          transform: "translateY(450px)",
          eventTarget: "visualViewport",
          eventType: "resize",
        },
      ]
    : [
        {
          name: "window scroll",
          selector: ".dock",
          transform: "translateY(-100px)",
          eventTarget: "window",
          eventType: "scroll",
        },
        {
          name: "document scroll",
          selector: ".side-head",
          transform: "translateY(220px)",
          eventTarget: "document",
          eventType: "scroll",
        },
        {
          name: "visualViewport scroll",
          selector: ".side-head",
          transform: "translateY(340px)",
          eventTarget: "visualViewport",
          eventType: "scroll",
        },
        {
          name: "visualViewport resize",
          selector: ".side-head",
          transform: "translateY(460px)",
          eventTarget: "visualViewport",
          eventType: "resize",
        },
      ];

const snapshotCloudGeometry = (page) =>
  page.evaluate(() => {
    const field = document.querySelector(".cloud-field");
    if (!field) return { missing: true };
    const fieldRect = field.getBoundingClientRect();
    const words = [...document.querySelectorAll(".word-pos")].map((position) => {
      const button = position.querySelector(".word") ?? position;
      const rect = button.getBoundingClientRect();
      return {
        text: button.textContent?.trim() ?? "",
        transform: position.style.transform,
        left: rect.left,
        top: rect.top,
        right: rect.right,
        bottom: rect.bottom,
        width: rect.width,
        height: rect.height,
        grey: button.classList.contains("is-grey"),
      };
    });
    const overlapEntries = (rect, tolerance) =>
      words
        .map((word, index) => ({ index, word }))
        .filter(
          ({ word }) =>
            word.left < rect.right - tolerance &&
            word.right > rect.left + tolerance &&
            word.top < rect.bottom - tolerance &&
            word.bottom > rect.top + tolerance,
        )
        .map(({ index, word }) => ({
          index,
          left: Math.round(word.left),
          top: Math.round(word.top),
          right: Math.round(word.right),
          bottom: Math.round(word.bottom),
        }));
    const tolerance = 16;
    const outOfBounds = words
      .map((word, index) => ({ index, word }))
      .filter(
        ({ word }) =>
          word.width <= 0 ||
          word.height <= 0 ||
          word.left < fieldRect.left - tolerance ||
          word.top < fieldRect.top - tolerance ||
          word.right > fieldRect.right + tolerance ||
          word.bottom > fieldRect.bottom + tolerance,
      )
      .map(({ index, word }) => ({
        index,
        grey: word.grey,
        left: Math.round(word.left),
        top: Math.round(word.top),
        right: Math.round(word.right),
        bottom: Math.round(word.bottom),
      }));
    const headRect = document.querySelector(".cloud-head")?.getBoundingClientRect() ?? null;
    const headOverlaps = headRect ? overlapEntries(headRect, tolerance) : null;
    const noteRect = document.querySelector(".cloud-empty-note")?.getBoundingClientRect() ?? null;
    const noteOverlaps = noteRect ? overlapEntries(noteRect, 0.5) : null;
    return {
      field: {
        left: Math.round(fieldRect.left),
        top: Math.round(fieldRect.top),
        right: Math.round(fieldRect.right),
        bottom: Math.round(fieldRect.bottom),
      },
      words,
      outOfBounds,
      headPresent: Boolean(headRect),
      headOverlaps,
      notePresent: Boolean(noteRect),
      noteRect: noteRect
        ? {
            left: Math.round(noteRect.left),
            top: Math.round(noteRect.top),
            right: Math.round(noteRect.right),
            bottom: Math.round(noteRect.bottom),
            width: Math.round(noteRect.width),
            height: Math.round(noteRect.height),
          }
        : null,
      noteOverlaps,
    };
  });

const headIsClear = (snapshot) =>
  snapshot.headPresent === true &&
  Array.isArray(snapshot.headOverlaps) &&
  snapshot.headOverlaps.length === 0;

const noteIsClear = (snapshot) =>
  snapshot.notePresent === true &&
  Array.isArray(snapshot.noteOverlaps) &&
  snapshot.noteOverlaps.length === 0;

const forceCloudGeometry = async (page, step) =>
  page.evaluate(async ({ selector, transform, eventTarget, eventType }) => {
    const transforms = () =>
      [...document.querySelectorAll(".word-pos")].map((position) => position.style.transform);
    const before = transforms();
    const element = document.querySelector(selector);
    if (!element) return { missing: selector, before, after: before, changed: false };
    element.style.setProperty("transition", "none", "important");
    element.style.transform = transform;
    const event = new Event(eventType);
    if (eventTarget === "window") window.dispatchEvent(event);
    else if (eventTarget === "document") document.dispatchEvent(event);
    else window.visualViewport?.dispatchEvent(event);
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    const after = transforms();
    return {
      missing: null,
      before,
      after,
      changed:
        after.length === before.length && after.some((value, index) => value !== before[index]),
    };
  }, step);

const restoreCloudGeometry = async (page) =>
  page.evaluate(async () => {
    const elements = [".side-col", ".dock", ".cloud-head", ".side-head"]
      .map((selector) => document.querySelector(selector))
      .filter((element) => element instanceof HTMLElement);
    const transforms = () =>
      [...document.querySelectorAll(".word-pos")].map((position) => position.style.transform);
    for (const element of elements) {
      element.style.setProperty("transition", "none", "important");
      element.style.removeProperty("transform");
    }
    const nextFrame = () => new Promise((resolve) => requestAnimationFrame(resolve));
    await nextFrame();
    window.dispatchEvent(new Event("scroll"));
    window.dispatchEvent(new Event("resize"));
    window.visualViewport?.dispatchEvent(new Event("resize"));
    let previous = transforms();
    let stableFrames = 0;
    for (let frame = 0; frame < 12 && stableFrames < 2; frame += 1) {
      await nextFrame();
      const current = transforms();
      if (current.every((value, index) => value === previous[index])) stableFrames += 1;
      else stableFrames = 0;
      previous = current;
    }
    for (const element of elements) element.style.removeProperty("transition");
  });

const assertCloudGeometryDeterminism = async (page, label) => {
  const originalViewport = page.viewportSize();
  await page.emulateMedia({ reducedMotion: "reduce" });
  await settle(page, 200);
  const initial = await snapshotCloudGeometry(page);
  check(
    `${label} clamps every cloud word inside the field when motion stops`,
    !initial.missing &&
      initial.words.length > 0 &&
      initial.outOfBounds.length === 0 &&
      (!initial.notePresent || noteIsClear(initial)),
    JSON.stringify({
      field: initial.field,
      wordCount: initial.words.length,
      outOfBounds: initial.outOfBounds,
      notePresent: initial.notePresent,
      noteOverlaps: initial.noteOverlaps,
    }),
  );
  check(
    `${label} cloud words stay clear of the cloud head and legend when motion stops`,
    headIsClear(initial),
    JSON.stringify({
      headPresent: initial.headPresent,
      headOverlaps: initial.headOverlaps,
    }),
  );
  const desktop = originalViewport.width >= 1024;
  const steps = geometryInvalidationSteps(desktop);
  for (const step of steps) {
    const forced = await forceCloudGeometry(page, step);
    check(
      `${label} ${step.name} repositions cloud words when reserved geometry changes`,
      !forced.missing && forced.changed,
      JSON.stringify({ missing: forced.missing, before: forced.before, after: forced.after }),
    );
  }
  await restoreCloudGeometry(page);
  const afterRestore = await snapshotCloudGeometry(page);
  check(
    `${label} restoring reserved geometry keeps every cloud word inside the field and clear of the cloud head and note`,
    afterRestore.words.length === initial.words.length &&
      afterRestore.outOfBounds.length === 0 &&
      (!afterRestore.notePresent || noteIsClear(afterRestore)) &&
      headIsClear(afterRestore),
    JSON.stringify({
      outOfBounds: afterRestore.outOfBounds,
      notePresent: afterRestore.notePresent,
      noteOverlaps: afterRestore.noteOverlaps,
      headPresent: afterRestore.headPresent,
      headOverlaps: afterRestore.headOverlaps,
    }),
  );

  const smaller =
    originalViewport.width > 760 ? { width: 760, height: 700 } : { width: 320, height: 640 };
  await page.setViewportSize(smaller);
  await settle(page, 250);
  const resized = await snapshotCloudGeometry(page);
  const movedOnResize = resized.words.some(
    (word, index) => word.transform !== afterRestore.words[index]?.transform,
  );
  check(
    `${label} resize repositions and clamps cloud words inside the new field`,
    resized.words.length > 0 &&
      resized.outOfBounds.length === 0 &&
      (!resized.notePresent || noteIsClear(resized)) &&
      headIsClear(resized) &&
      movedOnResize,
    JSON.stringify({
      smaller,
      movedOnResize,
      field: resized.field,
      outOfBounds: resized.outOfBounds,
      notePresent: resized.notePresent,
      noteOverlaps: resized.noteOverlaps,
      headPresent: resized.headPresent,
      headOverlaps: resized.headOverlaps,
      before: afterRestore.words.map((word) => word.transform),
      after: resized.words.map((word) => word.transform),
    }),
  );
  await page.setViewportSize(originalViewport);
  await settle(page, 250);
  const restored = await snapshotCloudGeometry(page);
  check(
    `${label} restoring the viewport keeps every cloud word inside the field and clear of the note`,
    restored.outOfBounds.length === 0 &&
      (!restored.notePresent || noteIsClear(restored)) &&
      headIsClear(restored),
    JSON.stringify({
      outOfBounds: restored.outOfBounds,
      notePresent: restored.notePresent,
      noteOverlaps: restored.noteOverlaps,
      headPresent: restored.headPresent,
      headOverlaps: restored.headOverlaps,
    }),
  );
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await settle(page, 150);
};

const assertEmptyNoteGeometryInvariant = async (page, viewport, label) => {
  const originalViewport = page.viewportSize();
  await page.setViewportSize(viewport);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await settle(page, 250);
  const initial = await snapshotCloudGeometry(page);
  check(
    `${label} keeps the empty-note copy present, clear of cloud words and words in bounds under reduced motion`,
    !initial.missing &&
      initial.words.length > 0 &&
      initial.outOfBounds.length === 0 &&
      noteIsClear(initial),
    JSON.stringify({
      field: initial.field,
      notePresent: initial.notePresent,
      noteOverlaps: initial.noteOverlaps,
      outOfBounds: initial.outOfBounds,
      wordCount: initial.words?.length ?? 0,
    }),
  );
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await settle(page, 250);
  const whileAnimating = await snapshotCloudGeometry(page);
  const whileAnimatingByText = new Map(
    whileAnimating.words.map((word) => [word.text, word.transform]),
  );
  const movedWhileAnimating = initial.words.some((word) => {
    const next = whileAnimatingByText.get(word.text);
    return next !== undefined && next !== word.transform;
  });
  const animatingOutOfBounds = whileAnimating.outOfBounds.filter((entry) => !entry.grey);
  check(
    `${label} toggling reduced motion off animates the empty-note cloud with the copy clear and words in bounds`,
    animatingOutOfBounds.length === 0 && noteIsClear(whileAnimating) && movedWhileAnimating,
    JSON.stringify({
      field: whileAnimating.field,
      notePresent: whileAnimating.notePresent,
      noteRect: whileAnimating.noteRect,
      noteOverlaps: whileAnimating.noteOverlaps,
      outOfBounds: animatingOutOfBounds,
      greyOutOfBounds: whileAnimating.outOfBounds.filter((entry) => entry.grey),
      movedWhileAnimating,
      before: initial.words.map((word) => ({
        text: word.text,
        transform: word.transform,
      })),
      after: whileAnimating.words.map((word) => ({
        text: word.text,
        transform: word.transform,
      })),
    }),
  );
  await page.emulateMedia({ reducedMotion: "reduce" });
  await settle(page, 200);

  for (const step of geometryInvalidationSteps(viewport.width >= 1024)) {
    const forced = await forceCloudGeometry(page, step);
    await settle(page, 80);
    const after = await snapshotCloudGeometry(page);
    check(
      `${label} ${step.name} keeps the empty-note copy clear of cloud words and words in bounds under reduced motion`,
      !forced.missing && forced.changed && after.outOfBounds.length === 0 && noteIsClear(after),
      JSON.stringify({
        missing: forced.missing,
        changed: forced.changed,
        field: after.field,
        notePresent: after.notePresent,
        noteOverlaps: after.noteOverlaps,
        outOfBounds: after.outOfBounds,
      }),
    );
  }
  await restoreCloudGeometry(page);
  const afterRestore = await snapshotCloudGeometry(page);
  check(
    `${label} restoring reserved geometry keeps the empty-note copy clear of cloud words and words in bounds`,
    afterRestore.words.length === initial.words.length &&
      afterRestore.outOfBounds.length === 0 &&
      noteIsClear(afterRestore),
    JSON.stringify({
      field: afterRestore.field,
      notePresent: afterRestore.notePresent,
      noteOverlaps: afterRestore.noteOverlaps,
      outOfBounds: afterRestore.outOfBounds,
      wordCount: afterRestore.words.length,
    }),
  );

  await page.emulateMedia({ reducedMotion: "no-preference" });
  await settle(page, 200);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await settle(page, 250);
  const afterToggle = await snapshotCloudGeometry(page);
  check(
    `${label} toggling reduced motion on keeps the empty-note copy clear of cloud words and words in bounds`,
    afterToggle.outOfBounds.length === 0 && noteIsClear(afterToggle),
    JSON.stringify({
      field: afterToggle.field,
      notePresent: afterToggle.notePresent,
      noteOverlaps: afterToggle.noteOverlaps,
      outOfBounds: afterToggle.outOfBounds,
    }),
  );

  await page.emulateMedia({ reducedMotion: "no-preference" });
  await settle(page, 350);
  const resumedStart = await snapshotCloudGeometry(page);
  await settle(page, 350);
  const resumedEnd = await snapshotCloudGeometry(page);
  const resumedEndByText = new Map(resumedEnd.words.map((word) => [word.text, word.transform]));
  const commonResumedWords = resumedStart.words.filter((word) => resumedEndByText.has(word.text));
  const movedResumedWords = commonResumedWords.filter(
    (word) => word.transform !== resumedEndByText.get(word.text),
  );
  const movedOnResume = commonResumedWords.length > 0 && movedResumedWords.length > 0;
  const votedOutOfBounds = (snapshot) => snapshot.outOfBounds.filter((entry) => !entry.grey);
  const startVotedOutOfBounds = votedOutOfBounds(resumedStart);
  const endVotedOutOfBounds = votedOutOfBounds(resumedEnd);
  check(
    `${label} toggling reduced motion off resumes motion with the empty-note copy clear and voted words in bounds`,
    startVotedOutOfBounds.length === 0 &&
      endVotedOutOfBounds.length === 0 &&
      noteIsClear(resumedStart) &&
      noteIsClear(resumedEnd) &&
      movedOnResume,
    JSON.stringify({
      field: resumedEnd.field,
      movedOnResume,
      commonWords: commonResumedWords.length,
      movedWords: movedResumedWords.length,
      startNotePresent: resumedStart.notePresent,
      startNoteOverlaps: resumedStart.noteOverlaps,
      endNotePresent: resumedEnd.notePresent,
      endNoteOverlaps: resumedEnd.noteOverlaps,
      startVotedOutOfBounds,
      endVotedOutOfBounds,
      startOutOfBounds: resumedStart.outOfBounds,
      endOutOfBounds: resumedEnd.outOfBounds,
      startTransforms: resumedStart.words.map((word) => word.transform),
      endTransforms: resumedEnd.words.map((word) => word.transform),
    }),
  );
  await page.emulateMedia({ reducedMotion: "reduce" });
  await settle(page, 200);

  const smaller =
    originalViewport.width > 760 ? { width: 760, height: 700 } : { width: 320, height: 640 };
  await page.setViewportSize(smaller);
  await settle(page, 250);
  const resized = await snapshotCloudGeometry(page);
  check(
    `${label} resizing the viewport keeps the empty-note copy clear of cloud words and words in bounds`,
    resized.words.length > 0 && resized.outOfBounds.length === 0 && noteIsClear(resized),
    JSON.stringify({
      smaller,
      field: resized.field,
      notePresent: resized.notePresent,
      noteOverlaps: resized.noteOverlaps,
      outOfBounds: resized.outOfBounds,
    }),
  );
  await page.setViewportSize(originalViewport);
  await settle(page, 250);
  const restored = await snapshotCloudGeometry(page);
  check(
    `${label} restoring the viewport keeps the empty-note copy clear of cloud words and words in bounds`,
    restored.outOfBounds.length === 0 && noteIsClear(restored),
    JSON.stringify({
      field: restored.field,
      notePresent: restored.notePresent,
      noteOverlaps: restored.noteOverlaps,
      outOfBounds: restored.outOfBounds,
    }),
  );
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await settle(page, 150);
};

const assertCloudGeometryOnFreshPage = async (context, lobbyId, viewport, label) => {
  const page = await context.newPage();
  try {
    await page.setViewportSize(viewport);
    await page.goto(`${base}/lobby/${lobbyId}`, { waitUntil: "networkidle" });
    await page.getByRole("heading", { name: "What should we watch?" }).waitFor();
    await page.locator(".word-pos").first().waitFor({ timeout: 10_000 });
    await settle(page, 300);
    await assertCloudGeometryDeterminism(page, label);
  } finally {
    await page.close();
  }
};

const assertReducedMotionStill = async (page, label) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await settle(page, 150);
  const readRects = () =>
    page.locator(".word-pos").evaluateAll((elements) =>
      elements.map((element) => {
        const rect = element.getBoundingClientRect();
        return [rect.x, rect.y, rect.width, rect.height].map((value) => Number(value.toFixed(2)));
      }),
    );
  const before = await readRects();
  await page.waitForTimeout(350);
  const after = await readRects();
  await page.emulateMedia({ reducedMotion: "no-preference" });
  check(
    `${label} renders the cloud still under reduced motion`,
    before.length > 0 && JSON.stringify(before) === JSON.stringify(after),
    `${JSON.stringify(before)} -> ${JSON.stringify(after)}`,
  );
};

try {
  hostContext = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
    hasTouch: true,
  });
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
  check(
    "the empty-room note and grey legend are shown at the start",
    (await hostPage.locator(".cloud-empty-note").count()) === 1 &&
      (await hostPage.getByText("grey = tap to put forward").count()) === 1,
  );

  const greyGenre = hostPage.locator('.word.is-grey[data-kind="genre"]').first();
  await greyGenre.waitFor({ timeout: 10_000 });
  await hostPage.emulateMedia({ reducedMotion: "reduce" });
  await settle(hostPage, 200);
  await assertEmptyNoteClear(hostPage, "the initial waiting room");
  await assertEmptyNoteGeometryInvariant(
    hostPage,
    { width: 1440, height: 900 },
    "desktop 1440x900",
  );
  await assertEmptyNoteGeometryInvariant(hostPage, { width: 390, height: 844 }, "mobile 390x844");
  await hostPage.setViewportSize({ width: 1440, height: 1000 });
  await hostPage.emulateMedia({ reducedMotion: "no-preference" });
  await settle(hostPage, 200);
  await assertCloudFrameWork(hostPage, check, "empty-note desktop active animation");
  await hostPage.waitForTimeout(250);
  const emptyAfterFrames = await snapshotCloudGeometry(hostPage);
  const emptyOutOfBounds = emptyAfterFrames.outOfBounds.filter((entry) => !entry.grey);
  check(
    "the empty-note active animation keeps the copy clear of cloud words and voted words in bounds",
    emptyAfterFrames.notePresent && noteIsClear(emptyAfterFrames) && emptyOutOfBounds.length === 0,
    JSON.stringify({
      field: emptyAfterFrames.field,
      notePresent: emptyAfterFrames.notePresent,
      noteOverlaps: emptyAfterFrames.noteOverlaps,
      outOfBounds: emptyOutOfBounds,
      greyOutOfBounds: emptyAfterFrames.outOfBounds.filter((entry) => entry.grey),
      wordCount: emptyAfterFrames.words.length,
    }),
  );
  const greyLabel = (await greyGenre.locator(".word-label").textContent()) ?? "";
  const hostGenre = greyLabel.split(",")[0];
  check("a grey genre word is on offer in the empty-start cloud", hostGenre.length > 0, greyLabel);
  await greyGenre.focus();
  await hostPage.keyboard.press("Enter");
  await hostPage.getByRole("list", { name: "Your ideas" }).getByText(hostGenre).waitFor();

  await guestPage.getByLabel("Movie title or exact year").fill("Incep");
  await guestPage.getByRole("option", { name: /^Inception 2010$/ }).waitFor({ timeout: 10_000 });
  await guestPage.getByRole("option", { name: /^Inception 2010$/ }).click();
  await guestPage.getByRole("list", { name: "Your ideas" }).getByText("Inception").waitFor();

  await hostPage
    .locator(".word:not(.is-grey)")
    .filter({ hasText: "Inception" })
    .waitFor({ timeout: 10_000 });
  const votedCount = await hostPage.evaluate(
    () => document.querySelectorAll(".word:not(.is-grey)").length,
  );
  check("the cloud updates live for the other participant", votedCount === 2, `${votedCount}`);
  const cloudCountText = await hostPage.locator(".cloud-count").textContent();
  check(
    "the host sees the room idea count",
    Boolean(cloudCountText?.includes("2 ideas in the cloud")),
    cloudCountText ?? "",
  );

  const inceptionWord = hostPage.getByRole("button", {
    name: /^Inception\s*×1\s*, movie title, suggested by 1 person\. Tap to adopt\.$/,
  });
  await inceptionWord.focus();
  await hostPage.keyboard.press("Enter");
  await hostPage
    .getByRole("button", { name: /^Inception\s*×2\s*, movie title, suggested by 2 people/ })
    .waitFor({ timeout: 10_000 });
  check("tapping a cloud word adopts it from the other participant", true);

  await assertWaitingHeadingOrder(hostPage, "the idea waiting room");
  await runAxe(hostPage, check, "the idea waiting room");

  await hostPage.setViewportSize({ width: 1440, height: 1000 });
  const desktop = await hostPage.evaluate(() => {
    const dock = document.querySelector(".dock")?.getBoundingClientRect();
    const rects = [...document.querySelectorAll(".word:not(.is-grey)")].map((el) =>
      el.getBoundingClientRect(),
    );
    return {
      dockLeft: dock?.left ?? 0,
      votedRight: rects.length ? Math.max(...rects.map((rect) => rect.right)) : 0,
      votedVisible: rects.length > 0 && rects.every((rect) => rect.width > 0),
    };
  });
  check(
    "on PC the cloud floats beside the dock column",
    desktop.votedVisible && desktop.votedRight <= desktop.dockLeft + 16,
    JSON.stringify(desktop),
  );

  await hostPage.setViewportSize({ width: 1440, height: 900 });
  await settle(hostPage);
  await assertCloudHeadClear(hostPage, "1440x900");
  await assertCloudFrameWork(hostPage, check, "desktop 1440x900");
  await assertCloudGeometryOnFreshPage(
    hostContext,
    lobbyId,
    { width: 1440, height: 900 },
    "desktop 1440x900",
  );
  await hostPage.setViewportSize({ width: 1024, height: 768 });
  await settle(hostPage);
  await assertCloudHeadClear(hostPage, "1024x768");
  await hostPage.setViewportSize({ width: 1440, height: 1000 });
  await settle(hostPage);

  const wordRect = (locator) =>
    locator.evaluate((element) => {
      const rect = element.getBoundingClientRect();
      return { x: rect.x, y: rect.y, width: rect.width, height: rect.height };
    });
  const moved = (a, b) =>
    Boolean(a && b) && (Math.hypot(a.x - b.x, a.y - b.y) > 1 || Math.abs(a.width - b.width) > 1);
  const heldWord = hostPage.locator(".word:not(.is-grey)").first();
  const otherWord = hostPage.locator(".word:not(.is-grey)").nth(1);
  let heldPrevious = null;
  let heldStable = false;
  let otherStart = null;
  for (let attempt = 0; attempt < 8 && !heldStable; attempt++) {
    const box = await heldWord.boundingBox();
    if (!box) continue;
    if (attempt === 0) otherStart = await wordRect(otherWord);
    await hostPage.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await hostPage.waitForTimeout(220);
    const current = await wordRect(heldWord);
    if (heldPrevious && !moved(heldPrevious, current)) heldStable = true;
    heldPrevious = current;
  }
  let otherEnd = await wordRect(otherWord);
  for (let wait = 0; wait < 12 && !moved(otherStart, otherEnd); wait++) {
    await hostPage.waitForTimeout(120);
    otherEnd = await wordRect(otherWord);
  }
  await hostPage.mouse.move(10, 10);
  check(
    "hovering a word holds only that word",
    heldStable && moved(otherStart, otherEnd),
    JSON.stringify({ heldPrevious, otherStart, otherEnd }),
  );

  await hostPage.setViewportSize({ width: 390, height: 844 });
  await settle(hostPage);
  await assertCloudHeadClear(hostPage, "390x844");
  const mobile = await hostPage.evaluate(() => {
    const dock = document.querySelector(".dock");
    const dockRect = dock?.getBoundingClientRect();
    const pills = document.querySelector(".person-pills");
    const pillsRect = pills?.getBoundingClientRect();
    const actionbar = document.querySelector(".room-actionbar");
    const invite = document.querySelector(".invite-pill");
    const votedRects = [...document.querySelectorAll(".word:not(.is-grey)")].map((el) =>
      el.getBoundingClientRect(),
    );
    const grey = document.querySelector(".word.is-grey")?.getBoundingClientRect();
    return {
      dockVisible: Boolean(dockRect && dockRect.width > 0 && dockRect.height > 0),
      dockWithinViewport: Boolean(dockRect && dockRect.bottom <= 844 && dockRect.bottom > 0),
      addVisible: Boolean(dock?.querySelector(".title-row .btn")?.getBoundingClientRect().width),
      pillsVisible: Boolean(pillsRect && pillsRect.height > 0),
      actionbarPosition: actionbar ? getComputedStyle(actionbar).position : "",
      inviteVisible: Boolean(invite?.getBoundingClientRect().width),
      votedInBand: Boolean(
        votedRects.length &&
          votedRects.every((rect) => rect.top > 0 && rect.bottom < (dockRect?.top ?? 844)),
      ),
      greyPresent: Boolean(grey && grey.width > 0),
    };
  });
  check(
    "the dock fits on a phone screen",
    mobile.dockVisible && mobile.dockWithinViewport,
    JSON.stringify(mobile),
  );
  check(
    "the title field and Add button are reachable on a phone",
    mobile.addVisible,
    JSON.stringify(mobile),
  );
  check("the player pills are visible on a phone", mobile.pillsVisible, JSON.stringify(mobile));
  check(
    "the action bar stays fixed on a phone",
    mobile.actionbarPosition === "fixed",
    JSON.stringify(mobile),
  );
  check("the invite link stays reachable on a phone", mobile.inviteVisible, JSON.stringify(mobile));
  check(
    "voted words float in the band above the dock on a phone",
    mobile.votedInBand && mobile.greyPresent,
    JSON.stringify(mobile),
  );
  await assertCloudFrameWork(hostPage, check, "mobile 390x844");
  await assertCloudGeometryOnFreshPage(
    hostContext,
    lobbyId,
    { width: 390, height: 844 },
    "mobile 390x844",
  );

  const inceptionMobile = hostPage.getByRole("button", {
    name: /^Inception\s*×2\s*, movie title, suggested by 2 people/,
  });
  await inceptionMobile.waitFor({ timeout: 10_000 });
  const inceptionBox = await inceptionMobile.boundingBox();
  check(
    "cloud words are touch-sized on a phone",
    Boolean(inceptionBox && inceptionBox.width >= 44 && inceptionBox.height >= 40),
    JSON.stringify(inceptionBox),
  );
  const center = await hostPage.evaluate(() => {
    const el = [...document.querySelectorAll(".word")].find((word) =>
      word.textContent.startsWith("Inception"),
    );
    if (!el) return null;
    const rect = el.getBoundingClientRect();
    for (const fx of [0.5, 0.3, 0.7, 0.15, 0.85]) {
      for (const fy of [0.5, 0.3, 0.7]) {
        const x = rect.x + rect.width * fx;
        const y = rect.y + rect.height * fy;
        const at = document.elementFromPoint(x, y);
        if (at && el.contains(at)) return { x, y };
      }
    }
    return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
  });
  check("a drifting word center is available to tap on a phone", center !== null);
  await hostPage.touchscreen.tap(center.x, center.y);
  await hostPage
    .getByRole("button", {
      name: /^Inception\s*×1\s*, movie title, suggested by 1 person\. Tap to adopt\.$/,
    })
    .waitFor({ timeout: 10_000 });
  check("touchscreen tap on a drifting word toggles it on a phone (first attempt)", true);

  const ideasToggle = hostPage.locator(".ideas-toggle");
  await ideasToggle.waitFor({ timeout: 10_000 });
  check(
    "the ideas expander shows the remaining count on a phone",
    (await ideasToggle.getAttribute("aria-label"))?.includes("1 of 3") ?? false,
  );
  await ideasToggle.click();
  check(
    "the ideas expander opens the panel on a phone",
    (await ideasToggle.getAttribute("aria-expanded")) === "true" &&
      (await hostPage.locator(".dock-panel").isVisible()),
  );
  await ideasToggle.click();
  check(
    "the ideas expander collapses the panel on a phone",
    (await ideasToggle.getAttribute("aria-expanded")) === "false" &&
      !(await hostPage.locator(".dock-panel").isVisible()),
  );

  await hostPage.setViewportSize({ width: 1440, height: 1000 });
  await settle(hostPage);
  await assertReducedMotionStill(hostPage, "waiting room");

  await guestPage.getByRole("button", { name: "I'm in" }).click();
  await guestPage
    .getByText(/You're in\./)
    .first()
    .waitFor({ timeout: 10_000 });
  await hostPage.locator(".person-check").first().waitFor({ timeout: 10_000 });
  check("ready state shows as a pill check for the other participant", true);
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
