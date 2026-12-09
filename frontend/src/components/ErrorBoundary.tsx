import { Film } from "lucide-react";
import { Component, type ErrorInfo, type ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";
import { Button, buttonClass } from "./Button";
import { PublicFooter } from "./PublicFooter";
import { ScreenState } from "./ScreenState";
import { SkipLink } from "./SkipLink";
import { Wordmark } from "./Wordmark";

const CHUNK_ERROR =
  /failed to fetch dynamically imported module|importing a module script failed|chunkloaderror/i;

function isChunkError(error: Error): boolean {
  return CHUNK_ERROR.test(error.message);
}

function routeOf(pathname: string | undefined): string | undefined {
  if (!pathname) return pathname;
  return `/${pathname.split("/")[1] ?? ""}`;
}

type Props = {
  children: ReactNode;
  resetKey?: string;
  pathname?: string;
  variant?: "inline" | "page";
  homeHref?: string;
};

type State = {
  error: Error | null;
};

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidUpdate(previous: Props) {
    if (previous.resetKey !== this.props.resetKey && this.state.error !== null) {
      this.setState({ error: null });
    }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Unhandled screen error", {
      route: routeOf(this.props.pathname),
      message: error.message,
      componentStack: info.componentStack,
    });
  }

  render() {
    const { error } = this.state;
    if (error === null) return this.props.children;
    const chunk = isChunkError(error);
    const problem = (
      <ScreenState
        state="problem"
        icon={<Film size={24} />}
        title={chunk ? "This page needs a refresh." : "This page didn't load."}
        titleAs={this.props.variant === "page" ? "h1" : "h2"}
        body={
          chunk
            ? "A new version may be available. Reload the page to continue."
            : "Something went wrong on this screen. Try again, and reload the page if it keeps happening."
        }
        action={
          <div className="empty-actions">
            {chunk ? (
              <Button onClick={() => window.location.reload()}>Reload</Button>
            ) : (
              <Button onClick={() => this.setState({ error: null })}>Try again</Button>
            )}
            {this.props.homeHref ? (
              <Link to={this.props.homeHref} className={buttonClass("secondary", "md")}>
                Go home
              </Link>
            ) : null}
          </div>
        }
      />
    );
    if (this.props.variant === "page") {
      return (
        <div className="closed-room">
          <SkipLink />
          <div className="closed-room-top">
            <Wordmark />
          </div>
          <main className="closed-room-main" id="main-content" tabIndex={-1}>
            {problem}
          </main>
          <PublicFooter className="closed-room-foot" />
        </div>
      );
    }
    return <div className="page-inner">{problem}</div>;
  }
}

export function RouteBoundary({ children }: { children: ReactNode }) {
  const location = useLocation();
  return (
    <ErrorBoundary resetKey={location.key} pathname={location.pathname}>
      {children}
    </ErrorBoundary>
  );
}

export function RootBoundary({ children }: { children: ReactNode }) {
  const location = useLocation();
  return (
    <ErrorBoundary variant="page" resetKey={location.key} pathname={location.pathname} homeHref="/">
      {children}
    </ErrorBoundary>
  );
}
