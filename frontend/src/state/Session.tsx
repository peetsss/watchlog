import { type QueryClient, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
} from "react";
import { api, unwrap } from "../lib/api";
import { createGuest } from "../lib/api-session";
import type { components } from "../lib/api-types";
import type { Person } from "../lib/person";
import { sessionKeys } from "../lib/query-keys";
import { clearUserQueries, invalidateSession } from "../lib/query-policy";

type Viewer = components["schemas"]["Viewer"];
type ViewerStats = components["schemas"]["ViewerStats"];
type SessionViewer = components["schemas"]["SessionViewer"];
type SessionEnvelope = components["schemas"]["SessionEnvelope"];

export const SESSION_QUERY_KEY = sessionKeys.me();

type SessionStatus = "loading" | "member" | "guest" | "anonymous" | "error";

const ANONYMOUS_SESSION: SessionEnvelope = {
  mode: "anonymous",
  viewer: null,
  stats: null,
  email: null,
};
const LOGOUT_TIMEOUT_MS = 10_000;

export function clearSessionCache(queryClient: QueryClient) {
  clearUserQueries(queryClient);
  queryClient.setQueryData(SESSION_QUERY_KEY, ANONYMOUS_SESSION);
  void invalidateSession(queryClient);
}

const EMPTY_STATS = { titles_watched: 0, average_score: null };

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

async function loadSession(): Promise<SessionEnvelope> {
  return unwrap<SessionEnvelope>(api.GET("/api/auth/session"));
}

function toPerson(viewer: SessionViewer | null): Person | null {
  if (!viewer) return null;
  return {
    id: viewer.id,
    name: viewer.name,
    short: viewer.initials,
    color: viewer.color,
  };
}

function memberSession(viewer: Viewer, email: string | null): SessionEnvelope {
  return {
    mode: "member",
    viewer: {
      mode: "member",
      id: String(viewer.id),
      name: viewer.username,
      initials: viewer.initials,
      color: viewer.color,
      is_guest: false,
      email_verified: viewer.email_verified,
    },
    stats: EMPTY_STATS,
    email,
  };
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [signingOut, setSigningOut] = useState(false);
  const signOutInFlight = useRef<Promise<void> | null>(null);
  const session = useQuery({
    queryKey: SESSION_QUERY_KEY,
    queryFn: loadSession,
    retry: false,
    staleTime: 60_000,
  });

  const signIn = useCallback(
    async (identifier: string, password: string) => {
      const payload = await unwrap<components["schemas"]["ViewerEnvelope"]>(
        api.POST("/api/auth/login", { body: { identifier, password } }),
      );
      clearUserQueries(queryClient);
      queryClient.setQueryData(SESSION_QUERY_KEY, memberSession(payload.viewer, null));
      void invalidateSession(queryClient);
    },
    [queryClient],
  );

  const register = useCallback(
    async (username: string, email: string, password: string) => {
      const payload = await unwrap<components["schemas"]["ViewerEnvelope"]>(
        api.POST("/api/auth/register", { body: { username, email, password } }),
      );
      clearUserQueries(queryClient);
      queryClient.setQueryData(SESSION_QUERY_KEY, memberSession(payload.viewer, email));
      void invalidateSession(queryClient);
    },
    [queryClient],
  );

  const signInAsGuest = useCallback(
    async (displayName: string) => {
      await queryClient.cancelQueries({ queryKey: SESSION_QUERY_KEY });
      const payload = await createGuest(displayName);
      const person = toPerson(payload.viewer);
      if (!person) throw new Error("The guest session did not return a viewer.");
      clearUserQueries(queryClient);
      // The guest endpoint returns a full envelope, so seeding it is the
      // session fetch. Do not invalidate here; that would reintroduce the GET.
      queryClient.setQueryData(SESSION_QUERY_KEY, payload);
      return person;
    },
    [queryClient],
  );

  const signOut = useCallback(() => {
    if (signOutInFlight.current) return signOutInFlight.current;
    const operation = (async () => {
      setSigningOut(true);
      void queryClient.cancelQueries({ queryKey: SESSION_QUERY_KEY });
      clearUserQueries(queryClient);
      queryClient.setQueryData(SESSION_QUERY_KEY, ANONYMOUS_SESSION);
      try {
        await unwrap(
          api.POST("/api/auth/logout", {
            signal: AbortSignal.timeout(LOGOUT_TIMEOUT_MS),
            keepalive: true,
          }),
        );
      } finally {
        await queryClient.cancelQueries({ queryKey: SESSION_QUERY_KEY });
        queryClient.setQueryData(SESSION_QUERY_KEY, ANONYMOUS_SESSION);
        setSigningOut(false);
      }
    })();
    signOutInFlight.current = operation.finally(() => {
      signOutInFlight.current = null;
    });
    return signOutInFlight.current;
  }, [queryClient]);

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
      signingOut,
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
