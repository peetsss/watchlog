import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "./api";
import type { components } from "./api-types";
import {
  type PersonalEntryTarget,
  type PersonalEntryView,
  type PersonalStatus,
  personalEntryToView,
} from "./model/personal";
import { personalKeys } from "./query-keys";
import { invalidatePersonalSurfaces, retryUnlessDenied } from "./query-policy";

type ApiPersonalEntry = components["schemas"]["PersonalEntry"];
type ApiPersonalEntryList = components["schemas"]["PersonalEntryList"];
type ApiPersonalEntryWrite = components["schemas"]["PersonalEntryWrite"];

export type SetPersonalEntryInput = {
  target: PersonalEntryTarget;
  status: PersonalStatus;
  score?: number | null;
};

async function fetchPersonalList(): Promise<PersonalEntryView[]> {
  const payload = await unwrap<ApiPersonalEntryList>(api.GET("/api/me/list"));
  return payload.entries.map(personalEntryToView);
}

async function putPersonalEntry(input: SetPersonalEntryInput): Promise<PersonalEntryView> {
  const target = input.target;
  const body: ApiPersonalEntryWrite = {
    status: input.status,
    score: input.status === "watched" ? (input.score ?? null) : null,
  };
  if ("movieId" in target) {
    const payload = await unwrap<ApiPersonalEntry>(
      api.PUT("/api/me/list/{movie_id}", {
        params: { path: { movie_id: target.movieId } },
        body,
      }),
    );
    return personalEntryToView(payload);
  }
  const payload = await unwrap<ApiPersonalEntry>(
    api.PUT("/api/me/list/by-tmdb/{media_type}/{tmdb_id}", {
      params: { path: { media_type: target.mediaType, tmdb_id: target.tmdbId } },
      body,
    }),
  );
  return personalEntryToView(payload);
}

async function deletePersonalEntry(movieId: number): Promise<void> {
  await unwrap(
    api.DELETE("/api/me/list/{movie_id}", {
      params: { path: { movie_id: movieId } },
    }),
  );
}

export function usePersonalList(enabled = true) {
  return useQuery({
    queryKey: personalKeys.list(),
    queryFn: fetchPersonalList,
    enabled,
    staleTime: 15_000,
    retry: retryUnlessDenied,
  });
}

export function useSetPersonalEntry() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: putPersonalEntry,
    onSuccess: (entry) => {
      queryClient.setQueryData<PersonalEntryView[]>(personalKeys.list(), (entries) =>
        entries ? [entry, ...entries.filter((item) => item.movie.id !== entry.movie.id)] : entries,
      );
      invalidatePersonalSurfaces(queryClient, entry.movie.id);
    },
  });
}

export function useDeletePersonalEntry() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: deletePersonalEntry,
    onSuccess: (_result, movieId) => {
      queryClient.setQueryData<PersonalEntryView[]>(personalKeys.list(), (entries) =>
        entries?.filter((item) => item.movie.id !== movieId),
      );
      invalidatePersonalSurfaces(queryClient, movieId);
    },
  });
}
