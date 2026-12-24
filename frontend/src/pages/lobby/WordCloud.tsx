import { type RefObject, useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import type { LobbyIdeaKind, LobbyIdeaView, WordCloudEntryView } from "../../lib/adapters";
import { cx } from "../../lib/cx";
import { IdeaIcon } from "./IdeaIcon";
import {
  type Bounds,
  type CloudWord,
  centralBounds,
  DESKTOP_QUERY,
  displayLabel,
  edgeSpawn,
  estimateSize,
  focusWithRetry,
  fontSizeFor,
  greyTargetFor,
  hash01,
  kindLabel,
  type Rect,
  serverKey,
  settleStaticBody,
  sortedCloudWords,
  spawnPosition,
  spawnVelocity,
  stepCloudBodies,
  topNFor,
  translateTransform,
} from "./word-cloud";

export type ToggleResult = "added" | "removed" | "cap" | "busy";

export type ToggleCall = { result: ToggleResult; settled: Promise<boolean> };

type CloudEntity = CloudWord & {
  x: number;
  y: number;
  w: number;
  h: number;
  vx: number;
  vy: number;
  fontPx: number;
  tilt: number;
  hovered: boolean;
  touched: boolean;
  wasInside: boolean;
};

type CloudEntityView = {
  key: string;
  kind: LobbyIdeaKind;
  label: string;
  fullLabel: string;
  count: number;
  grey: boolean;
  mine: boolean;
  fontPx: number;
  tilt: number;
  tabbable: boolean;
};

type ToggleTarget = { key: string; kind: LobbyIdeaKind; fullLabel: string };

const NOTE_CLEARANCE = 28;
const desktopQuery = typeof window !== "undefined" ? window.matchMedia(DESKTOP_QUERY) : null;
function isDesktop(): boolean {
  return desktopQuery ? desktopQuery.matches : false;
}

function greyPoolFor(
  vocabulary: { genres: string[]; decades: string[] } | undefined,
  cloudNow: WordCloudEntryView[],
  mineNow: LobbyIdeaView[],
) {
  if (!vocabulary) return [];
  const cloudKeys = new Set(cloudNow.map((idea) => idea.normalized));
  const mineKeys = new Set(mineNow.map((idea) => idea.normalized));
  return [
    ...vocabulary.genres.map((value) => ({
      key: serverKey("genre", value),
      kind: "genre" as const,
      label: value,
    })),
    ...vocabulary.decades.map((value) => ({
      key: serverKey("decade", value),
      kind: "decade" as const,
      label: value,
    })),
  ].filter((item) => !cloudKeys.has(item.key) && !mineKeys.has(item.key));
}

function cloudAnnouncement(cloud: WordCloudEntryView[], ideaCount: number): string {
  if (!cloud.length) return "No ideas yet. Be the first to suggest one.";
  const top = sortedCloudWords(cloud)
    .slice(0, 3)
    .map((idea) => `${idea.label}, ${idea.count} ${idea.count === 1 ? "person" : "people"}`)
    .join("; ");
  return `The room has ${ideaCount} ${ideaCount === 1 ? "idea" : "ideas"}. ${top}.`;
}

function measureDockOffset(reserved: {
  dock: RefObject<HTMLElement | null>;
  actionBar: RefObject<HTMLDivElement | null>;
}): number {
  if (isDesktop()) return 0;
  return (
    (reserved.dock.current?.clientHeight || 0) + (reserved.actionBar.current?.clientHeight || 0)
  );
}

type ReservedRefs = {
  heading: RefObject<HTMLElement | null>;
  dock: RefObject<HTMLElement | null>;
  side: RefObject<HTMLDivElement | null>;
  actionBar: RefObject<HTMLDivElement | null>;
  taste: RefObject<HTMLElement | null>;
};

type CloudGeometry = {
  bounds: Bounds & { fw: number; fh: number };
  central: Bounds;
  note: Rect | null;
  noteCenter: { left: string; top: string };
  dockOffset: number;
  fieldWidth: number;
};

function geometryValueChanged(first: number, second: number): boolean {
  return Math.abs(first - second) > 0.5;
}

function rectGeometryChanged(first: Rect | null, second: Rect | null): boolean {
  if (first === null || second === null) return first !== second;
  return (
    geometryValueChanged(first.x, second.x) ||
    geometryValueChanged(first.y, second.y) ||
    geometryValueChanged(first.w, second.w) ||
    geometryValueChanged(first.h, second.h)
  );
}

function geometryChanged(previous: CloudGeometry | null, next: CloudGeometry): boolean {
  if (!previous) return true;
  return (
    geometryValueChanged(previous.bounds.minX, next.bounds.minX) ||
    geometryValueChanged(previous.bounds.minY, next.bounds.minY) ||
    geometryValueChanged(previous.bounds.maxX, next.bounds.maxX) ||
    geometryValueChanged(previous.bounds.maxY, next.bounds.maxY) ||
    geometryValueChanged(previous.bounds.fw, next.bounds.fw) ||
    geometryValueChanged(previous.bounds.fh, next.bounds.fh) ||
    geometryValueChanged(previous.central.minX, next.central.minX) ||
    geometryValueChanged(previous.central.minY, next.central.minY) ||
    geometryValueChanged(previous.central.maxX, next.central.maxX) ||
    geometryValueChanged(previous.central.maxY, next.central.maxY) ||
    geometryValueChanged(previous.dockOffset, next.dockOffset) ||
    rectGeometryChanged(previous.note, next.note)
  );
}

export function WordCloud({
  cloud,
  viewerIdeas,
  ideaCount,
  vocabulary,
  onToggleIdea,
  reserved,
  titleInputRef,
}: {
  cloud: WordCloudEntryView[];
  viewerIdeas: LobbyIdeaView[];
  ideaCount: number;
  vocabulary: { genres: string[]; decades: string[] } | undefined;
  onToggleIdea: (kind: LobbyIdeaKind, label: string, key: string) => ToggleCall;
  reserved: ReservedRefs;
  titleInputRef: RefObject<HTMLInputElement | null>;
}) {
  const fieldRef = useRef<HTMLDivElement | null>(null);
  const headRef = useRef<HTMLDivElement | null>(null);
  const noteRef = useRef<HTMLParagraphElement | null>(null);
  const entitiesRef = useRef(new Map<string, CloudEntity>());
  const geometryRef = useRef<CloudGeometry | null>(null);
  const cloudVisibleRef = useRef(true);
  const posRefs = useRef(new Map<string, HTMLSpanElement>());
  const btnRefs = useRef(new Map<string, HTMLButtonElement>());
  const moreRefs = useRef(new Map<string, HTMLButtonElement>());
  const expandBtnRef = useRef<HTMLButtonElement | null>(null);
  const mineKeysRef = useRef<Set<string>>(new Set());
  const greyQueueRef = useRef<string[] | null>(null);
  const cyclingRef = useRef(false);
  const spawnSeqRef = useRef(0);
  const pendingFocusKeyRef = useRef<string | null>(null);
  const restartLoopRef = useRef<(() => void) | null>(null);
  const pendingGeometryRef = useRef<"none" | "reposition" | "reconcile">("none");
  const animationRunningRef = useRef(false);
  const geometryFrameRef = useRef(0);

  const [views, setViews] = useState<CloudEntityView[]>([]);
  const [expanded, setExpanded] = useState(false);
  const [fieldWidth, setFieldWidth] = useState(0);
  const fieldWidthRef = useRef(0);
  const [dockOffset, setDockOffset] = useState(0);
  const dockOffsetRef = useRef(0);
  const [reducedMotion, setReducedMotion] = useState(
    () => window.matchMedia("(prefers-reduced-motion: reduce)").matches,
  );
  const reducedRef = useRef(reducedMotion);
  reducedRef.current = reducedMotion;
  mineKeysRef.current = new Set(viewerIdeas.map((idea) => idea.normalized));
  const cloudRef = useRef(cloud);
  cloudRef.current = cloud;

  useEffect(() => {
    const query = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setReducedMotion(query.matches);
    update();
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);

  const measureBounds = useCallback(
    (fieldWidth: number): Bounds & { fw: number; fh: number } => {
      const field = fieldRef.current;
      const fw = fieldWidth || 360;
      const fh = field?.clientHeight || 340;
      const minX = 6;
      let minY = 6;
      let maxX = fw - 6;
      let maxY = fh - 6;
      if (field) {
        const fieldRect = field.getBoundingClientRect();
        const headRect = headRef.current?.getBoundingClientRect();
        if (headRect && headRect.height > 0) {
          minY = Math.max(minY, headRect.bottom - fieldRect.top + 12);
        }
        if (isDesktop()) {
          const sideRect = reserved.side.current?.getBoundingClientRect();
          if (sideRect && sideRect.width > 0) {
            maxX = Math.max(minX + 220, sideRect.left - fieldRect.left - 18);
          }
        } else {
          const headingRect = reserved.heading.current?.getBoundingClientRect();
          if (headingRect && headingRect.height > 0) {
            minY = Math.max(minY, headingRect.bottom - fieldRect.top + 14);
          }
          const tasteRect = reserved.taste.current?.getBoundingClientRect();
          if (tasteRect && tasteRect.height > 0) {
            minY = Math.max(minY, tasteRect.bottom - fieldRect.top + 14);
          }
          const dockRect = reserved.dock.current?.getBoundingClientRect();
          if (dockRect && dockRect.height > 0) {
            maxY = dockRect.top - fieldRect.top - 14;
            if (maxY <= minY) maxY = minY + 40;
          }
        }
      }
      return { minX, minY, maxX, maxY, fw, fh };
    },
    [reserved],
  );

  const readGeometry = useCallback((): CloudGeometry => {
    const field = fieldRef.current;
    const fieldWidth = field?.clientWidth || 0;
    const bounds = measureBounds(fieldWidth);
    const centerX = (bounds.minX + bounds.maxX) / 2;
    const centerY = (bounds.minY + bounds.maxY) / 2;
    const noteElement = noteRef.current;
    const noteRect = noteElement
      ? (() => {
          const rect = noteElement.getBoundingClientRect();
          return {
            x: centerX - rect.width / 2 - NOTE_CLEARANCE,
            y: centerY - rect.height / 2 - NOTE_CLEARANCE,
            w: rect.width + NOTE_CLEARANCE * 2,
            h: rect.height + NOTE_CLEARANCE * 2,
          };
        })()
      : null;
    return {
      bounds,
      central: centralBounds(bounds),
      note: noteRect,
      noteCenter: { left: `${centerX}px`, top: `${centerY}px` },
      dockOffset: measureDockOffset(reserved),
      fieldWidth,
    };
  }, [measureBounds, reserved]);

  const applyNoteCenter = useCallback((geometry: CloudGeometry): void => {
    const note = noteRef.current;
    if (!note) return;
    if (note.style.getPropertyValue("left") !== geometry.noteCenter.left) {
      note.style.setProperty("left", geometry.noteCenter.left);
    }
    if (note.style.getPropertyValue("top") !== geometry.noteCenter.top) {
      note.style.setProperty("top", geometry.noteCenter.top);
    }
  }, []);

  const publishGeometry = useCallback((geometry: CloudGeometry): void => {
    geometryRef.current = geometry;
  }, []);

  const refreshGeometry = useCallback((): CloudGeometry => {
    const geometry = readGeometry();
    applyNoteCenter(geometry);
    publishGeometry(geometry);
    return geometry;
  }, [readGeometry, applyNoteCenter, publishGeometry]);

  const repositionEntities = useCallback((geometry: CloudGeometry): void => {
    const reduced = reducedRef.current;
    for (const entity of entitiesRef.current.values()) {
      settleStaticBody(entity, geometry.bounds, geometry.central, geometry.note, reduced);
      const posEl = posRefs.current.get(entity.key);
      if (posEl) posEl.style.setProperty("transform", translateTransform(entity.x, entity.y));
    }
  }, []);

  // biome-ignore lint/correctness/useExhaustiveDependencies: ref objects are stable; resolution reads refs at frame time
  const resolvePendingFocus = useCallback((mineKeys: Set<string>) => {
    const pendingKey = pendingFocusKeyRef.current;
    if (!pendingKey || mineKeys.has(pendingKey)) return;
    pendingFocusKeyRef.current = null;
    const capturedKey = pendingKey;
    requestAnimationFrame(() => {
      if (mineKeysRef.current.has(capturedKey)) return;
      const liveFw = fieldRef.current?.clientWidth || 0;
      const liveRestKeys = new Set(
        sortedCloudWords(cloudRef.current)
          .slice(topNFor(liveFw))
          .map((idea) => idea.normalized),
      );
      const survivedField = entitiesRef.current.has(capturedKey);
      const survivedOverflow = moreRefs.current.has(capturedKey) || liveRestKeys.has(capturedKey);
      const active = document.activeElement;
      const onTapped =
        active === btnRefs.current.get(capturedKey) || active === moreRefs.current.get(capturedKey);
      if (survivedField || survivedOverflow) {
        if (active === document.body || onTapped) {
          focusWithRetry(
            () =>
              btnRefs.current.get(capturedKey) ??
              moreRefs.current.get(capturedKey) ??
              expandBtnRef.current,
          );
        }
        return;
      }
      if (active !== document.body && !onTapped) return;
      const target = [...entitiesRef.current.values()].find(
        (entity) => !entity.grey || entity.wasInside || reducedRef.current,
      );
      if (target) {
        focusWithRetry(() => btnRefs.current.get(target.key) ?? null);
      } else {
        focusWithRetry(() => titleInputRef.current);
      }
    });
  }, []);

  const reconcile = useCallback(
    (providedGeometry?: CloudGeometry) => {
      const cloudNow = cloud;
      const mineNow = viewerIdeas;
      const geometry = providedGeometry ?? refreshGeometry();
      const fw = geometry.fieldWidth;
      const { bounds } = geometry;
      const sorted = sortedCloudWords(cloudNow);
      const top = sorted.slice(0, topNFor(fw));
      const mineKeys = new Set(mineNow.map((idea) => idea.normalized));
      const desired = new Map<string, CloudWord>();
      for (const word of top) {
        desired.set(word.normalized, {
          key: word.normalized,
          kind: word.kind,
          label: word.label,
          count: word.count,
          grey: false,
        });
      }

      const pool = greyPoolFor(vocabulary, cloudNow, mineNow);
      if (pool.length) {
        const poolByKey = new Map(pool.map((item) => [item.key, item]));
        if (!greyQueueRef.current) {
          greyQueueRef.current = pool.map((item) => item.key).sort((a, b) => hash01(a) - hash01(b));
        }
        const entities = entitiesRef.current;
        greyQueueRef.current = greyQueueRef.current.filter(
          (key) => poolByKey.has(key) && !entities.has(key),
        );
        for (const item of pool) {
          if (!greyQueueRef.current.includes(item.key) && !entities.has(item.key)) {
            greyQueueRef.current.push(item.key);
          }
        }
        const onScreenGrey: CloudWord[] = [];
        for (const entity of entities.values()) {
          if (poolByKey.has(entity.key)) {
            onScreenGrey.push({
              key: entity.key,
              kind: entity.kind,
              label: entity.label,
              count: 0,
              grey: true,
            });
          }
        }
        for (const word of onScreenGrey) desired.set(word.key, word);
        const pickCount = new Set(cloudNow.map((idea) => idea.normalized)).size;
        const fill = Math.max(0, greyTargetFor(fw, bounds.fh, pickCount) - onScreenGrey.length);
        for (const key of greyQueueRef.current.slice(0, fill)) {
          const item = poolByKey.get(key);
          if (item) desired.set(key, { ...item, count: 0, grey: true });
        }
      }

      const entities = entitiesRef.current;
      for (const key of [...entities.keys()]) {
        if (!desired.has(key)) entities.delete(key);
      }

      const { central, note } = geometry;
      const placed: Rect[] = [...entities.values()].map((entity) => ({
        x: entity.x,
        y: entity.y,
        w: entity.w,
        h: entity.h,
      }));
      const nextViews: CloudEntityView[] = [];

      for (const item of desired.values()) {
        const fontPx = fontSizeFor(item, fw);
        const est = estimateSize(item, fontPx, fw);
        let entity = entities.get(item.key);
        if (!entity) {
          const useEdge = item.grey && cyclingRef.current;
          let rect: Rect;
          let vel: { vx: number; vy: number };
          if (useEdge) {
            const spawned = edgeSpawn(item, fontPx, bounds.fw, bounds.fh, spawnSeqRef.current++);
            rect = spawned;
            vel = spawned;
          } else {
            rect = spawnPosition(item, placed, bounds, fontPx, fw, note);
            vel = spawnVelocity(item);
          }
          entity = {
            ...item,
            x: rect.x,
            y: rect.y,
            w: est.w,
            h: est.h,
            vx: vel.vx,
            vy: vel.vy,
            fontPx,
            tilt: hash01(`${item.key}tilt`) * 7 - 3.5,
            hovered: false,
            touched: false,
            wasInside: !useEdge,
          };
          entities.set(item.key, entity);
        } else {
          if (fontPx !== entity.fontPx) {
            entity.x += (entity.w - est.w) / 2;
            entity.y += (entity.h - est.h) / 2;
          }
          if (item.grey && !entity.grey) {
            const speed = Math.hypot(entity.vx, entity.vy) || 1;
            entity.vx = (entity.vx / speed) * 11;
            entity.vy = (entity.vy / speed) * 11;
          }
          entity.kind = item.kind;
          entity.label = item.label;
          entity.count = item.count;
          entity.grey = item.grey;
        }
        entity.fontPx = fontPx;
        entity.w = est.w;
        entity.h = est.h;
        settleStaticBody(entity, bounds, central, note, reducedMotion);
        placed.push({ x: entity.x, y: entity.y, w: entity.w, h: entity.h });
        nextViews.push({
          key: entity.key,
          kind: entity.kind,
          label: displayLabel(entity.kind, entity.label, fw),
          fullLabel: entity.label,
          count: entity.count,
          grey: entity.grey,
          mine: mineKeys.has(entity.key),
          fontPx,
          tilt: entity.tilt,
          tabbable: !entity.grey || entity.wasInside,
        });
      }
      resolvePendingFocus(mineKeys);
      if (entities.size > 0) restartLoopRef.current?.();
      const applyViewCommit = () => {
        setViews(nextViews);
        if (fw > 0 && fw !== fieldWidthRef.current) {
          fieldWidthRef.current = fw;
          setFieldWidth(fw);
        }
        if (geometry.dockOffset !== dockOffsetRef.current) {
          dockOffsetRef.current = geometry.dockOffset;
          setDockOffset(geometry.dockOffset);
        }
      };
      if (providedGeometry) flushSync(applyViewCommit);
      else applyViewCommit();
    },
    [cloud, viewerIdeas, vocabulary, refreshGeometry, resolvePendingFocus, reducedMotion],
  );

  useEffect(() => {
    reconcile();
  }, [reconcile]);

  useEffect(() => {
    if (document.fonts?.ready) {
      document.fonts.ready.then(() => reconcile()).catch(() => undefined);
    }
  }, [reconcile]);

  useEffect(() => {
    const run = () => {
      geometryFrameRef.current = 0;
      if (animationRunningRef.current) return;
      const mode = pendingGeometryRef.current;
      if (mode === "none") return;
      pendingGeometryRef.current = "none";
      const previous = geometryRef.current;
      const geometry = refreshGeometry();
      if (mode === "reconcile") {
        if (geometryChanged(previous, geometry)) reconcile(geometry);
      } else {
        repositionEntities(geometry);
      }
    };
    const schedule = (mode: "reposition" | "reconcile") => {
      if (mode === "reconcile") pendingGeometryRef.current = "reconcile";
      else if (pendingGeometryRef.current === "none") pendingGeometryRef.current = "reposition";
      if (animationRunningRef.current || geometryFrameRef.current) return;
      geometryFrameRef.current = requestAnimationFrame(run);
    };
    const invalidateReposition = () => schedule("reposition");
    const invalidateReconcile = () => schedule("reconcile");
    const clearTouched = () => {
      for (const entity of entitiesRef.current.values()) entity.touched = false;
    };
    window.addEventListener("resize", invalidateReconcile);
    window.addEventListener("scroll", invalidateReposition, { passive: true });
    document.addEventListener("scroll", invalidateReposition, { capture: true, passive: true });
    const viewport = window.visualViewport;
    viewport?.addEventListener("resize", invalidateReconcile);
    viewport?.addEventListener("scroll", invalidateReposition);
    window.addEventListener("pointerup", clearTouched);
    window.addEventListener("touchend", clearTouched);

    let observer: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined") {
      observer = new ResizeObserver(invalidateReconcile);
      const targets = [
        fieldRef.current,
        headRef.current,
        reserved.heading.current,
        reserved.side.current,
        reserved.dock.current,
        reserved.actionBar.current,
        reserved.taste.current,
      ];
      for (const target of targets) {
        if (target) observer.observe(target);
      }
    }

    return () => {
      if (geometryFrameRef.current) {
        cancelAnimationFrame(geometryFrameRef.current);
        geometryFrameRef.current = 0;
      }
      pendingGeometryRef.current = "none";
      window.removeEventListener("resize", invalidateReconcile);
      window.removeEventListener("scroll", invalidateReposition);
      document.removeEventListener("scroll", invalidateReposition, { capture: true });
      viewport?.removeEventListener("resize", invalidateReconcile);
      viewport?.removeEventListener("scroll", invalidateReposition);
      window.removeEventListener("pointerup", clearTouched);
      window.removeEventListener("touchend", clearTouched);
      observer?.disconnect();
    };
  }, [refreshGeometry, reconcile, repositionEntities, reserved]);

  useEffect(() => {
    if (reducedMotion) return;
    let disposed = false;
    let raf = 0;
    let last = performance.now();
    let running = false;
    let pageVisible = document.visibilityState !== "hidden";

    const canRun = () => !reducedRef.current && pageVisible && cloudVisibleRef.current;

    const stop = () => {
      if (!running) return;
      running = false;
      animationRunningRef.current = false;
      cancelAnimationFrame(raf);
    };

    const step = (ts: number) => {
      if (disposed) return;
      if (!canRun() || entitiesRef.current.size === 0) {
        running = false;
        animationRunningRef.current = false;
        return;
      }
      const dt = Math.min(0.05, (ts - last) / 1000);
      last = ts;
      let geometry = geometryRef.current;
      if (!geometry) {
        running = false;
        animationRunningRef.current = false;
        return;
      }
      const pending = pendingGeometryRef.current;
      if (pending !== "none") {
        pendingGeometryRef.current = "none";
        const previous = geometry;
        geometry = refreshGeometry();
        if (pending === "reconcile" && geometryChanged(previous, geometry)) {
          reconcile(geometry);
          if (disposed) return;
          if (entitiesRef.current.size === 0) {
            running = false;
            animationRunningRef.current = false;
            return;
          }
          raf = requestAnimationFrame(step);
          return;
        }
      }
      const { bounds, central, note } = geometry;
      const activeElement = document.activeElement;
      const result = stepCloudBodies(
        [...entitiesRef.current.values()],
        bounds,
        central,
        note,
        dt,
        (entity) => {
          if (entity.hovered || entity.touched) return true;
          if (activeElement !== btnRefs.current.get(entity.key)) return false;
          return (
            entity.x < bounds.fw &&
            entity.x + entity.w > 0 &&
            entity.y < bounds.fh &&
            entity.y + entity.h > 0
          );
        },
      );
      if (result.exited.length) {
        cyclingRef.current = true;
        for (const entity of result.exited) {
          entitiesRef.current.delete(entity.key);
          if (greyQueueRef.current) greyQueueRef.current.push(entity.key);
        }
      }
      if (result.exited.length || result.enteredField) {
        reconcile(geometry);
        if (disposed) return;
        if (entitiesRef.current.size === 0) {
          running = false;
          animationRunningRef.current = false;
          return;
        }
        raf = requestAnimationFrame(step);
        return;
      }
      for (const entity of entitiesRef.current.values()) {
        const posEl = posRefs.current.get(entity.key);
        if (posEl) posEl.style.setProperty("transform", translateTransform(entity.x, entity.y));
      }
      if (disposed) return;
      if (entitiesRef.current.size === 0) {
        running = false;
        animationRunningRef.current = false;
        return;
      }
      raf = requestAnimationFrame(step);
    };

    const start = () => {
      if (disposed || running || !canRun() || entitiesRef.current.size === 0) return;
      if (geometryFrameRef.current) {
        cancelAnimationFrame(geometryFrameRef.current);
        geometryFrameRef.current = 0;
      }
      if (!geometryRef.current) {
        refreshGeometry();
        pendingGeometryRef.current = "none";
      }
      running = true;
      animationRunningRef.current = true;
      last = performance.now();
      raf = requestAnimationFrame(step);
    };

    restartLoopRef.current = start;
    const onVisibility = () => {
      pageVisible = document.visibilityState !== "hidden";
      if (pageVisible) start();
      else stop();
    };
    document.addEventListener("visibilitychange", onVisibility);

    let observer: IntersectionObserver | null = null;
    if (typeof IntersectionObserver !== "undefined" && fieldRef.current) {
      observer = new IntersectionObserver((entries) => {
        const entry = entries[entries.length - 1];
        if (!entry) return;
        cloudVisibleRef.current = entry.isIntersecting;
        if (entry.isIntersecting) start();
        else stop();
      });
      observer.observe(fieldRef.current);
    }

    start();
    return () => {
      disposed = true;
      if (restartLoopRef.current === start) restartLoopRef.current = null;
      stop();
      document.removeEventListener("visibilitychange", onVisibility);
      observer?.disconnect();
    };
  }, [refreshGeometry, reconcile, reducedMotion]);

  const fw = fieldWidth || (typeof window !== "undefined" ? window.innerWidth : 360);
  const sorted = sortedCloudWords(cloud);
  const rest = sorted.slice(topNFor(fw));
  const greyCount = views.filter((view) => view.grey).length;
  const distinct = new Set(cloud.map((idea) => idea.normalized)).size;

  const handleToggle = (target: ToggleTarget) => {
    const { result, settled } = onToggleIdea(target.kind, target.fullLabel, target.key);
    if (result === "removed") {
      pendingFocusKeyRef.current = target.key;
      void settled.then((ok) => {
        if (!ok && pendingFocusKeyRef.current === target.key) {
          pendingFocusKeyRef.current = null;
        }
      });
    }
  };

  return (
    <section className="word-cloud" aria-labelledby="cloud-title">
      <div className="cloud-head" ref={headRef}>
        <p className="cloud-title" id="cloud-title">
          From the room
        </p>
        <span className="cloud-count">
          {distinct
            ? `${distinct} ${distinct === 1 ? "idea" : "ideas"} in the cloud${rest.length ? ` · strongest ${topNFor(fw)} shown` : ""}${greyCount ? ` · ${greyCount} grey to try` : ""}`
            : "No ideas yet. Start the cloud."}
        </span>
        <div className="legend">
          <span className="legend-item is-genre">
            <IdeaIcon kind="genre" /> Genre
          </span>
          <span className="legend-item is-decade">
            <IdeaIcon kind="decade" /> Decade / year
          </span>
          <span className="legend-item is-title">
            <IdeaIcon kind="title" /> Title
          </span>
          <span className="legend-item">
            <span className="mine-sample">yours</span> = your idea
          </span>
          <span className="legend-item">×N = people</span>
          {vocabulary ? (
            <span className="legend-item grey-sample">grey = tap to put forward</span>
          ) : null}
        </div>
        <span className="sr-only" role="status" aria-live="polite">
          {cloudAnnouncement(cloud, ideaCount)}
        </span>
      </div>

      <div className="cloud-field" ref={fieldRef}>
        {views.map((view) => {
          const entity = entitiesRef.current.get(view.key);
          return (
            <span
              key={view.key}
              className="word-pos"
              ref={(el) => {
                if (el) posRefs.current.set(view.key, el);
                else posRefs.current.delete(view.key);
              }}
              style={{
                transform: translateTransform(entity?.x ?? 0, entity?.y ?? 0),
                zIndex: view.grey ? 1 : 2,
              }}
            >
              <button
                type="button"
                tabIndex={view.tabbable ? 0 : -1}
                className={cx("word", view.grey && "is-grey", view.mine && "is-mine")}
                data-kind={view.kind}
                data-count={view.count}
                ref={(el) => {
                  if (el) btnRefs.current.set(view.key, el);
                  else btnRefs.current.delete(view.key);
                }}
                style={{ fontSize: `${view.fontPx}px`, ["--tilt" as string]: `${view.tilt}deg` }}
                title={view.label !== view.fullLabel ? view.fullLabel : undefined}
                onClick={() => handleToggle(view)}
                onPointerEnter={() => {
                  const entityNow = entitiesRef.current.get(view.key);
                  if (entityNow) entityNow.hovered = true;
                }}
                onPointerLeave={() => {
                  const entityNow = entitiesRef.current.get(view.key);
                  if (entityNow) entityNow.hovered = false;
                }}
                onPointerDown={() => {
                  const entityNow = entitiesRef.current.get(view.key);
                  if (entityNow) entityNow.touched = true;
                }}
              >
                <IdeaIcon kind={view.kind} />
                <span className="word-label">{view.label}</span>
                {view.grey ? null : <span className="count-badge">×{view.count}</span>}
                <span className="sr-only">
                  {view.grey
                    ? `, ${kindLabel(view.kind)}, not in the cloud yet. Tap to put it forward.`
                    : `, ${kindLabel(view.kind)}${view.label !== view.fullLabel ? ` "${view.fullLabel}"` : ""}, suggested by ${view.count} ${view.count === 1 ? "person" : "people"}${view.mine ? ", including you" : ""}. ${view.mine ? "Tap to remove from your ideas." : "Tap to adopt."}`}
                </span>
              </button>
            </span>
          );
        })}
        {!cloud.length ? (
          <p className="cloud-empty-note" ref={noteRef}>
            Tap a grey genre or decade to start the cloud — or add a title below.
          </p>
        ) : null}
      </div>

      {rest.length ? (
        <div
          className="cloud-more-wrap"
          style={dockOffset ? { bottom: dockOffset + 26 } : undefined}
        >
          <button
            type="button"
            ref={expandBtnRef}
            className="expand-btn"
            aria-expanded={expanded}
            aria-controls="cloud-more"
            onClick={() => setExpanded((value) => !value)}
          >
            {expanded ? "Show fewer ideas" : `Show ${rest.length} more ideas`}
          </button>
          {expanded ? (
            <div className="cloud-more" id="cloud-more">
              {rest.map((idea) => {
                const mine = viewerIdeas.some(
                  (mineIdea) => mineIdea.normalized === idea.normalized,
                );
                return (
                  <button
                    key={idea.normalized}
                    ref={(el) => {
                      if (el) moreRefs.current.set(idea.normalized, el);
                      else moreRefs.current.delete(idea.normalized);
                    }}
                    type="button"
                    className="more-word"
                    data-kind={idea.kind}
                    aria-label={`${idea.label}, ${kindLabel(idea.kind)}, ${idea.count} ${idea.count === 1 ? "person" : "people"}${mine ? ", yours. Tap to remove." : ". Tap to adopt."}`}
                    onClick={() =>
                      handleToggle({ key: idea.normalized, kind: idea.kind, fullLabel: idea.label })
                    }
                  >
                    {displayLabel(idea.kind, idea.label, fw)}{" "}
                    <span aria-hidden="true">×{idea.count}</span>
                  </button>
                );
              })}
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
