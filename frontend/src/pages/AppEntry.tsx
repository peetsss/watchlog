import { Suspense } from "react";
import { Navigate, Outlet, useLocation } from "react-router-dom";
import { RouteBoundary } from "../components/ErrorBoundary";
import { RouteLoading, SessionError, SessionLoading } from "../components/RequireMember";
import { ROUTE_COMPONENTS } from "../lib/route-loaders";
import { sessionGate } from "../lib/session-gate";
import { useSession } from "../state/Session";

export function AppEntry() {
  const { status, signingOut } = useSession();
  const location = useLocation();

  const gate = sessionGate(status, signingOut, location, "entry");
  if (gate.kind === "loading") return <SessionLoading label={gate.label} />;
  if (gate.kind === "error") return <SessionError />;
  if (gate.kind === "landing") {
    return (
      <Suspense fallback={<SessionLoading />}>
        <ROUTE_COMPONENTS.LandingPage />
      </Suspense>
    );
  }
  if (gate.kind === "redirect") return <Navigate to={gate.to} replace />;

  return (
    <Suspense fallback={<SessionLoading />}>
      <ROUTE_COMPONENTS.AppShell>
        <RouteBoundary>
          <Suspense fallback={<RouteLoading label="Loading…" />}>
            <Outlet />
          </Suspense>
        </RouteBoundary>
      </ROUTE_COMPONENTS.AppShell>
    </Suspense>
  );
}
