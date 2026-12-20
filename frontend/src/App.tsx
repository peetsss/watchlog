import { QueryClientProvider } from "@tanstack/react-query";
import { Film } from "lucide-react";
import { Suspense, useEffect } from "react";
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { buttonClass } from "./components/Button";
import { EmptyState } from "./components/EmptyState";
import { RootBoundary } from "./components/ErrorBoundary";
import { OfflineBanner } from "./components/OfflineBanner";
import { PublicFrame } from "./components/PublicFrame";
import { PullToRefresh } from "./components/PullToRefresh";
import { RequireMember, RequirePlayer, SessionLoading } from "./components/RequireMember";
import { APP_ROUTE_PATHS } from "./lib/app-routes";
import { ROUTE_METADATA } from "./lib/page-metadata";
import { queryClient } from "./lib/query";
import { ROUTE_COMPONENTS } from "./lib/route-loaders";
import { usePageMetadata } from "./lib/usePageMetadata";
import { AppEntry } from "./pages/AppEntry";
import { OverlayProvider } from "./state/Overlay";
import { SessionProvider } from "./state/Session";
import { ToastProvider } from "./state/Toast";
import "./mobile.css";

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
  usePageMetadata(ROUTE_METADATA.notFound);
  return (
    <PublicFrame>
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
    </PublicFrame>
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
              <RootBoundary>
                <Suspense fallback={<SessionLoading label="Loading…" />}>
                  <Routes>
                    <Route path={APP_ROUTE_PATHS.auth} element={<ROUTE_COMPONENTS.AuthPage />} />
                    <Route path={APP_ROUTE_PATHS.login} element={<Navigate to="/auth" replace />} />
                    <Route path={APP_ROUTE_PATHS.about} element={<ROUTE_COMPONENTS.AboutPage />} />
                    <Route
                      path={APP_ROUTE_PATHS.privacy}
                      element={<ROUTE_COMPONENTS.PrivacyPage />}
                    />
                    <Route path={APP_ROUTE_PATHS.terms} element={<ROUTE_COMPONENTS.TermsPage />} />
                    <Route
                      path={APP_ROUTE_PATHS.verifyEmail}
                      element={<ROUTE_COMPONENTS.VerifyEmailPage />}
                    />
                    <Route
                      path={APP_ROUTE_PATHS.forgotPassword}
                      element={<ROUTE_COMPONENTS.ForgotPasswordPage />}
                    />
                    <Route
                      path={APP_ROUTE_PATHS.resetPassword}
                      element={<ROUTE_COMPONENTS.ResetPasswordPage />}
                    />
                    <Route
                      path={APP_ROUTE_PATHS.start}
                      element={<ROUTE_COMPONENTS.GuestStartPage />}
                    />
                    <Route element={<AppEntry />}>
                      <Route path={APP_ROUTE_PATHS.home} element={<ROUTE_COMPONENTS.HubPage />} />
                      <Route
                        path={APP_ROUTE_PATHS.groups}
                        element={<ROUTE_COMPONENTS.GroupsPage />}
                      />
                      <Route
                        path={APP_ROUTE_PATHS.group}
                        element={<ROUTE_COMPONENTS.GroupPage />}
                      />
                      <Route
                        path={APP_ROUTE_PATHS.list}
                        element={<ROUTE_COMPONENTS.ListPage />}
                      />
                      <Route
                        path={APP_ROUTE_PATHS.search}
                        element={<ROUTE_COMPONENTS.SearchPage />}
                      />
                      <Route
                        path={APP_ROUTE_PATHS.account}
                        element={<ROUTE_COMPONENTS.AccountPage />}
                      />
                    </Route>
                    <Route
                      path={APP_ROUTE_PATHS.lobby}
                      element={
                        <RequirePlayer>
                          <ROUTE_COMPONENTS.LobbyPage />
                        </RequirePlayer>
                      }
                    />
                    <Route
                      path={APP_ROUTE_PATHS.groupJoin}
                      element={
                        <RequireMember>
                          <ROUTE_COMPONENTS.GroupJoinPage />
                        </RequireMember>
                      }
                    />
                    <Route path={APP_ROUTE_PATHS.join} element={<ROUTE_COMPONENTS.JoinPage />} />
                    <Route path={APP_ROUTE_PATHS.notFound} element={<NotFoundPage />} />
                  </Routes>
                </Suspense>
              </RootBoundary>
            </SessionProvider>
          </ToastProvider>
        </OverlayProvider>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
