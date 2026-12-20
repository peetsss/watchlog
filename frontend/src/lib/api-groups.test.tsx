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
      POST: vi.fn(),
      PUT: vi.fn(),
    },
  };
});

import { groupFilm } from "../test/fixtures";
import { createTestQueryClient } from "../test/render";
import { api } from "./api";
import { getGroupInviteLink, useAddFilm, useGroupWatchlist, useSetFilmScore } from "./api-groups";
import { groupKeys, homeKeys, personalKeys } from "./query-keys";

const get = vi.mocked(api.GET);
const post = vi.mocked(api.POST);
const put = vi.mocked(api.PUT);

describe("getGroupInviteLink", () => {
  beforeEach(() => {
    post.mockReset();
  });

  it("keeps the local path on the current origin and drops query/hash", async () => {
    post.mockResolvedValue({
      data: {
        invite_link: "https://api.example/join/group/opaque-token?from=email#top",
      },
      response: new Response(null, { status: 200 }),
    } as never);

    await expect(getGroupInviteLink("group-1")).resolves.toBe(
      "http://localhost:5173/join/group/opaque-token",
    );
    expect(post).toHaveBeenCalledWith("/api/groups/{group_id}/invite", {
      params: { path: { group_id: "group-1" } },
    });
  });
});

describe("useAddFilm", () => {
  beforeEach(() => {
    post.mockReset();
  });

  it("invalidates the group detail and related caches after adding a film", async () => {
    post.mockResolvedValue({
      data: { id: 1 },
      response: new Response(null, { status: 200 }),
    } as never);
    const client = createTestQueryClient();
    for (const queryKey of [
      groupKeys.detail("group-1"),
      groupKeys.watchlist("group-1"),
      groupKeys.list(),
      homeKeys.all,
      personalKeys.list(),
    ]) {
      client.setQueryData(queryKey, {});
    }
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useAddFilm(), { wrapper });

    await act(async () => {
      await result.current.mutateAsync({ groupId: "group-1", tmdbId: 1, mediaType: "movie" });
    });

    for (const queryKey of [
      groupKeys.detail("group-1"),
      groupKeys.watchlist("group-1"),
      groupKeys.list(),
      homeKeys.all,
      personalKeys.list(),
    ]) {
      expect(client.getQueryState(queryKey)?.isInvalidated).toBe(true);
    }
  });
});

describe("useSetFilmScore", () => {
  beforeEach(() => {
    put.mockReset();
  });

  it("invalidates My list and the group score views after scoring", async () => {
    put.mockResolvedValue({
      data: { id: 1 },
      response: new Response(null, { status: 200 }),
    } as never);
    const client = createTestQueryClient();
    for (const queryKey of [
      personalKeys.list(),
      groupKeys.watchlist("group-1"),
      groupKeys.scores("group-1", 7),
      groupKeys.list(),
      homeKeys.all,
    ]) {
      client.setQueryData(queryKey, {});
    }
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useSetFilmScore(), { wrapper });

    await act(async () => {
      await result.current.mutateAsync({ groupId: "group-1", filmId: 7, score: 8.5 });
    });

    for (const queryKey of [
      personalKeys.list(),
      groupKeys.watchlist("group-1"),
      groupKeys.scores("group-1", 7),
      groupKeys.list(),
      homeKeys.all,
    ]) {
      expect(client.getQueryState(queryKey)?.isInvalidated).toBe(true);
    }
  });
});

describe("useGroupWatchlist", () => {
  beforeEach(() => {
    get.mockReset();
  });

  it("maps the films and the average from the watchlist payload", async () => {
    const film = groupFilm();
    get.mockResolvedValue({
      data: { films: [film], average_score: 7.5 },
      response: new Response(null, { status: 200 }),
    } as never);
    const client = createTestQueryClient();
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );

    const { result } = renderHook(() => useGroupWatchlist("group-1"), { wrapper });

    await waitFor(() => expect(result.current.data).toBeDefined());
    expect(result.current.data?.films[0].movie.title).toBe(film.movie.title);
    expect(result.current.data?.averageScore).toBe(7.5);
  });
});
