import { WifiOff } from "lucide-react";
import type { ReactNode } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { routeFallbackMetadata } from "../lib/page-metadata";
import { sessionGate } from "../lib/session-gate";
import { usePageMetadata } from "../lib/usePageMetadata";
import { useSession } from "../state/Session";
import { Button } from "./Button";
import { EmptyState } from "./EmptyState";
import { PublicFrame } from "./PublicFrame";
import { ScreenState } from "./ScreenState";

function useRouteFallbackMetadata() {
  const { pathname, search } = useLocation();
  usePageMetadata(routeFallbackMetadata(pathname, search));
}

export function RouteLoading({ label = "Loading…" }: { label?: string }) {
  useRouteFallbackMetadata();

  return <ScreenState state="loading" label={label} />;
}

export function SessionLoading({ label = "Finding your seat…" }: { label?: string }) {
  useRouteFallbackMetadata();

  return (
    <PublicFrame footer={false}>
      <ScreenState state="loading" label={label} />
    </PublicFrame>
  );
}

export function SessionError() {
  const { error, retry } = useSession();
  const navigate = useNavigate();
  useRouteFallbackMetadata();

  return (
    <PublicFrame footer={false}>
      <EmptyState
        icon={<WifiOff size={24} />}
        title="watchlog is out of reach."
        titleAs="h1"
        body={error?.message ?? "The API did not answer. Check that it is running, then try again."}
        action={
          <div className="empty-actions">
            <Button onClick={retry}>Try again</Button>
            <Button variant="ghost" onClick={() => navigate("/auth")}>
              Go to sign in
            </Button>
          </div>
        }
      />
    </PublicFrame>
  );
}

export function RequireMember({ children }: { children: ReactNode }) {
  const { status, signingOut } = useSession();
  const location = useLocation();
  const gate = sessionGate(status, signingOut, location, "member");

  if (gate.kind === "loading") return <SessionLoading />;
  if (gate.kind === "error") return <SessionError />;
  if (gate.kind === "redirect") return <Navigate to={gate.to} replace />;

  return <>{children}</>;
}

export function RequirePlayer({ children }: { children: ReactNode }) {
  const { status, signingOut } = useSession();
  const location = useLocation();
  const gate = sessionGate(status, signingOut, location, "player");

  if (gate.kind === "loading") return <SessionLoading />;
  if (gate.kind === "error") return <SessionError />;
  if (gate.kind === "redirect") return <Navigate to={gate.to} replace />;

  return <>{children}</>;
}
