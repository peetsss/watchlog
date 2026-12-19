export function loadHubPage() {
  return import("../pages/HubPage");
}

export function loadAppShell() {
  return import("../components/AppShell");
}

export function prefetchHome() {
  void loadHubPage().catch(() => undefined);
  void loadAppShell().catch(() => undefined);
}
