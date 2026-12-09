import { WifiOff } from "lucide-react";
import type { ReactNode } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { sessionGate } from "../lib/session-gate";
import { useSession } from "../state/Session";
import { Button } from "./Button";
import { EmptyState } from "./EmptyState";
import { ScreenState } from "./ScreenState";
import { SkipLink } from "./SkipLink";
import { Wordmark } from "./Wordmark";

export function SessionLoading({ label = "Finding your seat…" }: { label?: string }) {
  return (
    <div className="closed-room">
      <SkipLink />
      <div className="closed-room-top">
        <Wordmark />
      </div>
      <main className="closed-room-main" id="main-content" tabIndex={-1}>
        <ScreenState state="loading" label={label} />
      </main>
    </div>
  );
}

export function SessionError() {
  const { error, retry } = useSession();
  const navigate = useNavigate();

  return (
    <div className="closed-room">
      <SkipLink />
      <div className="closed-room-top">
        <Wordmark />
      </div>
      <main className="closed-room-main" id="main-content" tabIndex={-1}>
        <EmptyState
          icon={<WifiOff size={24} />}
          title="watchlog is out of reach."
          titleAs="h1"
          body={
            error?.message ?? "The API did not answer. Check that it is running, then try again."
          }
          action={
            <div className="empty-actions">
              <Button onClick={retry}>Try again</Button>
              <Button variant="ghost" onClick={() => navigate("/auth")}>
                Go to sign in
              </Button>
            </div>
          }
        />
      </main>
    </div>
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
