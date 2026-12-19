export const CLOUD_FRAME_PLAN = {
  cloudFrames: 9,
  injections: {
    2: "scroll-window",
    3: "scroll-document",
    4: "scroll-visualViewport",
    5: "reconcile-window",
    7: "reconcile-visualViewport",
  },
};

const injectionNames = Object.values(CLOUD_FRAME_PLAN.injections);
const scrollInjectionCount = injectionNames.filter((name) => name.startsWith("scroll-")).length;
const reconcileInjectionCount = injectionNames.filter((name) =>
  name.startsWith("reconcile-"),
).length;
const minimumCloudFrames = CLOUD_FRAME_PLAN.cloudFrames;
const minimumPhysicsCloudFrames = CLOUD_FRAME_PLAN.cloudFrames - reconcileInjectionCount;
const restoredInstrumentationKeys = [
  "raf",
  "cancel",
  "createElement",
  "setProperty",
  "rect",
  "clientRects",
  "clientWidth",
  "clientHeight",
  "offsetWidth",
  "offsetHeight",
  "transforms",
  "noteStyles",
  "geometryStyles",
];

export function evaluateCloudFrameWork({ frames, restored }, label) {
  const cloudFrames = frames.filter((frame) => frame.totalWrites > 0);
  const scrollFrames = frames.filter((frame) => frame.injected?.startsWith("scroll-"));
  const reconcileFrames = frames.filter((frame) => frame.injected?.startsWith("reconcile-"));
  const physicsCloudFrames = cloudFrames.filter(
    (frame) => !frame.injected?.startsWith("reconcile-"),
  );
  const transformsById = (frame) =>
    new Map(frame.ids.map((id, index) => [id, frame.transforms[index]]));
  const physicsPairs = [];
  const movedWords = new Set();
  for (let index = 1; index < physicsCloudFrames.length; index += 1) {
    const previous = physicsCloudFrames[index - 1];
    const current = physicsCloudFrames[index];
    const previousById = transformsById(previous);
    const currentById = transformsById(current);
    const commonIds = [...currentById.keys()].filter((id) => previousById.has(id));
    const movedIds = commonIds.filter((id) => currentById.get(id) !== previousById.get(id));
    for (const id of movedIds) movedWords.add(id);
    physicsPairs.push({
      from: previous.timestamp,
      to: current.timestamp,
      injected: current.injected,
      common: commonIds.length,
      moved: movedIds.length,
    });
  }
  const observedPhysicsIds = new Set(physicsCloudFrames.flatMap((frame) => frame.ids));
  const physicsFrameCounts = new Map();
  for (const frame of physicsCloudFrames) {
    for (const id of new Set(frame.ids)) {
      physicsFrameCounts.set(id, (physicsFrameCounts.get(id) ?? 0) + 1);
    }
  }
  const everyWordMoved = [...observedPhysicsIds].every(
    (id) => (physicsFrameCounts.get(id) ?? 0) < 2 || movedWords.has(id),
  );
  const everyPairMoved = physicsPairs.every((pair) => pair.common > 0 && pair.moved > 0);
  const cloudFrameWritesOnce = (frame, index) => {
    if (
      frame.positions <= 0 ||
      frame.unexpectedWrites !== 0 ||
      frame.commonWriteCounts.length === 0
    ) {
      return false;
    }
    const commonIds = frame.commonIds ?? frame.ids;
    if (commonIds.length !== frame.commonWriteCounts.length) return false;
    if (frame.nodesStable) {
      if (frame.commonWriteCounts.length !== frame.positions) return false;
    } else {
      if (!Array.isArray(frame.newIds) || !Array.isArray(frame.newWriteCounts)) return false;
      if (frame.newWriteCounts.length !== frame.newIds.length) return false;
      if (!frame.newWriteCounts.every((writes) => writes === 1)) return false;
    }
    const previous = index > 0 ? frames[index - 1] : null;
    const previousTransforms = previous ? transformsById(previous) : new Map();
    const currentTransforms = transformsById(frame);
    return commonIds.every((id, commonIndex) => {
      const writes = frame.commonWriteCounts[commonIndex];
      if (writes === 1) return true;
      if (writes !== 0) return false;
      const previousTransform = previousTransforms.get(id);
      return previousTransform !== undefined && previousTransform === currentTransforms.get(id);
    });
  };
  return {
    checks: [
      {
        name: `${label} frames without injected invalidation do zero layout reads`,
        ok:
          frames.length >= minimumCloudFrames &&
          frames.every((frame) => frame.injected || frame.layoutReads === 0),
        detail: JSON.stringify({
          sampled: frames.length,
          frames: frames.map((frame) => ({
            timestamp: frame.timestamp,
            injected: frame.injected,
            reads: frame.reads,
          })),
        }),
      },
      {
        name: `${label} injected scroll invalidation frames read layout before writing`,
        ok:
          scrollFrames.length >= scrollInjectionCount &&
          scrollFrames.every(
            (frame) =>
              frame.layoutReads > 0 &&
              frame.readsBeforeWrite > 0 &&
              frame.hasWritten &&
              !frame.readAfterWrite,
          ),
        detail: JSON.stringify({
          scroll: scrollFrames.map((frame) => ({
            timestamp: frame.timestamp,
            injected: frame.injected,
            reads: frame.reads,
            readsBeforeWrite: frame.readsBeforeWrite,
            noteWrites: frame.noteWrites,
            hasWritten: frame.hasWritten,
            readAfterWrite: frame.readAfterWrite,
          })),
        }),
      },
      {
        name: `${label} injected reconcile invalidation frames read geometry before note write or React commit`,
        ok:
          reconcileFrames.length >= reconcileInjectionCount &&
          reconcileFrames.every(
            (frame) =>
              frame.layoutReads > 0 &&
              frame.readsBeforeWrite > 0 &&
              frame.hasWritten &&
              !frame.readAfterWrite &&
              (!frame.hasNote || frame.noteWrites > 0),
          ),
        detail: JSON.stringify({
          reconcile: reconcileFrames.map((frame) => ({
            timestamp: frame.timestamp,
            injected: frame.injected,
            hasNote: frame.hasNote,
            reads: frame.reads,
            readsBeforeWrite: frame.readsBeforeWrite,
            noteWrites: frame.noteWrites,
            hasWritten: frame.hasWritten,
            readAfterWrite: frame.readAfterWrite,
          })),
        }),
      },
      {
        name: `${label} no rendering frame reads layout after any tracked style write`,
        ok: frames.length >= minimumCloudFrames && frames.every((frame) => !frame.readAfterWrite),
        detail: JSON.stringify({
          readAfterWrite: frames
            .filter((frame) => frame.readAfterWrite)
            .map((frame) => ({
              timestamp: frame.timestamp,
              injected: frame.injected,
              reads: frame.reads,
              noteWrites: frame.noteWrites,
            })),
        }),
      },
      {
        name: `${label} every rendering frame writes each observed word transform at most once`,
        ok:
          frames.length >= minimumCloudFrames && frames.every((frame) => frame.maxWriteCount <= 1),
        detail: JSON.stringify({
          sampled: frames.length,
          maxWrites: frames.map((frame) => frame.maxWriteCount),
        }),
      },
      {
        name: `${label} every cloud frame writes every observed word transform exactly once`,
        ok:
          cloudFrames.length >= minimumCloudFrames &&
          cloudFrames.every((frame) => cloudFrameWritesOnce(frame, frames.indexOf(frame))),
        detail: JSON.stringify({
          sampled: cloudFrames.length,
          positions: cloudFrames.map((frame) => frame.positions),
          writes: cloudFrames.map((frame) => frame.commonWriteCounts),
          newWrites: cloudFrames.map((frame) => frame.newWriteCounts),
          unexpected: cloudFrames.map((frame) => frame.unexpectedWrites),
          stableNodes: cloudFrames.map((frame) => frame.nodesStable),
          injected: cloudFrames.map((frame) => frame.injected),
          noteWrites: cloudFrames.map((frame) => frame.noteWrites),
        }),
      },
      {
        name: `${label} every cloud word moves across consecutive physics cloud frames`,
        ok:
          physicsCloudFrames.length >= minimumPhysicsCloudFrames &&
          everyWordMoved &&
          everyPairMoved,
        detail: JSON.stringify({
          sampled: cloudFrames.length,
          physicsFrames: physicsCloudFrames.length,
          skippedReconcile: reconcileFrames.map((frame) => frame.timestamp),
          observedWords: observedPhysicsIds.size,
          movedWords: movedWords.size,
          pairs: physicsPairs,
        }),
      },
      {
        name: `${label} cloud frame instrumentation is restored`,
        ok: restoredInstrumentationKeys.every((key) => restored?.[key] === true),
        detail: JSON.stringify(restored),
      },
    ],
  };
}

export async function assertCloudFrameWork(page, check, label) {
  await page.mouse.move(0, 0);
  await page.waitForTimeout(60);
  const result = await page.evaluate(async (plan) => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    const positions = () => [...document.querySelectorAll(".word-pos")];
    const notes = () => [...document.querySelectorAll(".cloud-empty-note")];
    const originalRaf = window.requestAnimationFrame;
    const originalCancel = window.cancelAnimationFrame;
    const originalCreateElement = Document.prototype.createElement;
    const originalGetRect = Element.prototype.getBoundingClientRect;
    const originalGetClientRects = Element.prototype.getClientRects;
    const originalSetProperty = CSSStyleDeclaration.prototype.setProperty;
    const originalClientWidth = Object.getOwnPropertyDescriptor(Element.prototype, "clientWidth");
    const originalClientHeight = Object.getOwnPropertyDescriptor(Element.prototype, "clientHeight");
    const originalOffsetWidth = Object.getOwnPropertyDescriptor(
      HTMLElement.prototype,
      "offsetWidth",
    );
    const originalOffsetHeight = Object.getOwnPropertyDescriptor(
      HTMLElement.prototype,
      "offsetHeight",
    );
    let currentFrame = null;
    let stopped = false;
    const patchedWordStyles = new Set();
    const patchedWordStyleList = [];
    const patchedNoteStyles = [];
    const noteStyles = new Set();
    const positionIds = new WeakMap();
    let nextPositionId = 1;
    const positionIdOf = (position) => {
      let id = positionIds.get(position);
      if (id === undefined) {
        id = nextPositionId;
        nextPositionId += 1;
        positionIds.set(position, id);
      }
      return id;
    };
    const noteRead = (kind) => {
      if (!currentFrame) return;
      currentFrame.reads.total += 1;
      currentFrame.reads[kind] += 1;
      if (!currentFrame.hasWritten) currentFrame.readsBeforeWrite += 1;
      if (currentFrame.hasWritten) currentFrame.readAfterWrite = true;
    };
    const recordWrite = (style) => {
      if (!currentFrame) return;
      currentFrame.writesByStyle.set(style, (currentFrame.writesByStyle.get(style) ?? 0) + 1);
      currentFrame.hasWritten = true;
    };
    const recordNoteWrite = () => {
      if (!currentFrame) return;
      currentFrame.noteWrites += 1;
      currentFrame.hasWritten = true;
    };
    CSSStyleDeclaration.prototype.setProperty = function (property, value, priority) {
      if (property === "transform" && patchedWordStyles.has(this)) {
        if (currentFrame) currentFrame.manualWrites += 1;
        recordWrite(this);
      } else if ((property === "left" || property === "top") && noteStyles.has(this)) {
        recordNoteWrite();
      }
      return originalSetProperty.call(this, property, value, priority);
    };
    const patchWordStyle = (style) => {
      if (patchedWordStyles.has(style)) return;
      const descriptor = Object.getOwnPropertyDescriptor(style, "transform");
      if (!descriptor) return;
      patchedWordStyles.add(style);
      patchedWordStyleList.push(style);
      Object.defineProperty(style, "transform", {
        configurable: true,
        enumerable: true,
        get() {
          return style.getPropertyValue("transform");
        },
        set(value) {
          recordWrite(style);
          originalSetProperty.call(style, "transform", String(value));
        },
      });
    };
    const patchWordStyles = () => {
      for (const position of positions()) patchWordStyle(position.style);
    };
    Document.prototype.createElement = function (...args) {
      const element = originalCreateElement.apply(this, args);
      if (element instanceof HTMLSpanElement) patchWordStyle(element.style);
      return element;
    };
    const patchNoteStyles = () => {
      for (const note of notes()) {
        const style = note.style;
        noteStyles.add(style);
        for (const property of ["left", "top"]) {
          if (
            patchedNoteStyles.some((entry) => entry.style === style && entry.property === property)
          )
            continue;
          const descriptor = Object.getOwnPropertyDescriptor(style, property);
          if (!descriptor) continue;
          patchedNoteStyles.push({ style, property });
          Object.defineProperty(style, property, {
            configurable: true,
            enumerable: true,
            get() {
              return style.getPropertyValue(property);
            },
            set(value) {
              recordNoteWrite();
              originalSetProperty.call(style, property, String(value));
            },
          });
        }
      }
    };
    patchWordStyles();
    patchNoteStyles();
    Element.prototype.getBoundingClientRect = function (...args) {
      noteRead("rect");
      return originalGetRect.apply(this, args);
    };
    Element.prototype.getClientRects = function (...args) {
      noteRead("clientRects");
      return originalGetClientRects.apply(this, args);
    };
    if (originalClientWidth?.get) {
      Object.defineProperty(Element.prototype, "clientWidth", {
        ...originalClientWidth,
        get() {
          noteRead("clientSize");
          return originalClientWidth.get.call(this);
        },
      });
    }
    if (originalClientHeight?.get) {
      Object.defineProperty(Element.prototype, "clientHeight", {
        ...originalClientHeight,
        get() {
          noteRead("clientSize");
          return originalClientHeight.get.call(this);
        },
      });
    }
    if (originalOffsetWidth?.get) {
      Object.defineProperty(HTMLElement.prototype, "offsetWidth", {
        ...originalOffsetWidth,
        get() {
          noteRead("offsetSize");
          return originalOffsetWidth.get.call(this);
        },
      });
    }
    if (originalOffsetHeight?.get) {
      Object.defineProperty(HTMLElement.prototype, "offsetHeight", {
        ...originalOffsetHeight,
        get() {
          noteRead("offsetSize");
          return originalOffsetHeight.get.call(this);
        },
      });
    }
    const mutatedElements = new Map();
    const mutateElement = (selector, transform) => {
      const element = document.querySelector(selector);
      if (!(element instanceof HTMLElement)) return;
      if (!mutatedElements.has(element)) {
        mutatedElements.set(element, element.getAttribute("style"));
      }
      element.style.setProperty("transition", "none", "important");
      element.style.transform = transform;
    };
    const restoreMutatedElements = () => {
      let restored = true;
      for (const [element, style] of mutatedElements) {
        if (style === null) element.removeAttribute("style");
        else element.setAttribute("style", style);
        if (element.getAttribute("style") !== style) restored = false;
      }
      mutatedElements.clear();
      return restored;
    };
    const desktop = window.matchMedia("(min-width: 1024px)").matches;
    const injections = {
      "scroll-window": () => {
        window.dispatchEvent(new Event("scroll"));
      },
      "scroll-document": () => {
        document.dispatchEvent(new Event("scroll"));
      },
      "scroll-visualViewport": () => {
        window.visualViewport?.dispatchEvent(new Event("scroll"));
      },
      "reconcile-window": () => {
        mutateElement(
          desktop ? ".side-col" : ".dock",
          desktop ? "translateX(20px)" : "translateY(30px)",
        );
        window.dispatchEvent(new Event("resize"));
      },
      "reconcile-visualViewport": () => {
        mutateElement(
          desktop ? ".cloud-head" : ".side-head",
          desktop ? "translateY(-20px)" : "translateY(-30px)",
        );
        window.visualViewport?.dispatchEvent(new Event("resize"));
      },
    };
    const frames = [];
    let cloudFrames = 0;
    let pendingInjection = null;
    const injectionQueue = [];
    let resolveDone = () => {};
    let doneResolved = false;
    const done = new Promise((resolve) => {
      resolveDone = resolve;
    });
    const timeout = setTimeout(() => resolveDone(), 3000);
    const nextInjectionForCloudFrame = (count) => plan.injections[count] ?? null;
    const finalizeFrame = (frame) => {
      if (!frame) return;
      const endPositions = positions();
      const endIds = endPositions.map(positionIdOf);
      const endStyles = endPositions.map((position) => position.style);
      const startIds = frame.startIds;
      const startStyles = frame.startStyles;
      frame.endIds = endIds;
      frame.endTransforms = endPositions.map((position) => position.style.transform);
      frame.nodesStable =
        startIds.length === endIds.length && startIds.every((id, index) => id === endIds[index]);
      const idStyles = new Map();
      for (const [index, id] of startIds.entries()) idStyles.set(id, startStyles[index]);
      for (const [index, id] of endIds.entries()) idStyles.set(id, endStyles[index]);
      const writeCountForId = (id) => frame.writesByStyle.get(idStyles.get(id)) ?? 0;
      const allWrites = [...frame.writesByStyle.values()];
      const observedStyles = new Set([...startStyles, ...endStyles]);
      const commonIds = startIds.filter((id) => endIds.includes(id));
      const commonWriteCounts = commonIds.map(writeCountForId);
      const newIds = endIds.filter((id) => !startIds.includes(id));
      const newWriteCounts = newIds.map(writeCountForId);
      const writeCounts = startIds.map(writeCountForId);
      const unexpectedWrites = [...frame.writesByStyle.keys()].filter(
        (style) => !observedStyles.has(style),
      ).length;
      const totalWrites = allWrites.reduce((sum, count) => sum + count, 0);
      frames.push({
        timestamp: frame.timestamp,
        injected: frame.injected,
        hasNote: frame.hasNote,
        layoutReads: frame.reads.total,
        reads: { ...frame.reads },
        readsBeforeWrite: frame.readsBeforeWrite,
        noteWrites: frame.noteWrites,
        readAfterWrite: frame.readAfterWrite,
        hasWritten: frame.hasWritten,
        positions: startIds.length,
        writeCounts,
        commonWriteCounts,
        maxWriteCount: allWrites.length ? Math.max(...allWrites) : 0,
        totalWrites,
        unexpectedWrites,
        nodesStable: frame.nodesStable,
        ids: endIds,
        startIds,
        endIds,
        commonIds,
        newIds,
        newWriteCounts,
        transforms: frame.endTransforms,
      });
      if (totalWrites > 0) {
        cloudFrames += 1;
        const next = nextInjectionForCloudFrame(cloudFrames);
        if (next) {
          if (next.startsWith("reconcile-") && frame.manualWrites === 0) {
            injectionQueue.push(next);
          } else if (pendingInjection === null && injectionQueue.length === 0) {
            pendingInjection = next;
          } else {
            injectionQueue.push(next);
          }
        }
        if (frame.manualWrites > 0 && pendingInjection === null && injectionQueue.length > 0) {
          pendingInjection = injectionQueue.shift();
        }
        if (
          cloudFrames >= plan.cloudFrames &&
          pendingInjection === null &&
          injectionQueue.length === 0 &&
          !doneResolved
        ) {
          doneResolved = true;
          resolveDone();
        }
      }
    };
    window.requestAnimationFrame = (callback) =>
      originalRaf.call(window, (timestamp) => {
        if (stopped) {
          callback(timestamp);
          return;
        }
        if (!currentFrame || currentFrame.timestamp !== timestamp) {
          if (currentFrame) finalizeFrame(currentFrame);
          if (stopped) {
            callback(timestamp);
            return;
          }
          patchWordStyles();
          patchNoteStyles();
          const injection = pendingInjection;
          pendingInjection = null;
          const startPositions = positions();
          currentFrame = {
            timestamp,
            injected: injection,
            hasNote: notes().length > 0,
            startIds: startPositions.map(positionIdOf),
            startStyles: startPositions.map((position) => position.style),
            reads: { total: 0, rect: 0, clientRects: 0, clientSize: 0, offsetSize: 0 },
            readsBeforeWrite: 0,
            noteWrites: 0,
            writesByStyle: new Map(),
            manualWrites: 0,
            hasWritten: false,
            readAfterWrite: false,
          };
          if (injection) injections[injection]();
        }
        callback(timestamp);
      });
    let restored = null;
    try {
      await done;
    } finally {
      clearTimeout(timeout);
      stopped = true;
      if (currentFrame) {
        finalizeFrame(currentFrame);
        currentFrame = null;
      }
      const geometryStylesRestored = restoreMutatedElements();
      window.requestAnimationFrame = originalRaf;
      window.cancelAnimationFrame = originalCancel;
      Document.prototype.createElement = originalCreateElement;
      CSSStyleDeclaration.prototype.setProperty = originalSetProperty;
      Element.prototype.getBoundingClientRect = originalGetRect;
      Element.prototype.getClientRects = originalGetClientRects;
      if (originalClientWidth) {
        Object.defineProperty(Element.prototype, "clientWidth", originalClientWidth);
      }
      if (originalClientHeight) {
        Object.defineProperty(Element.prototype, "clientHeight", originalClientHeight);
      }
      if (originalOffsetWidth) {
        Object.defineProperty(HTMLElement.prototype, "offsetWidth", originalOffsetWidth);
      }
      if (originalOffsetHeight) {
        Object.defineProperty(HTMLElement.prototype, "offsetHeight", originalOffsetHeight);
      }
      for (const style of patchedWordStyleList) delete style.transform;
      for (const { style, property } of patchedNoteStyles) delete style[property];
      restored = {
        raf: window.requestAnimationFrame === originalRaf,
        cancel: window.cancelAnimationFrame === originalCancel,
        createElement: Document.prototype.createElement === originalCreateElement,
        setProperty: CSSStyleDeclaration.prototype.setProperty === originalSetProperty,
        rect: Element.prototype.getBoundingClientRect === originalGetRect,
        clientRects: Element.prototype.getClientRects === originalGetClientRects,
        clientWidth:
          Object.getOwnPropertyDescriptor(Element.prototype, "clientWidth")?.get ===
          originalClientWidth?.get,
        clientHeight:
          Object.getOwnPropertyDescriptor(Element.prototype, "clientHeight")?.get ===
          originalClientHeight?.get,
        offsetWidth:
          Object.getOwnPropertyDescriptor(HTMLElement.prototype, "offsetWidth")?.get ===
          originalOffsetWidth?.get,
        offsetHeight:
          Object.getOwnPropertyDescriptor(HTMLElement.prototype, "offsetHeight")?.get ===
          originalOffsetHeight?.get,
        transforms: patchedWordStyleList.every((style) => {
          const descriptor = Object.getOwnPropertyDescriptor(style, "transform");
          return (
            Boolean(descriptor && "value" in descriptor) &&
            style.transform === style.getPropertyValue("transform")
          );
        }),
        noteStyles: patchedNoteStyles.every(({ style, property }) => {
          const descriptor = Object.getOwnPropertyDescriptor(style, property);
          return (
            Boolean(descriptor && "value" in descriptor) &&
            style[property] === style.getPropertyValue(property)
          );
        }),
        geometryStyles: geometryStylesRestored,
      };
      window.dispatchEvent(new Event("resize"));
      window.dispatchEvent(new Event("scroll"));
    }
    return { frames, restored };
  }, CLOUD_FRAME_PLAN);
  for (const entry of evaluateCloudFrameWork(result, label).checks) {
    check(entry.name, entry.ok, entry.detail);
  }
}
