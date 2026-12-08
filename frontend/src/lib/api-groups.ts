import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  type GroupFilmView,
  type GroupPreviewView,
  type GroupStatsView,
  type GroupSummaryView,
  groupFilmToView,
  groupPreviewToView,
  groupStatsToView,
  groupSummaryToView,
  type MemberScoreView,
  scoreToPerson,
} from "./adapters";
import { api, unwrap } from "./api";
import type { components } from "./api-types";
import { groupKeys } from "./query-keys";
import {
  invalidateGroupCreated,
  invalidateGroupFilmAdded,
  invalidateGroupFilmScored,
  invalidateGroupJoined,
  retryUnlessDenied,
} from "./query-policy";
import { requiredValue } from "./required";

type GroupDetail = components["schemas"]["GroupDetail"];
type GroupFilmScores = components["schemas"]["GroupFilmScores"];

async function fetchGroupList(): Promise<GroupSummaryView[]> {
  const payload = await unwrap<components["schemas"]["GroupList"]>(api.GET("/api/groups"));
  return payload.groups.map(groupSummaryToView);
}

async function fetchGroup(groupId: string): Promise<GroupSummaryView> {
  const payload = await unwrap<GroupDetail>(
    api.GET("/api/groups/{group_id}", { params: { path: { group_id: groupId } } }),
  );
  return groupSummaryToView(payload);
}

async function fetchGroupWatchlist(groupId: string): Promise<GroupFilmView[]> {
  const payload = await unwrap<components["schemas"]["GroupFilmList"]>(
    api.GET("/api/groups/{group_id}/watchlist", { params: { path: { group_id: groupId } } }),
  );
  return payload.films.map(groupFilmToView);
}

async function fetchGroupStats(groupId: string): Promise<GroupStatsView> {
  const payload = await unwrap<components["schemas"]["GroupStats"]>(
    api.GET("/api/groups/{group_id}/stats", { params: { path: { group_id: groupId } } }),
  );
  return groupStatsToView(payload);
}

async function fetchGroupInvitePreview(token: string): Promise<GroupPreviewView> {
  const payload = await unwrap<components["schemas"]["GroupPreview"]>(
    api.GET("/api/group-invites/{token}", { params: { path: { token } } }),
  );
  return groupPreviewToView(payload);
}

async function fetchFilmScores(groupId: string, filmId: number): Promise<MemberScoreView[]> {
  const payload = await unwrap<GroupFilmScores>(
    api.GET("/api/groups/{group_id}/films/{film_id}/scores", {
      params: { path: { group_id: groupId, film_id: filmId } },
    }),
  );
  return payload.scores.map((score) => ({ person: scoreToPerson(score), score: score.score }));
}

export function groupWatchlistQueryOptions(groupId: string | undefined) {
  return {
    queryKey: groupKeys.watchlist(groupId),
    queryFn: () => fetchGroupWatchlist(requiredValue(groupId)),
    enabled: groupId !== undefined,
    staleTime: 15_000,
    retry: retryUnlessDenied,
  };
}

export function useGroupList() {
  return useQuery({
    queryKey: groupKeys.list(),
    queryFn: fetchGroupList,
    staleTime: 15_000,
    retry: retryUnlessDenied,
  });
}

export function useGroup(groupId: string | undefined) {
  return useQuery({
    queryKey: groupKeys.detail(groupId),
    queryFn: () => fetchGroup(requiredValue(groupId)),
    enabled: groupId !== undefined,
    staleTime: 30_000,
    retry: retryUnlessDenied,
  });
}

export function useGroupWatchlist(groupId: string | undefined) {
  return useQuery(groupWatchlistQueryOptions(groupId));
}

export function useGroupCards() {
  const groupsQuery = useGroupList();
  const groups = groupsQuery.data ?? [];
  const watchlists = useQueries({
    queries: groups.map((group) => groupWatchlistQueryOptions(group.id)),
  });
  return {
    ...groupsQuery,
    cards: groups.map((group, index) => ({
      group,
      films: watchlists[index]?.data ?? [],
    })),
  };
}

export function useGroupStats(groupId: string | undefined) {
  return useQuery({
    queryKey: groupKeys.stats(groupId),
    queryFn: () => fetchGroupStats(requiredValue(groupId)),
    enabled: groupId !== undefined,
    staleTime: 15_000,
    retry: retryUnlessDenied,
  });
}

export function useGroupInvitePreview(token: string | undefined) {
  return useQuery({
    queryKey: groupKeys.preview(token),
    queryFn: () => fetchGroupInvitePreview(requiredValue(token)),
    enabled: token !== undefined,
    staleTime: 30_000,
    retry: retryUnlessDenied,
  });
}

export function useGroupFilmScores(groupId: string | undefined, filmId: number | null) {
  return useQuery({
    queryKey: groupKeys.scores(groupId, filmId),
    queryFn: () => fetchFilmScores(requiredValue(groupId), requiredValue(filmId)),
    enabled: groupId !== undefined && filmId !== null,
    staleTime: 15_000,
    retry: retryUnlessDenied,
  });
}

export function useFilmScores(groupId: string | undefined, filmId: number | null) {
  const query = useGroupFilmScores(groupId, filmId);
  const scores = [...(query.data ?? [])].sort(
    (a, b) => b.score - a.score || a.person.name.localeCompare(b.person.name),
  );
  return { ...query, scores };
}

export function useCreateGroup() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (input: { name: string; description?: string }) => {
      const payload = await unwrap<GroupDetail>(
        api.POST("/api/groups", {
          body: { name: input.name, description: input.description || null },
        }),
      );
      return groupSummaryToView(payload);
    },
    onSuccess: (group) => {
      queryClient.setQueryData(groupKeys.detail(group.id), group);
      invalidateGroupCreated(queryClient);
    },
  });
}

export function useAddFilm() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (input: { groupId: string; tmdbId: number; mediaType: "movie" | "series" }) =>
      unwrap<components["schemas"]["GroupFilm"]>(
        api.POST("/api/groups/{group_id}/films", {
          params: { path: { group_id: input.groupId } },
          body: { tmdb_id: input.tmdbId, media_type: input.mediaType },
        }),
      ),
    onSuccess: (_film, input) => {
      invalidateGroupFilmAdded(queryClient, input.groupId);
    },
  });
}

export function useSetFilmScore() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (input: { groupId: string; filmId: number; score: number }) =>
      unwrap<components["schemas"]["GroupFilm"]>(
        api.PUT("/api/groups/{group_id}/films/{film_id}/score", {
          params: { path: { group_id: input.groupId, film_id: input.filmId } },
          body: { score: input.score },
        }),
      ),
    onSuccess: (_film, input) => {
      invalidateGroupFilmScored(queryClient, input.groupId, input.filmId);
    },
  });
}

export function useJoinGroupInvite() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (token: string) => {
      const payload = await unwrap<GroupDetail>(
        api.POST("/api/group-invites/{token}/join", {
          params: { path: { token } },
        }),
      );
      return groupSummaryToView(payload);
    },
    onSuccess: (group) => {
      queryClient.setQueryData(groupKeys.detail(group.id), group);
      invalidateGroupJoined(queryClient);
    },
  });
}

export async function getGroupInviteLink(groupId: string): Promise<string> {
  const payload = await unwrap<components["schemas"]["InviteLinkResponse"]>(
    api.POST("/api/groups/{group_id}/invite", { params: { path: { group_id: groupId } } }),
  );
  const invite = new URL(payload.invite_link);
  return `${window.location.origin}${invite.pathname}`;
}
