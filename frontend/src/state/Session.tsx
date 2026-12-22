import { type QueryClient, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { flushSync } from "react-dom";
import { useLocation, useNavigate } from "react-router-dom";
import { api, unwrap } from "../lib/api";
import { createGuest } from "../lib/api-session";
import type { components } from "../lib/api-types";
import type { Person } from "../lib/person";
import { invalidateSession } from "../lib/query-policy";
import { clearSession, SESSION_QUERY_KEY, writeSession } from "../lib/session-cache";
import { sessionQueryOptions } from "../lib/session-query";

type ViewerStats = components["schemas"]["ViewerStats"];
type SessionViewer = components["schemas"]["SessionViewer"];

import type { SessionEnvelope } from "../lib/session-cache";

export { SESSION_QUERY_KEY } from "../lib/session-cache";

type SessionStatus = "loading" | "member" | "guest" | "anonymous" | "error";

const LOGOUT_TIMEOUT_MS = 10_000;

export function clearSessionCache(queryClient: QueryClient) {
  clearSession(queryClient);
  void invalidateSession(queryClient);
}

type SessionContextValue = {
  status: SessionStatus;
  viewer: SessionViewer | null;
  stats: ViewerStats | null;
  email: string | null;
  emailVerified: boolean;
  /** Viewer shaped for the existing Avatar and member components. */
  person: Person | null;
  error: Error | null;
  signingOut: boolean;
  signIn: (identifier: string, password: string) => Promise<void>;
  register: (username: string, email: string, password: string) => Promise<void>;
  signInAsGuest: (displayName: string) => Promise<Person>;
  signOut: () => Promise<void>;
  retry: () => void;
};

const SessionContext = createContext<SessionContextValue | null>(null);

function toPerson(viewer: SessionViewer | null): Person | null {
  if (!viewer) return null;
  return {
    id: viewer.id,
    name: viewer.name,
    short: viewer.initials,
    color: viewer.color,
  };
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const [signingOut, setSigningOut] = useState(false);
  const [signOutRedirect, setSignOutRedirect] = useState(false);
  const signOutInFlight = useRef<Promise<void> | null>(null);
  const session = useQuery(sessionQueryOptions());

  const signIn = useCallback(
    async (identifier: string, password: string) => {
      const payload = await unwrap<SessionEnvelope>(
        api.POST("/api/auth/login", { body: { identifier, password } }),
      );
      writeSession(queryClient, payload);
    },
    [queryClient],
  );

  const register = useCallback(
    async (username: string, email: string, password: string) => {
      const payload = await unwrap<SessionEnvelope>(
        api.POST("/api/auth/register", { body: { username, email, password } }),
      );
      writeSession(queryClient, payload);
    },
    [queryClient],
  );

  const signInAsGuest = useCallback(
    async (displayName: string) => {
      await queryClient.cancelQueries({ queryKey: SESSION_QUERY_KEY });
      const payload = await createGuest(displayName);
      const person = toPerson(payload.viewer);
      if (!person) throw new Error("The guest session did not return a viewer.");
      writeSession(queryClient, payload, { seedOnly: true });
      return person;
    },
    [queryClient],
  );

  const signOut = useCallback(() => {
    if (signOutInFlight.current) return signOutInFlight.current;
    const operation = (async () => {
      flushSync(() => setSigningOut(true));
      void queryClient.cancelQueries({ queryKey: SESSION_QUERY_KEY });
      clearSession(queryClient);
      try {
        await unwrap(
          api.POST("/api/auth/logout", {
            signal: AbortSignal.timeout(LOGOUT_TIMEOUT_MS),
            keepalive: true,
          }),
        );
      } finally {
        await queryClient.cancelQueries({ queryKey: SESSION_QUERY_KEY });
        clearSession(queryClient);
        if (location.pathname === "/") {
          setSigningOut(false);
        } else {
          setSignOutRedirect(true);
          navigate("/auth", { replace: true });
        }
      }
    })();
    signOutInFlight.current = operation.finally(() => {
      signOutInFlight.current = null;
    });
    return signOutInFlight.current;
  }, [location.pathname, navigate, queryClient]);

  useEffect(() => {
    if (!signOutRedirect || location.pathname !== "/auth") return;
    setSignOutRedirect(false);
    setSigningOut(false);
  }, [location.pathname, signOutRedirect]);

  const retry = useCallback(() => {
    void session.refetch();
  }, [session]);

  const value = useMemo<SessionContextValue>(() => {
    let status: SessionStatus;
    if (session.isPending) status = "loading";
    else if (session.isError) status = "error";
    else status = session.data?.mode ?? "anonymous";

    return {
      status,
      viewer: session.data?.viewer ?? null,
      stats: session.data?.stats ?? null,
      email: session.data?.email ?? null,
      emailVerified: session.data?.viewer?.email_verified ?? false,
      person: toPerson(session.data?.viewer ?? null),
      error: session.error instanceof Error ? session.error : null,
      signingOut: signingOut || signOutRedirect,
      signIn,
      register,
      signInAsGuest,
      signOut,
      retry,
    };
  }, [
    session.isPending,
    session.isError,
    session.data,
    session.error,
    signingOut,
    signOutRedirect,
    signIn,
    register,
    signInAsGuest,
    signOut,
    retry,
  ]);

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession() {
  const context = useContext(SessionContext);
  if (!context) throw new Error("useSession must be used within SessionProvider");
  return context;
}
