import { QueryClientProvider } from "@tanstack/react-query";
import { Film } from "lucide-react";
import { lazy, Suspense, useEffect } from "react";
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { buttonClass } from "./components/Button";
import { EmptyState } from "./components/EmptyState";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { OfflineBanner } from "./components/OfflineBanner";
import { PublicFooter } from "./components/PublicFooter";
import { PullToRefresh } from "./components/PullToRefresh";
import { RequireMember, RequirePlayer, SessionLoading } from "./components/RequireMember";
import { SkipLink } from "./components/SkipLink";
import { Wordmark } from "./components/Wordmark";
import { queryClient } from "./lib/query";
import { usePageTitle } from "./lib/usePageTitle";
import { AppEntry } from "./pages/AppEntry";
import { AuthPage } from "./pages/AuthPage";
import { ForgotPasswordPage, ResetPasswordPage, VerifyEmailPage } from "./pages/EmailAuthPages";
import { GuestStartPage } from "./pages/GuestStartPage";
import { JoinPage } from "./pages/JoinPage";
import { AboutPage, PrivacyPage, TermsPage } from "./pages/LegalPage";
import { OverlayProvider } from "./state/Overlay";
import { SessionProvider } from "./state/Session";
import { ToastProvider } from "./state/Toast";
import "./mobile.css";

const AccountPage = lazy(() =>
  import("./pages/AccountPage").then((module) => ({ default: module.AccountPage })),
);
const GroupPage = lazy(() =>
  import("./pages/group/GroupPage").then((module) => ({ default: module.GroupPage })),
);
const GroupJoinPage = lazy(() =>
  import("./pages/GroupJoinPage").then((module) => ({ default: module.GroupJoinPage })),
);
const GroupsPage = lazy(() =>
  import("./pages/GroupsPage").then((module) => ({ default: module.GroupsPage })),
);
const HubPage = lazy(() =>
  import("./pages/HubPage").then((module) => ({ default: module.HubPage })),
);
const LobbyPage = lazy(() =>
  import("./pages/lobby/LobbyPage").then((module) => ({ default: module.LobbyPage })),
);
const SearchPage = lazy(() =>
  import("./pages/SearchPage").then((module) => ({ default: module.SearchPage })),
);

function ScrollToTop() {
  const { pathname, hash } = useLocation();
  // biome-ignore lint/correctness/useExhaustiveDependencies: pathname is the navigation trigger; only hash gates the scroll
  useEffect(() => {
    if (hash) return;
    window.scrollTo(0, 0);
  }, [pathname, hash]);
  return null;
}

export function NotFoundPage() {
  usePageTitle("Page not found", undefined, { canonical: false });
  return (
    <div className="closed-room">
      <SkipLink />
      <div className="closed-room-top">
        <Wordmark />
      </div>
      <main className="closed-room-main" id="main-content" tabIndex={-1}>
        <EmptyState
          icon={<Film size={24} />}
          title="This page isn't in the log."
          body="The link may be old, or the page moved. The movies are still where you left them."
          titleAs="h1"
          action={
            <div className="empty-actions">
              <Link to="/" className={buttonClass("primary", "md")}>
                Back home
              </Link>
              <Link to="/search" className={buttonClass("secondary", "md")}>
                Search a title
              </Link>
              <Link to="/#the-room" className={buttonClass("ghost", "md")}>
                The room
              </Link>
            </div>
          }
        />
      </main>
      <PublicFooter className="closed-room-foot" />
    </div>
  );
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <OverlayProvider>
          <ToastProvider>
            <SessionProvider>
              <OfflineBanner />
              <PullToRefresh />
              <ScrollToTop />
              <ErrorBoundary>
                <Suspense fallback={<SessionLoading label="Loading…" />}>
                  <Routes>
                    <Route path="/auth" element={<AuthPage />} />
                    <Route path="/login" element={<Navigate to="/auth" replace />} />
                    <Route path="/about" element={<AboutPage />} />
                    <Route path="/privacy" element={<PrivacyPage />} />
                    <Route path="/terms" element={<TermsPage />} />
                    <Route path="/verify-email" element={<VerifyEmailPage />} />
                    <Route path="/forgot-password" element={<ForgotPasswordPage />} />
                    <Route path="/reset-password" element={<ResetPasswordPage />} />
                    <Route path="/start" element={<GuestStartPage />} />
                    <Route element={<AppEntry />}>
                      <Route path="/" element={<HubPage />} />
                      <Route path="/groups" element={<GroupsPage />} />
                      <Route path="/groups/:id" element={<GroupPage />} />
                      <Route path="/search" element={<SearchPage />} />
                      <Route path="/account" element={<AccountPage />} />
                    </Route>
                    <Route
                      path="/lobby/:id"
                      element={
                        <RequirePlayer>
                          <LobbyPage />
                        </RequirePlayer>
                      }
                    />
                    <Route
                      path="/join/group/:token"
                      element={
                        <RequireMember>
                          <GroupJoinPage />
                        </RequireMember>
                      }
                    />
                    <Route path="/join/:lobbyId" element={<JoinPage />} />
                    <Route path="*" element={<NotFoundPage />} />
                  </Routes>
                </Suspense>
              </ErrorBoundary>
            </SessionProvider>
          </ToastProvider>
        </OverlayProvider>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
