import mediaPolicy from "./media-policy.json" with { type: "json" };

export function priorityPosterLimit(routeKey: string, context: string): number {
  for (const [key, limits] of Object.entries(mediaPolicy.priorityPosterLimits)) {
    if (key !== routeKey) continue;
    for (const [name, limit] of Object.entries(limits)) {
      if (name === context) return limit;
    }
  }
  return 0;
}
