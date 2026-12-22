import metadataPolicy from "../../src/lib/metadata-policy.json" with { type: "json" };
import wpoExpectations from "./wpo-expectations.json" with { type: "json" };
import {
  allowsBackdropPreload,
  CLS_TARGET,
  eagerImagePolicyResult,
  FPS_TARGET,
  imagePriorityPolicyResult,
  indexableMetadataPasses,
  isIndexableWpoRoute,
  LCP_TARGET_MS,
  lcpBackdropPriorityPasses,
  missesTargets,
  noindexMetadataPasses,
  preloadPolicyResult,
  routeSpecificMetadataPasses,
  scrollPassVerified,
  selectAttemptResult,
} from "./wpo-policy.mjs";

const SITE_URL = metadataPolicy.siteUrl;
const DEFAULT_TITLE = metadataPolicy.defaultTitle;
const OLD_DEFAULT_DESCRIPTION = metadataPolicy.defaultDescription;
const NOINDEX_ROUTES = new Set(wpoExpectations.noindexRoutes);

export function buildRouteChecks({ profileName, route, measured, attempts }) {
  const checks = [];
  checks.push({
    name: `${profileName} ${route.key} LCP <= ${LCP_TARGET_MS}ms`,
    ok: measured.lcpMs > 0 && measured.lcpMs <= LCP_TARGET_MS,
    detail: `${measured.lcpMs}ms ${measured.lcpEntry?.tag ?? ""}.${measured.lcpEntry?.className ?? ""} (attempts: ${attempts})`,
  });
  checks.push({
    name: `${profileName} ${route.key} CLS <= ${CLS_TARGET}`,
    ok: measured.cls <= CLS_TARGET,
    detail: String(measured.cls),
  });
  checks.push({
    name: `${profileName} ${route.key} has no /original/ TMDB image URLs`,
    ok: measured.originalUrls.length === 0,
    detail: JSON.stringify(measured.originalUrls),
  });
  const preloadPolicy = preloadPolicyResult({
    routeKey: route.key,
    preloadLinks: measured.preloadLinks,
    strayPreloads: measured.strayPreloads,
    lcpEntry: measured.lcpEntry,
    lcpPreloaded: measured.lcpPreloaded,
  });
  checks.push({
    name: `${profileName} ${route.key} image preloads are restricted to the final/winner LCP backdrop`,
    ok: preloadPolicy.ok,
    detail: JSON.stringify({
      ...preloadPolicy,
      lcp: measured.lcpEntry,
      strayPreloads: measured.strayPreloads,
      preloads: measured.preloadLinks,
      preloaded: measured.lcpPreloaded,
    }),
  });
  const eagerPolicy = eagerImagePolicyResult({
    routeKey: route.key,
    lcpEntry: measured.lcpEntry,
    eagerImages: measured.eagerImages,
  });
  checks.push({
    name: `${profileName} ${route.key} eager or high images are LCP or priority content posters`,
    ok: eagerPolicy.ok,
    detail: JSON.stringify({
      ...eagerPolicy,
      eagerImages: measured.eagerImages,
    }),
  });
  const priorityPolicy = imagePriorityPolicyResult({
    routeKey: route.key,
    images: measured.images,
  });
  checks.push({
    name: `${profileName} ${route.key} non-backdrop images respect the image priority policy`,
    ok: priorityPolicy.ok,
    detail: JSON.stringify({
      lcp: measured.lcpEntry,
      ...priorityPolicy,
      images: measured.images,
    }),
  });
  checks.push({
    name: `${profileName} ${route.key} title and description are route-specific`,
    ok: routeSpecificMetadataPasses({
      metadata: measured.metadata,
      defaultTitle: DEFAULT_TITLE,
      oldDefaultDescription: OLD_DEFAULT_DESCRIPTION,
    }),
    detail: JSON.stringify(measured.metadata),
  });
  if (NOINDEX_ROUTES.has(route.key)) {
    checks.push({
      name: `${profileName} ${route.key} is noindex without canonical or og:url`,
      ok: noindexMetadataPasses(measured.metadata),
      detail: JSON.stringify(measured.metadata),
    });
  }
  if (isIndexableWpoRoute(route.key)) {
    const expectedPath = route.key === "home" ? "/" : route.path;
    const expectedUrl = `${SITE_URL}${expectedPath}`;
    checks.push({
      name: `${profileName} ${route.key} is indexable with canonical and og:url on the route`,
      ok: indexableMetadataPasses(measured.metadata, expectedUrl),
      detail: JSON.stringify({ expectedUrl, metadata: measured.metadata }),
    });
  }
  if (allowsBackdropPreload(route.key)) {
    checks.push({
      name: `${profileName} ${route.key} LCP backdrop is preloaded, eager and high priority`,
      ok: lcpBackdropPriorityPasses({
        lcpEntry: measured.lcpEntry,
        lcpPreloaded: measured.lcpPreloaded,
      }),
      detail: JSON.stringify({
        lcp: measured.lcpEntry,
        preloaded: measured.lcpPreloaded,
        preloads: measured.preloadLinks,
      }),
    });
  }
  if (measured.fps) {
    for (const mode of ["idle", "scroll"]) {
      const modeFps = measured.fps[mode];
      checks.push({
        name: `${profileName} ${route.key} ${mode} FPS >= ${FPS_TARGET}`,
        ok: modeFps.medianFps >= FPS_TARGET,
        detail:
          mode === "scroll"
            ? `${modeFps.medianFps} fps (${modeFps.passes.map((pass) => pass.fps).join(", ")}); target=${modeFps.target} range=${modeFps.scrollRangePx}px delta=${modeFps.scrollDeltaPx}px spacer=${modeFps.spacerUsed}`
            : `${modeFps.medianFps} fps (${modeFps.passes.map((pass) => pass.fps).join(", ")})`,
      });
    }
    const scrollFps = measured.fps.scroll;
    checks.push({
      name: `${profileName} ${route.key} scroll pass verified range and delta`,
      ok: scrollPassVerified(scrollFps),
      detail: JSON.stringify({
        target: scrollFps.target,
        spacerUsed: scrollFps.spacerUsed,
        scrollRangePx: scrollFps.scrollRangePx,
        scrollDeltaPx: scrollFps.scrollDeltaPx,
      }),
    });
  }
  return checks;
}

export async function runRouteAttempts({
  route,
  profileName,
  measureRoute,
  misses = missesTargets,
}) {
  const measurements = [await measureRoute()];
  if (misses(route, measurements[0])) {
    measurements.push(await measureRoute());
  }
  const { attempts, chosenAttempt, measured, samples } = selectAttemptResult(
    measurements,
    (measurement) => misses(route, measurement),
  );
  const record = {
    profile: profileName,
    route: route.key,
    attempts,
    chosenAttempt,
    samples,
    ...measured,
  };
  const checks = buildRouteChecks({ profileName, route, measured, attempts });
  return { record, checks };
}

function repeatedValues(values) {
  const seen = new Set();
  const repeated = new Set();
  for (const value of values) {
    if (!value) continue;
    if (seen.has(value)) repeated.add(value);
    else seen.add(value);
  }
  return [...repeated];
}

export function buildUniqueRouteChecks(results, profiles) {
  const checks = [];
  for (const profile of profiles) {
    const profileResults = results.filter((result) => result.profile === profile.name);
    const titleDuplicates = repeatedValues(profileResults.map((result) => result.metadata.title));
    const descriptionDuplicates = repeatedValues(
      profileResults.map((result) => result.metadata.description),
    );
    checks.push({
      name: `${profile.name} route titles are unique`,
      ok: titleDuplicates.length === 0,
      detail: JSON.stringify(titleDuplicates),
    });
    checks.push({
      name: `${profile.name} route descriptions are unique`,
      ok: descriptionDuplicates.length === 0,
      detail: JSON.stringify(descriptionDuplicates),
    });
  }
  return checks;
}

export function assembleWpoReport({
  base,
  entryScript,
  results,
  checks,
  generatedAt = new Date().toISOString(),
}) {
  return {
    generatedAt,
    base,
    productionBuild: { entryScript },
    profile: {
      mobile:
        "390x844 DPR2, 4x CPU throttle, Slow 4G 150ms RTT / 1.6 Mbps down / 750 Kbps up, API-served production build",
      desktop: "1440x900 DPR1, no CPU or network throttle, API-served production build",
    },
    targets: { lcpMs: LCP_TARGET_MS, cls: CLS_TARGET, fps: FPS_TARGET },
    routes: results.length,
    results,
    checks,
  };
}
