import { lazy, Suspense } from "react";
import { Navigate, Outlet, useLocation } from "react-router-dom";
import { SessionError, SessionLoading } from "../components/RequireMember";
import { authPath } from "../lib/redirect";
import { useSession } from "../state/Session";
import { LandingPage } from "./LandingPage";

const AppShell = lazy(() =>
  import("../components/AppShell").then((module) => ({ default: module.AppShell })),
);

export function AppEntry() {
  const { status, signingOut } = useSession();
  const location = useLocation();

  if (status === "loading") return <SessionLoading />;
  if (status === "error") return <SessionError />;
  if (location.pathname === "/" && signingOut) {
    return <SessionLoading label="Signing out…" />;
  }
  if (status === "member") {
    return (
      <Suspense fallback={<SessionLoading />}>
        <AppShell>
          <Suspense
            fallback={
              <p className="session-loading" role="status">
                Loading…
              </p>
            }
          >
            <Outlet />
          </Suspense>
        </AppShell>
      </Suspense>
    );
  }
  if (location.pathname === "/") return <LandingPage />;
  if (status === "guest") return <Navigate to="/start" replace />;

  return <Navigate to={authPath(location.pathname, location.search, signingOut)} replace />;
}
