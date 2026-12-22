import type { QueryClient } from "@tanstack/react-query";

import type { components } from "./api-types";
import { sessionKeys } from "./query-keys";
import { clearUserQueries, invalidateSession } from "./query-policy";

export type SessionEnvelope = components["schemas"]["SessionEnvelope"];

export const SESSION_QUERY_KEY = sessionKeys.me();

export function isParticipantSession(session: SessionEnvelope | null | undefined): boolean {
  return session?.mode === "member" || session?.mode === "guest";
}

export const ANONYMOUS_SESSION: SessionEnvelope = {
  mode: "anonymous",
  viewer: null,
  stats: null,
  email: null,
};

export function writeSession(
  queryClient: QueryClient,
  envelope: SessionEnvelope,
  { seedOnly = false }: { seedOnly?: boolean } = {},
): void {
  clearUserQueries(queryClient);
  queryClient.setQueryData(SESSION_QUERY_KEY, envelope);
  if (!seedOnly) void invalidateSession(queryClient);
}

export function clearSession(queryClient: QueryClient): void {
  clearUserQueries(queryClient);
  queryClient.setQueryData(SESSION_QUERY_KEY, ANONYMOUS_SESSION);
}
