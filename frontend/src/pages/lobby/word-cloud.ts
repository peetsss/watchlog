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
  return `translate(${x.toFixed(2)}px, ${y.toFixed(2)}px)`;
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

export type CloudBody = Rect & {
  vx: number;
  vy: number;
  grey: boolean;
  wasInside: boolean;
};

type PushSide = "left" | "right" | "top" | "bottom";

function applyPushSide(body: SeparatingRect, note: Rect, side: PushSide): void {
  if (side === "left") {
    body.x = note.x - body.w;
    body.vx = -Math.abs(body.vx);
  } else if (side === "right") {
    body.x = note.x + note.w;
    body.vx = Math.abs(body.vx);
  } else if (side === "top") {
    body.y = note.y - body.h;
    body.vy = -Math.abs(body.vy);
  } else {
    body.y = note.y + note.h;
    body.vy = Math.abs(body.vy);
  }
}

function insideBounds(rect: Rect, bounds: Bounds): boolean {
  const epsilon = 0.001;
  return (
    rect.x >= bounds.minX - epsilon &&
    rect.y >= bounds.minY - epsilon &&
    rect.x + rect.w <= bounds.maxX + epsilon &&
    rect.y + rect.h <= bounds.maxY + epsilon
  );
}

function overlapsRect(rect: Rect, note: Rect): boolean {
  return (
    rect.x < note.x + note.w &&
    rect.x + rect.w > note.x &&
    rect.y < note.y + note.h &&
    rect.y + rect.h > note.y
  );
}

export type PushBounds = Bounds & { fw?: number; fh?: number };

function sideFitsBounds(body: SeparatingRect, note: Rect, side: PushSide, bounds: Bounds): boolean {
  const candidate = {
    x: body.x,
    y: body.y,
    w: body.w,
    h: body.h,
    vx: body.vx,
    vy: body.vy,
  };
  applyPushSide(candidate, note, side);
  clampToBounds(candidate, bounds);
  return insideBounds(candidate, bounds) && !overlapsRect(candidate, note);
}

export function pushOutOfNote(body: SeparatingRect, note: Rect | null, bounds?: PushBounds): void {
  if (!note) return;
  const overlapX = Math.min(body.x + body.w, note.x + note.w) - Math.max(body.x, note.x);
  const overlapY = Math.min(body.y + body.h, note.y + note.h) - Math.max(body.y, note.y);
  if (overlapX <= 0 || overlapY <= 0) return;
  const bodyCenterX = body.x + body.w / 2;
  const noteCenterX = note.x + note.w / 2;
  const bodyCenterY = body.y + body.h / 2;
  const noteCenterY = note.y + note.h / 2;
  const horizontalFirst = overlapX < overlapY;
  const leftFirst = bodyCenterX < noteCenterX;
  const topFirst = bodyCenterY < noteCenterY;
  const preferred: PushSide = horizontalFirst
    ? leftFirst
      ? "left"
      : "right"
    : topFirst
      ? "top"
      : "bottom";
  if (!bounds) {
    applyPushSide(body, note, preferred);
    return;
  }
  const horizontalSides: PushSide[] = leftFirst ? ["left", "right"] : ["right", "left"];
  const verticalSides: PushSide[] = topFirst ? ["top", "bottom"] : ["bottom", "top"];
  const sides = horizontalFirst
    ? [...horizontalSides, ...verticalSides]
    : [...verticalSides, ...horizontalSides];
  for (const side of sides) {
    if (sideFitsBounds(body, note, side, bounds)) {
      applyPushSide(body, note, side);
      clampToBounds(body, bounds);
      return;
    }
  }
  if (bounds.fw && bounds.fh) {
    const field = { minX: 0, minY: 0, maxX: bounds.fw, maxY: bounds.fh };
    for (const side of sides) {
      if (sideFitsBounds(body, note, side, field)) {
        applyPushSide(body, note, side);
        clampToBounds(body, field);
        return;
      }
    }
  }
  applyPushSide(body, note, preferred);
  clampToBounds(body, bounds);
}

export function settleStaticBody(
  body: CloudBody,
  bounds: Bounds,
  central: Bounds,
  note: Rect | null,
  reduced: boolean,
): void {
  if (!body.grey) clampToBounds(body, central);
  if (reduced) {
    body.wasInside = true;
    if (body.grey) clampToBounds(body, bounds);
  }
  pushOutOfNote(body, note, body.grey ? bounds : central);
}

export type CloudStepResult<T extends CloudBody> = {
  exited: T[];
  enteredField: boolean;
};

export function stepCloudBodies<T extends CloudBody>(
  bodies: T[],
  bounds: { fw: number; fh: number },
  central: Bounds,
  note: Rect | null,
  dt: number,
  isHeld: (body: T) => boolean,
): CloudStepResult<T> {
  const exited: T[] = [];
  const heldFlags = new Map<T, boolean>();
  const held = (body: T) => {
    const cached = heldFlags.get(body);
    if (cached !== undefined) return cached;
    const value = isHeld(body);
    heldFlags.set(body, value);
    return value;
  };
  let enteredField = false;
  const fieldBounds = { minX: 0, minY: 0, maxX: bounds.fw, maxY: bounds.fh };

  for (const body of bodies) {
    if (held(body)) {
      if (body.grey) clampToBounds(body, fieldBounds);
      else clampToBounds(body, central);
      pushOutOfNote(body, note, body.grey ? fieldBounds : central);
      continue;
    }
    body.x += body.vx * dt;
    body.y += body.vy * dt;
    if (body.grey) {
      const inside =
        body.x < bounds.fw && body.x + body.w > 0 && body.y < bounds.fh && body.y + body.h > 0;
      if (inside && !body.wasInside) enteredField = true;
      if (inside) body.wasInside = true;
      if (greyExited(body, bounds.fw, bounds.fh, body.wasInside)) {
        exited.push(body);
        continue;
      }
    } else {
      if (body.x < central.minX) {
        body.x = central.minX;
        body.vx = Math.abs(body.vx);
      }
      if (body.y < central.minY) {
        body.y = central.minY;
        body.vy = Math.abs(body.vy);
      }
      if (body.x > central.maxX - body.w) {
        body.x = Math.max(central.minX, central.maxX - body.w);
        body.vx = -Math.abs(body.vx);
      }
      if (body.y > central.maxY - body.h) {
        body.y = Math.max(central.minY, central.maxY - body.h);
        body.vy = -Math.abs(body.vy);
      }
    }
    pushOutOfNote(body, note, body.grey ? fieldBounds : central);
  }

  const active = exited.length ? bodies.filter((body) => !exited.includes(body)) : bodies;
  for (let pass = 0; pass < 2; pass++) {
    for (let i = 0; i < active.length; i++) {
      for (let j = i + 1; j < active.length; j++) {
        const first = active[i];
        const second = active[j];
        separatePair(first, second, held(first), held(second));
      }
    }
  }
  for (const body of active) {
    if (!body.grey) clampToBounds(body, central);
    pushOutOfNote(body, note, body.grey ? fieldBounds : central);
  }
  return { exited, enteredField };
}

export function separatePair(
  first: SeparatingRect,
  second: SeparatingRect,
  heldFirst: boolean,
  heldSecond: boolean,
): void {
  if (heldFirst && heldSecond) return;
  const overlapX = Math.min(first.x + first.w, second.x + second.w) - Math.max(first.x, second.x);
  const overlapY = Math.min(first.y + first.h, second.y + second.h) - Math.max(first.y, second.y);
  if (overlapX <= 0 || overlapY <= 0) return;
  const swapVelocity = !heldFirst && !heldSecond;
  if (overlapX < overlapY) {
    const direction = first.x < second.x ? -1 : 1;
    if (heldFirst) second.x -= direction * overlapX;
    else if (heldSecond) first.x += direction * overlapX;
    else {
      first.x += (direction * overlapX) / 2;
      second.x -= (direction * overlapX) / 2;
    }
    if (swapVelocity) {
      const velocity = first.vx;
      first.vx = second.vx;
      second.vx = velocity;
    }
  } else {
    const direction = first.y < second.y ? -1 : 1;
    if (heldFirst) second.y -= direction * overlapY;
    else if (heldSecond) first.y += direction * overlapY;
    else {
      first.y += (direction * overlapY) / 2;
      second.y -= (direction * overlapY) / 2;
    }
    if (swapVelocity) {
      const velocity = first.vy;
      first.vy = second.vy;
      second.vy = velocity;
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
    const unitX = hash01(`${word.key}#${attempt}`);
    const unitY = hash01(`${attempt}#${word.key}`);
    const ratioX = wideField ? unitX : (unitX + hash01(`${word.key}#${attempt}x`)) / 2;
    const ratioY = wideField ? unitY : (unitY + hash01(`${attempt}#${word.key}y`)) / 2;
    const spanX = Math.max(1, central.maxX - w - central.minX);
    const spanY = Math.max(1, central.maxY - h - central.minY);
    const candidate: Rect = {
      x: Math.min(
        Math.max(central.minX + ratioX * spanX, bounds.minX),
        Math.max(bounds.minX, bounds.maxX - w),
      ),
      y: Math.min(
        Math.max(central.minY + ratioY * spanY, bounds.minY),
        Math.max(bounds.minY, bounds.maxY - h),
      ),
      w,
      h,
    };
    let score = 0;
    for (const other of obstacles) {
      if (rectsOverlap(candidate, other, 10)) {
        const overlapX = Math.max(
          0,
          Math.min(candidate.x + candidate.w, other.x + other.w) - Math.max(candidate.x, other.x),
        );
        const overlapY = Math.max(
          0,
          Math.min(candidate.y + candidate.h, other.y + other.h) - Math.max(candidate.y, other.y),
        );
        score += overlapX * overlapY + 1000;
      }
    }
    if (score === 0) return candidate;
    if (score < bestScore) {
      bestScore = score;
      best = candidate;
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
