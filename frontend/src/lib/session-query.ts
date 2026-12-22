import type { QueryClient } from "@tanstack/react-query";
import { api, unwrap } from "./api";
import { bootReady, takeBootSession } from "./boot-data";
import { SESSION_QUERY_KEY, type SessionEnvelope } from "./session-cache";

async function loadSession(): Promise<SessionEnvelope> {
  const boot = await bootReady();
  const booted = takeBootSession(boot);
  if (booted) return booted;
  return unwrap<SessionEnvelope>(api.GET("/api/auth/session"));
}

export function sessionQueryOptions() {
  return {
    queryKey: SESSION_QUERY_KEY,
    queryFn: loadSession,
    retry: false,
    staleTime: 60_000,
  };
}

export function prefetchSession(queryClient: QueryClient): Promise<SessionEnvelope | undefined> {
  return queryClient.fetchQuery(sessionQueryOptions()).catch(() => undefined);
}
