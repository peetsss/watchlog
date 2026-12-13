import type { LobbyIdeaKind, WordCloudEntryView } from "../../lib/adapters";

export type CloudWord = {
  key: string;
  kind: LobbyIdeaKind;
  label: string;
  count: number;
  grey: boolean;
};

export type Rect = { x: number; y: number; w: number; h: number };

export type Bounds = { minX: number; minY: number; maxX: number; maxY: number };

export const DESKTOP_QUERY = "(min-width: 1024px)";

export function casefold(value: string): string {
  return value
    .toLowerCase()
    .replace(/ß/g, "ss")
    .replace(/ς/g, "σ")
    .replace(/ﬀ/g, "ff")
    .replace(/ﬁ/g, "fi")
    .replace(/ﬂ/g, "fl")
    .replace(/ﬃ/g, "ffi")
    .replace(/ﬄ/g, "ffl")
    .replace(/[ﬅﬆ]/g, "st")
    .replace(/ſ/g, "s")
    .replace(/µ/g, "μ")
    .replace(/ϑ/g, "θ")
    .replace(/ϕ/g, "φ")
    .replace(/ϰ/g, "κ")
    .replace(/ϱ/g, "ρ")
    .replace(/ϵ/g, "ε");
}

export function serverKey(kind: LobbyIdeaKind, value: string): string {
  const cleaned = value.trim().replace(/\s+/g, " ");
  if (kind === "decade") {
    const longDecade = /^(\d{4})s$/.exec(cleaned);
    if (longDecade) return `decade:${Number(longDecade[1])}`;
    const shortDecade = /^(\d{2})s$/.exec(cleaned);
    if (shortDecade) {
      const short = Number(shortDecade[1]);
      return `decade:${short <= 29 ? 2000 + short : 1900 + short}`;
    }
    if (/^\d{4}$/.test(cleaned)) return `year:${Number(cleaned)}`;
  }
  return `${kind}:${casefold(cleaned)}`;
}

export function isPhoneField(fieldWidth: number): boolean {
  return fieldWidth > 0 && fieldWidth < 520;
}

export function translateTransform(x: number, y: number): string {
  return `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
}

export function greyExited(
  rect: Rect,
  fieldWidth: number,
  fieldHeight: number,
  wasInside: boolean,
): boolean {
  if (!wasInside) return false;
  return (
    rect.x + rect.w < -8 ||
    rect.x > fieldWidth + 8 ||
    rect.y + rect.h < -8 ||
    rect.y > fieldHeight + 8
  );
}

export function hash01(value: string): number {
  let hash = 2166136261;
  for (let index = 0; index < value.length; index++) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return (hash >>> 0) / 4294967295;
}

export function displayLabel(kind: LobbyIdeaKind, label: string, fieldWidth: number): string {
  if (kind !== "title") return label;
  const limit = isPhoneField(fieldWidth) ? 19 : 26;
  return label.length > limit ? `${label.slice(0, limit - 1).trimEnd()}…` : label;
}

export function sortedCloudWords(wordCloud: WordCloudEntryView[]): WordCloudEntryView[] {
  return [...wordCloud].sort((a, b) => b.count - a.count || a.label.localeCompare(b.label));
}

export function topNFor(fieldWidth: number): number {
  if (fieldWidth > 0 && fieldWidth < 420) return 7;
  if (isPhoneField(fieldWidth)) return 9;
  return fieldWidth >= 2000 ? 15 : 12;
}

export function greyTargetFor(fieldWidth: number, fieldHeight: number, pickCount: number): number {
  const phone = isPhoneField(fieldWidth);
  const areaGrey = Math.round(((fieldWidth || 360) * (fieldHeight || 340)) / 90000);
  const maxGrey = phone ? 12 : Math.min(44, Math.max(20, areaGrey));
  const minGrey = phone ? 3 : 5;
  const t = Math.min(1, pickCount / 18);
  return Math.round(maxGrey + (minGrey - maxGrey) * t);
}

export function fontSizeFor(word: CloudWord, fieldWidth: number): number {
  const phone = isPhoneField(fieldWidth);
  if (word.grey) return phone ? 15 : fieldWidth >= 2000 ? 28 : 21;
  const t = 1 - Math.exp(-word.count / 2.5);
  const min = phone ? 15 : 20;
  const max = phone ? 24 : fieldWidth >= 1800 ? 48 : fieldWidth >= 1300 ? 44 : 40;
  return Math.round(min + (max - min) * t);
}

export function estimateSize(
  word: CloudWord,
  fontPx: number,
  fieldWidth: number,
): { w: number; h: number } {
  const label = word.grey ? word.label : displayLabel(word.kind, word.label, fieldWidth);
  const badge = word.grey ? 0 : Math.round(fontPx * 0.95 + 10);
  return {
    w: Math.ceil(label.length * fontPx * 0.54 + fontPx * 0.8 + badge + 20),
    h: Math.ceil(fontPx * 1.05 + 24),
  };
}

export function focusWithRetry(getEl: () => HTMLElement | null): void {
  const attempt = (remaining: number) => {
    const el = getEl();
    if (!el) return;
    el.focus();
    if (document.activeElement !== el && remaining > 0) {
      requestAnimationFrame(() => attempt(remaining - 1));
    }
  };
  requestAnimationFrame(() => attempt(10));
}

export function clampToBounds(rect: Rect, bounds: Bounds): void {
  rect.x = Math.min(Math.max(rect.x, bounds.minX), Math.max(bounds.minX, bounds.maxX - rect.w));
  rect.y = Math.min(Math.max(rect.y, bounds.minY), Math.max(bounds.minY, bounds.maxY - rect.h));
}

export function centralBounds(bounds: Bounds): Bounds {
  const veryWide = bounds.maxX - bounds.minX > 1400;
  const insetX = (bounds.maxX - bounds.minX) * (veryWide ? 0.04 : 0.14);
  const insetY = (bounds.maxY - bounds.minY) * (veryWide ? 0.05 : 0.16);
  return {
    minX: bounds.minX + insetX,
    minY: bounds.minY + insetY,
    maxX: bounds.maxX - insetX,
    maxY: bounds.maxY - insetY,
  };
}

export function rectsOverlap(a: Rect, b: Rect, pad: number): boolean {
  return !(
    a.x + a.w + pad <= b.x ||
    b.x + b.w + pad <= a.x ||
    a.y + a.h + pad <= b.y ||
    b.y + b.h + pad <= a.y
  );
}

export function spawnVelocity(word: CloudWord): { vx: number; vy: number } {
  const angle = hash01(`${word.key}va`) * Math.PI * 2;
  const speed = word.grey ? 9 + hash01(`${word.key}vs`) * 7 : 13 + hash01(`${word.key}vs`) * 9;
  return { vx: Math.cos(angle) * speed, vy: Math.sin(angle) * speed * 0.72 };
}

export type SeparatingRect = Rect & { vx: number; vy: number };

export function separatePair(
  a: SeparatingRect,
  c: SeparatingRect,
  heldA: boolean,
  heldC: boolean,
): void {
  if (heldA && heldC) return;
  const overlapX = Math.min(a.x + a.w, c.x + c.w) - Math.max(a.x, c.x);
  const overlapY = Math.min(a.y + a.h, c.y + c.h) - Math.max(a.y, c.y);
  if (overlapX <= 0 || overlapY <= 0) return;
  const swapVelocity = !heldA && !heldC;
  if (overlapX < overlapY) {
    const dir = a.x < c.x ? -1 : 1;
    if (heldA) c.x -= dir * overlapX;
    else if (heldC) a.x += dir * overlapX;
    else {
      a.x += (dir * overlapX) / 2;
      c.x -= (dir * overlapX) / 2;
    }
    if (swapVelocity) {
      const tmp = a.vx;
      a.vx = c.vx;
      c.vx = tmp;
    }
  } else {
    const dir = a.y < c.y ? -1 : 1;
    if (heldA) c.y -= dir * overlapY;
    else if (heldC) a.y += dir * overlapY;
    else {
      a.y += (dir * overlapY) / 2;
      c.y -= (dir * overlapY) / 2;
    }
    if (swapVelocity) {
      const tmp = a.vy;
      a.vy = c.vy;
      c.vy = tmp;
    }
  }
}

export function spawnPosition(
  word: CloudWord,
  placed: Rect[],
  bounds: Bounds,
  fontPx: number,
  fieldWidth: number,
  obstacle: Rect | null,
): Rect {
  const wideField = bounds.maxX - bounds.minX > 1100;
  const central = centralBounds(bounds);
  const obstacles = obstacle ? [...placed, obstacle] : placed;
  const { w, h } = estimateSize(word, fontPx, fieldWidth);
  let best: Rect | null = null;
  let bestScore = Infinity;
  for (let attempt = 0; attempt < 500; attempt++) {
    const ux = hash01(`${word.key}#${attempt}`);
    const uy = hash01(`${attempt}#${word.key}`);
    const rx = wideField ? ux : (ux + hash01(`${word.key}#${attempt}x`)) / 2;
    const ry = wideField ? uy : (uy + hash01(`${attempt}#${word.key}y`)) / 2;
    const spanX = Math.max(1, central.maxX - w - central.minX);
    const spanY = Math.max(1, central.maxY - h - central.minY);
    const cand: Rect = {
      x: Math.min(
        Math.max(central.minX + rx * spanX, bounds.minX),
        Math.max(bounds.minX, bounds.maxX - w),
      ),
      y: Math.min(
        Math.max(central.minY + ry * spanY, bounds.minY),
        Math.max(bounds.minY, bounds.maxY - h),
      ),
      w,
      h,
    };
    let score = 0;
    for (const other of obstacles) {
      if (rectsOverlap(cand, other, 10)) {
        const overlapX = Math.max(
          0,
          Math.min(cand.x + cand.w, other.x + other.w) - Math.max(cand.x, other.x),
        );
        const overlapY = Math.max(
          0,
          Math.min(cand.y + cand.h, other.y + other.h) - Math.max(cand.y, other.y),
        );
        score += overlapX * overlapY + 1000;
      }
    }
    if (score === 0) return cand;
    if (score < bestScore) {
      bestScore = score;
      best = cand;
    }
  }
  return best ?? { x: bounds.minX, y: bounds.minY, w, h };
}

export function edgeSpawn(
  word: CloudWord,
  fontPx: number,
  fieldWidth: number,
  fieldHeight: number,
  seq: number,
): Rect & { vx: number; vy: number } {
  const est = estimateSize(word, fontPx, fieldWidth);
  const fw = Math.max(1, fieldWidth);
  const fh = Math.max(1, fieldHeight);
  const triY = (hash01(`${word.key}ey${seq}`) + hash01(`${word.key}ey${seq}b`)) / 2;
  const triX = (hash01(`${word.key}ex${seq}`) + hash01(`${word.key}ex${seq}b`)) / 2;
  const edge = seq % 3;
  let x = 0;
  let y = 0;
  if (edge === 0) {
    x = -est.w - 14;
    y = Math.max(40, fh / 2 - est.h / 2 + (triY - 0.5) * Math.max(1, fh - est.h - 80) * 0.8);
  } else if (edge === 1) {
    x = fw + 14;
    y = Math.max(40, fh / 2 - est.h / 2 + (triY - 0.5) * Math.max(1, fh - est.h - 80) * 0.8);
  } else {
    y = fh + 14;
    x = Math.max(10, fw / 2 - est.w / 2 + (triX - 0.5) * Math.max(1, fw - est.w - 20) * 0.8);
  }
  const angle =
    Math.atan2(fh / 2 - (y + est.h / 2), fw / 2 - (x + est.w / 2)) +
    (hash01(`${word.key}ea${seq}`) - 0.5) * 0.9;
  const speed = 9 + hash01(`${word.key}es${seq}`) * 7;
  return { x, y, w: est.w, h: est.h, vx: Math.cos(angle) * speed, vy: Math.sin(angle) * speed };
}

export function kindLabel(kind: LobbyIdeaKind): string {
  if (kind === "genre") return "genre";
  if (kind === "decade") return "decade or year";
  return "movie title";
}
