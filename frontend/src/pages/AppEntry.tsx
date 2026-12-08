import { lazy, Suspense } from "react";
import { Navigate, Outlet, useLocation } from "react-router-dom";
import { ErrorBoundary } from "../components/ErrorBoundary";
import { SessionError, SessionLoading } from "../components/RequireMember";
import { sessionGate } from "../lib/session-gate";
import { useSession } from "../state/Session";
import { LandingPage } from "./LandingPage";

const AppShell = lazy(() =>
  import("../components/AppShell").then((module) => ({ default: module.AppShell })),
);

export function AppEntry() {
  const { status, signingOut } = useSession();
  const location = useLocation();

  const gate = sessionGate(status, signingOut, location, "entry");
  if (gate.kind === "loading") return <SessionLoading label={gate.label} />;
  if (gate.kind === "error") return <SessionError />;
  if (gate.kind === "landing") return <LandingPage />;
  if (gate.kind === "redirect") return <Navigate to={gate.to} replace />;

  return (
    <Suspense fallback={<SessionLoading />}>
      <AppShell>
        <ErrorBoundary>
          <Suspense
            fallback={
              <p className="session-loading" role="status">
                Loading…
              </p>
            }
          >
            <Outlet />
          </Suspense>
        </ErrorBoundary>
      </AppShell>
    </Suspense>
  );
}
