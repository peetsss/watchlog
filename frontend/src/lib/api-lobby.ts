import { type QueryClient, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  type LobbyIdeaKind,
  type LobbyIdeaView,
  type LobbyPreviewView,
  type LobbySummaryView,
  type LobbyView,
  lobbyPreviewToView,
  lobbySummaryToView,
  lobbyToView,
} from "./adapters";
import { api, unwrap } from "./api";
import type { components } from "./api-types";
import { bootReady, takeBootLobby } from "./boot-data";
import { lobbyKeys } from "./query-keys";
import { retryUnlessDenied } from "./query-policy";
import { requiredValue } from "./required";
import { isParticipantSession, SESSION_QUERY_KEY, type SessionEnvelope } from "./session-cache";

export type LobbyAction =
  | "ready"
  | "unready"
  | "start"
  | "vote"
  | "pick"
  | "advance"
  | "next-round"
  | "finalize"
  | "taste";

export type LobbyIdeaInput = {
  kind: LobbyIdeaKind;
  value: string;
};

export type LobbyTasteFlags = {
  use_group_taste?: boolean;
  use_member_taste?: boolean;
};

type LobbyStateEnvelope = components["schemas"]["LobbyStateEnvelope"];

async function fetchLobbyState(lobbyId: string): Promise<LobbyView> {
  const payload = await unwrap<LobbyStateEnvelope>(
    api.GET("/api/lobby/{lobby_uuid}/", {
      params: { path: { lobby_uuid: lobbyId } },
    }),
  );
  return lobbyToView(payload.lobby);
}

async function fetchActiveLobby(): Promise<LobbySummaryView | null> {
  const payload = await unwrap<components["schemas"]["ActiveEnvelope"]>(
    api.GET("/api/lobby/active/"),
  );
  return payload.active ? lobbySummaryToView(payload.active) : null;
}

async function fetchLobbyPreview(lobbyId: string): Promise<LobbyPreviewView> {
  const payload = await unwrap<components["schemas"]["JoinPreviewEnvelope"]>(
    api.GET("/api/lobby/{lobby_uuid}/preview/", {
      params: { path: { lobby_uuid: lobbyId } },
    }),
  );
  return lobbyPreviewToView(payload.preview);
}

function keepNewerLobby(
  queryClient: QueryClient,
  queryKey: readonly unknown[],
  next: LobbyView,
): LobbyView {
  const cached = queryClient.getQueryData<LobbyView>(queryKey);
  return cached && cached.version > next.version ? cached : next;
}

async function loadLobbyState(
  queryClient: QueryClient,
  queryKey: readonly unknown[],
  lobbyId: string,
): Promise<LobbyView> {
  const boot = await bootReady();
  const bootedLobby = takeBootLobby(boot, lobbyId);
  const cachedSession = queryClient.getQueryData<SessionEnvelope>(SESSION_QUERY_KEY);
  const participant =
    (cachedSession === undefined || isParticipantSession(cachedSession)) &&
    (!boot?.session || isParticipantSession(boot.session));
  const next =
    bootedLobby && participant ? lobbyToView(bootedLobby) : await fetchLobbyState(lobbyId);
  return keepNewerLobby(queryClient, queryKey, next);
}

export function lobbyStateQueryOptions(queryClient: QueryClient, lobbyId: string | undefined) {
  const queryKey = lobbyKeys.state(lobbyId);
  return {
    queryKey,
    queryFn: () => loadLobbyState(queryClient, queryKey, requiredValue(lobbyId)),
    enabled: lobbyId !== undefined,
    staleTime: 30_000,
    retry: retryUnlessDenied,
  };
}

export function prefetchLobbyState(
  queryClient: QueryClient,
  lobbyId: string,
): Promise<LobbyView | undefined> {
  return queryClient
    .fetchQuery(lobbyStateQueryOptions(queryClient, lobbyId))
    .catch(() => undefined);
}

export function useLobbyState(lobbyId: string | undefined) {
  const queryClient = useQueryClient();
  return useQuery(lobbyStateQueryOptions(queryClient, lobbyId));
}

export function useActiveLobby(enabled = true) {
  return useQuery({
    queryKey: lobbyKeys.active(),
    queryFn: fetchActiveLobby,
    enabled,
    staleTime: 10_000,
    refetchInterval: enabled ? 10_000 : false,
    retry: retryUnlessDenied,
  });
}

export function useIdeaVocabulary(enabled = true) {
  return useQuery({
    queryKey: lobbyKeys.ideaVocabulary(),
    queryFn: async () => {
      const payload = await unwrap<components["schemas"]["IdeaVocabulary"]>(
        api.GET("/api/lobby/ideas/vocabulary/"),
      );
      return { genres: payload.genres, decades: payload.decades };
    },
    enabled,
    staleTime: 5 * 60_000,
    retry: retryUnlessDenied,
  });
}

export function useLobbyPreview(lobbyId: string | undefined) {
  return useQuery({
    queryKey: lobbyKeys.preview(lobbyId),
    queryFn: () => fetchLobbyPreview(requiredValue(lobbyId)),
    enabled: lobbyId !== undefined,
    staleTime: 15_000,
    retry: retryUnlessDenied,
  });
}

export async function createLobby(groupId?: string, flags?: LobbyTasteFlags): Promise<LobbyView> {
  const payload = groupId
    ? await unwrap<LobbyStateEnvelope>(
        api.POST("/api/groups/{group_id}/lobbies", {
          params: { path: { group_id: groupId } },
          ...(flags ? { body: flags } : {}),
        }),
      )
    : await unwrap<LobbyStateEnvelope>(api.POST("/api/lobby/", { body: flags ?? {} }));
  return lobbyToView(payload.lobby);
}

export async function replaceLobbyIdeas(
  lobbyId: string,
  ideas: LobbyIdeaView[] | LobbyIdeaInput[],
): Promise<LobbyView> {
  const payload = await unwrap<LobbyStateEnvelope>(
    api.PUT("/api/lobby/{lobby_uuid}/ideas/", {
      params: { path: { lobby_uuid: lobbyId } },
      body: { ideas: ideas.map((idea) => ({ kind: idea.kind, value: idea.value })) },
    }),
  );
  return lobbyToView(payload.lobby);
}

export async function joinLobby(lobbyId: string): Promise<LobbyView> {
  const payload = await unwrap<LobbyStateEnvelope>(
    api.POST("/api/lobby/{lobby_uuid}/join/", {
      params: { path: { lobby_uuid: lobbyId } },
    }),
  );
  return lobbyToView(payload.lobby);
}

export type LobbyActionPayload = {
  movie_id?: number | null;
  movie_ids?: number[] | null;
  choice?: string | null;
  use_group_taste?: boolean | null;
  use_member_taste?: boolean | null;
};

export async function performLobbyAction(
  lobbyId: string,
  action: string,
  payload: LobbyActionPayload = {},
): Promise<LobbyView | null> {
  const result = await api.POST("/api/lobby/{lobby_uuid}/{action}/", {
    params: { path: { lobby_uuid: lobbyId, action } },
    body: payload,
  });
  const data = await unwrap<LobbyStateEnvelope | undefined>(Promise.resolve(result));
  return data ? lobbyToView(data.lobby) : null;
}

export async function leaveLobby(lobbyId: string): Promise<void> {
  await unwrap(
    api.POST("/api/lobby/{lobby_uuid}/{action}/", {
      params: { path: { lobby_uuid: lobbyId, action: "leave" } },
      body: {},
    }),
  );
}

export function lobbySocketUrl(lobbyId: string): string {
  const explicit = import.meta.env.VITE_WS_URL;
  if (explicit) {
    return `${explicit.replace(/\/$/, "")}/ws/lobby/${lobbyId}/`;
  }
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${window.location.host}/ws/lobby/${lobbyId}/`;
}
