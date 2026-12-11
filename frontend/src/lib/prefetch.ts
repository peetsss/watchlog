export function prefetchHome() {
  void import("../pages/HubPage").catch(() => undefined);
  void import("../components/AppShell").catch(() => undefined);
}
