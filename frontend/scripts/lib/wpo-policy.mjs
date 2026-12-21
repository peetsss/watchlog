import mediaPolicy from "../../src/lib/media-policy.json" with { type: "json" };

export const LCP_TARGET_MS = 2500;
export const CLS_TARGET = 0.05;
export const FPS_TARGET = 55;

function moduleScriptSrcs(html) {
  const scriptTags = [...html.matchAll(/<script\b[^>]*>/gi)].map((match) => match[0]);
  return scriptTags
    .filter((tag) => /\btype=["']module["']/i.test(tag))
    .map((tag) => /\bsrc=["']([^"']+)["']/i.exec(tag)?.[1] ?? null)
    .filter((src) => src !== null);
}

export function evaluateProductionShell({
  origin = "http://localhost:8000",
  html = "",
  status = 200,
  ok = true,
  networkError = null,
} = {}) {
  const base = origin.replace(/\/+$/, "");
  if (networkError) {
    return {
      ok: false,
      entryScript: null,
      error: `Production build guard failed: GET ${base}/ did not answer from an API-served build: ${networkError}`,
    };
  }
  if (!ok) {
    return {
      ok: false,
      entryScript: null,
      error: `Production build guard failed: GET ${base}/ returned HTTP ${status}. Serve the built SPA from the API, not the Vite dev server.`,
    };
  }
  const moduleScripts = moduleScriptSrcs(html);
  const devShell = moduleScripts.find((src) => /^\/src\//.test(src)) ?? null;
  const builtAsset = moduleScripts.find((src) => /^\/assets\/[^/]+-[^/]+\.js$/.test(src)) ?? null;
  if (devShell || !builtAsset) {
    return {
      ok: false,
      entryScript: null,
      error: `Production build guard failed: expected the built SPA module script under /assets/ with a hashed filename, found ${devShell ?? (moduleScripts.join(", ") || "no module script")}. Serve the built SPA (npm run build) from the API instead of the Vite dev shell.`,
    };
  }
  return { ok: true, entryScript: builtAsset, error: null };
}

function positiveFinite(value) {
  return Number.isFinite(value) && value > 0;
}

export function chooseScrollTarget({ lobbyShellRangePx, documentRangePx } = {}) {
  if (positiveFinite(lobbyShellRangePx)) return "lobby-shell";
  if (positiveFinite(documentRangePx)) return "document";
  return null;
}

function nextScrollOffset(current, rangePx) {
  if (!positiveFinite(rangePx)) return 0;
  const step = Math.min(12, rangePx);
  const next = current + step;
  return next > rangePx ? 0 : next;
}

export function scrollOffsetsForRange(rangePx, maxFrames) {
  const frames = Number.isFinite(maxFrames) ? Math.max(0, Math.floor(maxFrames)) : 0;
  const offsets = [];
  let current = 0;
  for (let index = 0; index < frames; index += 1) {
    current = nextScrollOffset(current, rangePx);
    offsets.push(current);
  }
  return offsets;
}

export function scrollPassVerified(scroll) {
  return Boolean(
    scroll &&
      Number.isFinite(scroll.scrollRangePx) &&
      scroll.scrollRangePx > 0 &&
      Number.isFinite(scroll.scrollDeltaPx) &&
      scroll.scrollDeltaPx > 0,
  );
}

export function missesTargets(route, measured) {
  if (!measured) return true;
  if (!Number.isFinite(measured.lcpMs) || measured.lcpMs <= 0 || measured.lcpMs > LCP_TARGET_MS) {
    return true;
  }
  if (!Number.isFinite(measured.cls) || measured.cls < 0 || measured.cls > CLS_TARGET) {
    return true;
  }
  if ((measured.originalUrls?.length ?? 0) > 0) return true;
  if (!route.fps) return false;
  const idleFps = measured.fps?.idle?.medianFps;
  if (!Number.isFinite(idleFps) || idleFps < FPS_TARGET) return true;
  const scroll = measured.fps.scroll;
  if (!scroll || !Number.isFinite(scroll.medianFps) || scroll.medianFps < FPS_TARGET) {
    return true;
  }
  return !scrollPassVerified(scroll);
}

export function selectAttemptResult(measurements, misses) {
  const samples = [];
  let chosenAttempt = null;
  let measured = measurements[0] ?? null;
  for (const [index, measurement] of measurements.entries()) {
    const attempt = index + 1;
    const missed = Boolean(misses(measurement));
    samples.push({ attempt, status: missed ? "failed" : "chosen", ...measurement });
    if (!missed && chosenAttempt === null) {
      chosenAttempt = attempt;
      measured = measurement;
    }
  }
  return { attempts: samples.length, chosenAttempt, measured, samples };
}

const POSTER_CONTEXTS = new Set([
  "movie-poster",
  "reel-poster",
  "reel-bg",
  "premiere-poster",
  "premiere-winner-poster",
]);
const PRIORITY_POSTER_CONTEXTS = new Set([
  "movie-poster",
  "reel-poster",
  "premiere-poster",
  "premiere-winner-poster",
]);

function priorityPosterLimit(routeKey, context) {
  const limits = mediaPolicy.priorityPosterLimits[routeKey];
  return limits?.[context] ?? 0;
}

function isPriorityPosterImage(image, routeKey) {
  return (
    Boolean(routeKey) &&
    PRIORITY_POSTER_CONTEXTS.has(image?.context) &&
    image.loading === "eager" &&
    image.fetchPriority === "high" &&
    priorityPosterLimit(routeKey, image.context) > 0
  );
}

export function allowsBackdropPreload(routeKey) {
  return routeKey === "lobby-final" || routeKey === "lobby-winner";
}

export function isIndexableWpoRoute(routeKey) {
  return ["home", "group", "auth", "about"].includes(routeKey);
}

function isBackdropLcp(lcpEntry) {
  return (
    lcpEntry?.tag === "IMG" && String(lcpEntry.className ?? "").includes("room-backdrop-image")
  );
}

export function preloadPolicyResult({
  routeKey,
  preloadLinks = [],
  strayPreloads = [],
  lcpEntry = null,
  lcpPreloaded = false,
} = {}) {
  const backdropAllowed = allowsBackdropPreload(routeKey);
  const lcpIsBackdrop = isBackdropLcp(lcpEntry);
  const ok = backdropAllowed
    ? preloadLinks.length > 0 &&
      strayPreloads.length === 0 &&
      lcpIsBackdrop &&
      Boolean(lcpPreloaded)
    : preloadLinks.length === 0 && strayPreloads.length === 0;
  return { ok, allowsBackdropPreload: backdropAllowed, lcpIsBackdrop };
}

function allowPriorityPoster(image, routeKey, counts) {
  if (!isPriorityPosterImage(image, routeKey)) return false;
  const limit = priorityPosterLimit(routeKey, image.context);
  const used = counts.get(image.context) ?? 0;
  if (used >= limit) return false;
  counts.set(image.context, used + 1);
  return true;
}

export function eagerImagePolicyResult({
  routeKey = null,
  lcpEntry = null,
  eagerImages = [],
} = {}) {
  const lcpImageSrc = lcpEntry?.tag === "IMG" ? lcpEntry.src : null;
  const counts = new Map();
  const offLcpEager = eagerImages.filter((image) => {
    if (lcpImageSrc && image.src === lcpImageSrc) return false;
    return !allowPriorityPoster(image, routeKey, counts);
  });
  return { ok: offLcpEager.length === 0, lcpImageSrc, offLcpEager };
}

export function imagePriorityPolicyResult({ routeKey, images = [] } = {}) {
  const allowedBackdrop = (image) =>
    allowsBackdropPreload(routeKey) && image.context === "room-backdrop-image";
  const counts = new Map();
  const disallowedPriority = images.filter((image) => {
    if (allowedBackdrop(image)) return false;
    if (allowPriorityPoster(image, routeKey, counts)) return false;
    return image.loading !== "lazy" || image.fetchPriority !== "low";
  });
  const posterImages = images.filter((image) => POSTER_CONTEXTS.has(image.context));
  return { ok: disallowedPriority.length === 0, disallowedPriority, posterImages };
}

export function routeSpecificMetadataPasses({
  metadata,
  defaultTitle,
  oldDefaultDescription,
} = {}) {
  return (
    Boolean(metadata?.title) &&
    metadata.title !== defaultTitle &&
    Boolean(metadata?.description) &&
    metadata.description !== oldDefaultDescription
  );
}

export function noindexMetadataPasses(metadata) {
  return metadata?.robots === "noindex" && metadata.canonical === null && metadata.ogUrl === null;
}

export function indexableMetadataPasses(metadata, expectedUrl) {
  return (
    metadata?.robots === null &&
    metadata.canonical === expectedUrl &&
    metadata.ogUrl === expectedUrl
  );
}

export function lcpBackdropPriorityPasses({ lcpEntry = null, lcpPreloaded = false } = {}) {
  return (
    isBackdropLcp(lcpEntry) &&
    lcpEntry.loading === "eager" &&
    lcpEntry.fetchPriority === "high" &&
    Boolean(lcpPreloaded)
  );
}
