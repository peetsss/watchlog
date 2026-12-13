import { type RefObject, useCallback, useEffect, useRef, useState } from "react";
import type { LobbyIdeaKind, LobbyIdeaView, WordCloudEntryView } from "../../lib/adapters";
import { cx } from "../../lib/cx";
import { IdeaIcon } from "./IdeaIcon";
import {
  type Bounds,
  type CloudWord,
  centralBounds,
  clampToBounds,
  DESKTOP_QUERY,
  displayLabel,
  edgeSpawn,
  estimateSize,
  focusWithRetry,
  fontSizeFor,
  greyExited,
  greyTargetFor,
  hash01,
  kindLabel,
  type Rect,
  separatePair,
  serverKey,
  sortedCloudWords,
  spawnPosition,
  spawnVelocity,
  topNFor,
  translateTransform,
} from "./word-cloud";

export type ToggleResult = "added" | "removed" | "cap" | "busy";

export type ToggleCall = { result: ToggleResult; settled: Promise<boolean> };

type Entity = CloudWord & {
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

type EntityView = {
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
};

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
  const entitiesRef = useRef(new Map<string, Entity>());
  const posRefs = useRef(new Map<string, HTMLSpanElement>());
  const btnRefs = useRef(new Map<string, HTMLButtonElement>());
  const moreRefs = useRef(new Map<string, HTMLButtonElement>());
  const expandBtnRef = useRef<HTMLButtonElement | null>(null);
  const mineKeysRef = useRef<Set<string>>(new Set());
  const greyQueueRef = useRef<string[] | null>(null);
  const cyclingRef = useRef(false);
  const spawnSeqRef = useRef(0);
  const pendingFocusKeyRef = useRef<string | null>(null);

  const [views, setViews] = useState<EntityView[]>([]);
  const [expanded, setExpanded] = useState(false);
  const [fieldWidth, setFieldWidth] = useState(0);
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

  const measureBounds = useCallback((): Bounds & { fw: number; fh: number } => {
    const field = fieldRef.current;
    const fw = field?.clientWidth || 360;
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
        const dockRect = reserved.dock.current?.getBoundingClientRect();
        if (dockRect && dockRect.height > 0) {
          maxY = dockRect.top - fieldRect.top - 14;
          if (maxY <= minY) maxY = minY + 40;
        }
      }
    }
    return { minX, minY, maxX, maxY, fw, fh };
  }, [reserved]);

  const noteRect = useCallback((): Rect | null => {
    const field = fieldRef.current;
    const note = noteRef.current;
    if (!field || !note) return null;
    const fieldRect = field.getBoundingClientRect();
    const rect = note.getBoundingClientRect();
    return {
      x: rect.left - fieldRect.left,
      y: rect.top - fieldRect.top,
      w: rect.width,
      h: rect.height,
    };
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
      if (survivedField || survivedOverflow) {
        if (active === document.body) {
          focusWithRetry(
            () =>
              btnRefs.current.get(capturedKey) ??
              moreRefs.current.get(capturedKey) ??
              expandBtnRef.current,
          );
        }
        return;
      }
      const onTapped =
        active === btnRefs.current.get(capturedKey) || active === moreRefs.current.get(capturedKey);
      if (active !== document.body && !onTapped) return;
      const target = [...entitiesRef.current.values()].find(
        (ent) => !ent.grey || ent.wasInside || reducedRef.current,
      );
      if (target) {
        focusWithRetry(() => btnRefs.current.get(target.key) ?? null);
      } else {
        focusWithRetry(() => titleInputRef.current);
      }
    });
  }, []);

  const reconcile = useCallback(() => {
    const field = fieldRef.current;
    const fw = field?.clientWidth || 0;
    const cloudNow = cloud;
    const mineNow = viewerIdeas;
    const bounds = measureBounds();
    if (noteRef.current) {
      noteRef.current.style.left = `${(bounds.minX + bounds.maxX) / 2}px`;
      noteRef.current.style.top = `${(bounds.minY + bounds.maxY) / 2}px`;
    }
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
      for (const ent of entities.values()) {
        if (poolByKey.has(ent.key)) {
          onScreenGrey.push({
            key: ent.key,
            kind: ent.kind,
            label: ent.label,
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

    const central = centralBounds(bounds);
    const note = noteRect();
    const placed: Rect[] = [...entities.values()].map((ent) => ({
      x: ent.x,
      y: ent.y,
      w: ent.w,
      h: ent.h,
    }));
    const nextViews: EntityView[] = [];

    for (const item of desired.values()) {
      const fontPx = fontSizeFor(item, fw);
      const est = estimateSize(item, fontPx, fw);
      let ent = entities.get(item.key);
      if (!ent) {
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
        ent = {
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
        entities.set(item.key, ent);
      } else {
        if (fontPx !== ent.fontPx) {
          ent.x += (ent.w - est.w) / 2;
          ent.y += (ent.h - est.h) / 2;
        }
        if (item.grey && !ent.grey) {
          const speed = Math.hypot(ent.vx, ent.vy) || 1;
          ent.vx = (ent.vx / speed) * 11;
          ent.vy = (ent.vy / speed) * 11;
        }
        ent.kind = item.kind;
        ent.label = item.label;
        ent.count = item.count;
        ent.grey = item.grey;
      }
      ent.fontPx = fontPx;
      ent.w = est.w;
      ent.h = est.h;
      if (!ent.grey) clampToBounds(ent, central);
      if (reducedMotion) {
        ent.wasInside = true;
        if (ent.grey) clampToBounds(ent, bounds);
      }
      placed.push({ x: ent.x, y: ent.y, w: ent.w, h: ent.h });
      nextViews.push({
        key: ent.key,
        kind: ent.kind,
        label: displayLabel(ent.kind, ent.label, fw),
        fullLabel: ent.label,
        count: ent.count,
        grey: ent.grey,
        mine: mineKeys.has(ent.key),
        fontPx,
        tilt: ent.tilt,
        tabbable: !ent.grey || ent.wasInside,
      });
    }
    resolvePendingFocus(mineKeys);
    setViews(nextViews);
    if (fw > 0 && fw !== fieldWidth) setFieldWidth(fw);
    const dockOffsetNow = measureDockOffset(reserved);
    if (dockOffsetNow !== dockOffsetRef.current) {
      dockOffsetRef.current = dockOffsetNow;
      setDockOffset(dockOffsetNow);
    }
  }, [
    cloud,
    viewerIdeas,
    vocabulary,
    measureBounds,
    noteRect,
    resolvePendingFocus,
    reserved,
    reducedMotion,
    fieldWidth,
  ]);

  useEffect(() => {
    reconcile();
  }, [reconcile]);

  useEffect(() => {
    if (document.fonts?.ready) {
      document.fonts.ready.then(() => reconcile()).catch(() => undefined);
    }
  }, [reconcile]);

  useEffect(() => {
    const onResize = () => reconcile();
    window.addEventListener("resize", onResize);
    const clearTouched = () => {
      for (const ent of entitiesRef.current.values()) ent.touched = false;
    };
    window.addEventListener("pointerup", clearTouched);
    window.addEventListener("touchend", clearTouched);
    return () => {
      window.removeEventListener("resize", onResize);
      window.removeEventListener("pointerup", clearTouched);
      window.removeEventListener("touchend", clearTouched);
    };
  }, [reconcile]);

  // biome-ignore lint/correctness/useExhaustiveDependencies: rAF loop reads layout refs each frame; callbacks in deps re-create it when their inputs change
  useEffect(() => {
    let raf = 0;
    let last = performance.now();
    const step = (ts: number) => {
      const dt = Math.min(0.05, (ts - last) / 1000);
      last = ts;
      if (!isDesktop()) {
        const dh = measureDockOffset(reserved);
        if (dh > 0 && dh !== dockOffsetRef.current) {
          dockOffsetRef.current = dh;
          setDockOffset(dh);
        }
      }
      if (reducedRef.current && entitiesRef.current.size) {
        const bounds = measureBounds();
        const central = centralBounds(bounds);
        for (const ent of entitiesRef.current.values()) {
          if (ent.grey) clampToBounds(ent, bounds);
          else clampToBounds(ent, central);
          const posEl = posRefs.current.get(ent.key);
          if (posEl) posEl.style.transform = translateTransform(ent.x, ent.y);
        }
      } else if (!reducedRef.current && entitiesRef.current.size) {
        const bounds = measureBounds();
        const central = centralBounds(bounds);
        const note = noteRect();
        const held = (ent: Entity) => {
          if (ent.hovered || ent.touched) return true;
          if (document.activeElement !== btnRefs.current.get(ent.key)) return false;
          return ent.x < bounds.fw && ent.x + ent.w > 0 && ent.y < bounds.fh && ent.y + ent.h > 0;
        };
        const exited: Entity[] = [];
        let enteredField = false;
        for (const ent of entitiesRef.current.values()) {
          if (held(ent)) {
            if (ent.grey) {
              clampToBounds(ent, { minX: 0, minY: 0, maxX: bounds.fw, maxY: bounds.fh });
            } else {
              clampToBounds(ent, central);
            }
            const heldPos = posRefs.current.get(ent.key);
            if (heldPos) heldPos.style.transform = translateTransform(ent.x, ent.y);
            continue;
          }
          ent.x += ent.vx * dt;
          ent.y += ent.vy * dt;
          if (ent.grey) {
            const inside =
              ent.x < bounds.fw && ent.x + ent.w > 0 && ent.y < bounds.fh && ent.y + ent.h > 0;
            if (inside && !ent.wasInside) enteredField = true;
            if (inside) ent.wasInside = true;
            if (greyExited(ent, bounds.fw, bounds.fh, ent.wasInside)) {
              exited.push(ent);
              continue;
            }
          } else {
            if (ent.x < central.minX) {
              ent.x = central.minX;
              ent.vx = Math.abs(ent.vx);
            }
            if (ent.y < central.minY) {
              ent.y = central.minY;
              ent.vy = Math.abs(ent.vy);
            }
            if (ent.x > central.maxX - ent.w) {
              ent.x = Math.max(central.minX, central.maxX - ent.w);
              ent.vx = -Math.abs(ent.vx);
            }
            if (ent.y > central.maxY - ent.h) {
              ent.y = Math.max(central.minY, central.maxY - ent.h);
              ent.vy = -Math.abs(ent.vy);
            }
          }
          if (note) {
            const overlapX = Math.min(ent.x + ent.w, note.x + note.w) - Math.max(ent.x, note.x);
            const overlapY = Math.min(ent.y + ent.h, note.y + note.h) - Math.max(ent.y, note.y);
            if (overlapX > 0 && overlapY > 0) {
              const entCx = ent.x + ent.w / 2;
              const noteCx = note.x + note.w / 2;
              const entCy = ent.y + ent.h / 2;
              const noteCy = note.y + note.h / 2;
              if (overlapX < overlapY) {
                ent.x = entCx < noteCx ? note.x - ent.w : note.x + note.w;
                ent.vx = entCx < noteCx ? -Math.abs(ent.vx) : Math.abs(ent.vx);
              } else {
                ent.y = entCy < noteCy ? note.y - ent.h : note.y + note.h;
                ent.vy = entCy < noteCy ? -Math.abs(ent.vy) : Math.abs(ent.vy);
              }
            }
          }
          const posEl = posRefs.current.get(ent.key);
          if (posEl) posEl.style.transform = translateTransform(ent.x, ent.y);
        }
        const ents = [...entitiesRef.current.values()];
        for (let pass = 0; pass < 2; pass++) {
          for (let i = 0; i < ents.length; i++) {
            for (let j = i + 1; j < ents.length; j++) {
              const a = ents[i];
              const c = ents[j];
              separatePair(a, c, held(a), held(c));
              for (const ent of [a, c]) {
                if (!ent.grey) clampToBounds(ent, central);
                const posEl = posRefs.current.get(ent.key);
                if (posEl) posEl.style.transform = translateTransform(ent.x, ent.y);
              }
            }
          }
        }
        if (exited.length || enteredField) {
          if (exited.length) {
            cyclingRef.current = true;
            for (const ent of exited) {
              entitiesRef.current.delete(ent.key);
              if (greyQueueRef.current) greyQueueRef.current.push(ent.key);
            }
          }
          reconcile();
        }
      }
      raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [measureBounds, noteRect, reconcile]);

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
    <div className="word-cloud">
      <div className="cloud-head" ref={headRef}>
        <h2 id="cloud-title">From the room</h2>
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
          const ent = entitiesRef.current.get(view.key);
          return (
            <span
              key={view.key}
              className="word-pos"
              ref={(el) => {
                if (el) posRefs.current.set(view.key, el);
                else posRefs.current.delete(view.key);
              }}
              style={{
                transform: translateTransform(ent?.x ?? 0, ent?.y ?? 0),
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
                  const entNow = entitiesRef.current.get(view.key);
                  if (entNow) entNow.hovered = true;
                }}
                onPointerLeave={() => {
                  const entNow = entitiesRef.current.get(view.key);
                  if (entNow) entNow.hovered = false;
                }}
                onPointerDown={() => {
                  const entNow = entitiesRef.current.get(view.key);
                  if (entNow) entNow.touched = true;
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
    </div>
  );
}
