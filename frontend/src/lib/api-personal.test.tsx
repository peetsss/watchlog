import { QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./api")>();
  return {
    ...actual,
    api: {
      GET: vi.fn(),
      PUT: vi.fn(),
      DELETE: vi.fn(),
    },
  };
});

import { movieSummary, personalEntry } from "../test/fixtures";
import { createTestQueryClient } from "../test/render";
import { api } from "./api";
import { useDeletePersonalEntry, usePersonalList, useSetPersonalEntry } from "./api-personal";
import { personalEntryToView } from "./model/personal";
import { groupKeys, homeKeys, movieKeys, personalKeys } from "./query-keys";

const get = vi.mocked(api.GET);
const put = vi.mocked(api.PUT);
const remove = vi.mocked(api.DELETE);

function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={createTestQueryClient()}>{children}</QueryClientProvider>;
}

describe("usePersonalList", () => {
  beforeEach(() => {
    get.mockReset();
  });

  it("maps the personal entries payload", async () => {
    get.mockResolvedValue({
      data: {
        entries: [personalEntry({ id: 5, status: "watched", score: 8.5 })],
      },
      response: new Response(null, { status: 200 }),
    } as never);

    const { result } = renderHook(() => usePersonalList(), { wrapper });

    await waitFor(() => expect(result.current.data).toHaveLength(1));
    expect(get).toHaveBeenCalledWith("/api/me/list");
    expect(result.current.data?.[0]).toMatchObject({
      id: 5,
      status: "watched",
      score: 8.5,
      movie: { id: 1, title: "Inception", tmdbId: 27205 },
    });
  });

  it("does not fetch when disabled", async () => {
    const { result } = renderHook(() => usePersonalList(false), { wrapper });

    await waitFor(() => expect(result.current.fetchStatus).toBe("idle"));
    expect(get).not.toHaveBeenCalled();
  });
});

describe("useSetPersonalEntry", () => {
  beforeEach(() => {
    put.mockReset();
  });

  it("writes local movies by id with a normalized body", async () => {
    put.mockResolvedValue({
      data: personalEntry({ id: 5, status: "seen", score: null }),
      response: new Response(null, { status: 200 }),
    } as never);

    const { result } = renderHook(() => useSetPersonalEntry(), { wrapper });

    await act(async () => {
      await result.current.mutateAsync({
        target: { movieId: 12 },
        status: "seen",
      });
    });

    expect(put).toHaveBeenCalledWith("/api/me/list/{movie_id}", {
      params: { path: { movie_id: 12 } },
      body: { status: "seen", score: null },
    });
  });

  it("writes TMDB-only results through the by-tmdb endpoint", async () => {
    put.mockResolvedValue({
      data: personalEntry({
        id: 6,
        status: "watched",
        score: 9,
        movie: movieSummary({
          id: 9,
          tmdb_id: 1399,
          media_type: "series",
          title: "Game of Thrones",
        }),
      }),
      response: new Response(null, { status: 200 }),
    } as never);

    const { result } = renderHook(() => useSetPersonalEntry(), { wrapper });

    await act(async () => {
      await result.current.mutateAsync({
        target: { tmdbId: 1399, mediaType: "series" },
        status: "watched",
        score: 9,
      });
    });

    expect(put).toHaveBeenCalledWith("/api/me/list/by-tmdb/{media_type}/{tmdb_id}", {
      params: { path: { media_type: "series", tmdb_id: 1399 } },
      body: { status: "watched", score: 9 },
    });
  });

  it("updates the cached list and invalidates it after a write", async () => {
    const existing = personalEntryToView(
      personalEntry({
        id: 4,
        movie: movieSummary({ id: 2, tmdb_id: 155, title: "The Dark Knight" }),
        status: "seen",
      }),
    );
    const updated = personalEntryToView(
      personalEntry({ id: 5, status: "watched", score: 8.5, updated_at: "2024-01-03T00:00:00Z" }),
    );
    put.mockResolvedValue({
      data: personalEntry({
        id: 5,
        status: "watched",
        score: 8.5,
        updated_at: "2024-01-03T00:00:00Z",
      }),
      response: new Response(null, { status: 200 }),
    } as never);
    const client = createTestQueryClient();
    client.setQueryData(personalKeys.list(), [existing]);
    client.setQueryData(groupKeys.watchlist("group-1"), { films: [], averageScore: null });
    client.setQueryData(groupKeys.scores("group-1", 7), []);
    client.setQueryData(groupKeys.list(), []);
    client.setQueryData(homeKeys.all, {});
    client.setQueryData(movieKeys.detail(1), {});
    const wrapperWithClient = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );

    const { result } = renderHook(() => useSetPersonalEntry(), { wrapper: wrapperWithClient });
    await act(async () => {
      await result.current.mutateAsync({
        target: { movieId: 1 },
        status: "watched",
        score: 8.5,
      });
    });

    expect(client.getQueryData(personalKeys.list())).toEqual([updated, existing]);
    for (const key of [
      personalKeys.list(),
      groupKeys.watchlist("group-1"),
      groupKeys.scores("group-1", 7),
      groupKeys.list(),
      homeKeys.all,
      movieKeys.detail(1),
    ]) {
      expect(client.getQueryState(key)?.isInvalidated).toBe(true);
    }
  });
});

describe("useDeletePersonalEntry", () => {
  beforeEach(() => {
    remove.mockReset();
  });

  it("deletes by movie id and removes it from the cache", async () => {
    remove.mockResolvedValue({
      data: undefined,
      response: new Response(null, { status: 204 }),
    } as never);
    const existing = personalEntryToView(
      personalEntry({
        id: 4,
        movie: movieSummary({ id: 2, tmdb_id: 155, title: "The Dark Knight" }),
        status: "seen",
      }),
    );
    const client = createTestQueryClient();
    client.setQueryData(personalKeys.list(), [existing]);
    client.setQueryData(groupKeys.watchlist("group-1"), { films: [], averageScore: null });
    client.setQueryData(groupKeys.scores("group-1", 7), []);
    client.setQueryData(groupKeys.list(), []);
    client.setQueryData(homeKeys.all, {});
    client.setQueryData(movieKeys.detail(2), {});
    const wrapperWithClient = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );

    const { result } = renderHook(() => useDeletePersonalEntry(), {
      wrapper: wrapperWithClient,
    });
    await act(async () => {
      await result.current.mutateAsync(2);
    });

    expect(remove).toHaveBeenCalledWith("/api/me/list/{movie_id}", {
      params: { path: { movie_id: 2 } },
    });
    expect(client.getQueryData(personalKeys.list())).toEqual([]);
    for (const key of [
      personalKeys.list(),
      groupKeys.watchlist("group-1"),
      groupKeys.scores("group-1", 7),
      groupKeys.list(),
      homeKeys.all,
      movieKeys.detail(2),
    ]) {
      expect(client.getQueryState(key)?.isInvalidated).toBe(true);
    }
  });
});
