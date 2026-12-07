import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../lib/api-groups", () => ({
  useGroup: vi.fn(),
  useGroupWatchlist: vi.fn(),
  useGroupStats: vi.fn(),
}));

import { groupFilmToView } from "../../lib/adapters";
import { useGroup, useGroupStats, useGroupWatchlist } from "../../lib/api-groups";
import { groupFilm } from "../../test/fixtures";
import { useGroupScreen } from "./useGroupScreen";

const useGroupMock = vi.mocked(useGroup);
const useGroupWatchlistMock = vi.mocked(useGroupWatchlist);
const useGroupStatsMock = vi.mocked(useGroupStats);

const group = {
  id: "group-1",
  name: "Friday Film Club",
  description: "",
  members: [],
  memberCount: 2,
  filmCount: 2,
  activeLobby: null,
};

const upNext = groupFilmToView(
  groupFilm({ id: 1, status: "up_next", club_score: null, score_count: 0 }),
);
const watched = groupFilmToView(
  groupFilm({ id: 2, status: "watched", club_score: 8, score_count: 1 }),
);

function query(data: unknown, overrides: Record<string, unknown> = {}) {
  return {
    data,
    isPending: false,
    error: null,
    refetch: vi.fn().mockResolvedValue(undefined),
    ...overrides,
  } as never;
}

function respond() {
  useGroupMock.mockReturnValue(query(group));
  useGroupWatchlistMock.mockReturnValue(query([upNext, watched]));
  useGroupStatsMock.mockReturnValue(
    query({ filmCount: 2, watchedCount: 1, upNextCount: 1, memberCount: 2, averageScore: 8 }),
  );
}

describe("useGroupScreen", () => {
  beforeEach(() => {
    useGroupMock.mockReset();
    useGroupWatchlistMock.mockReset();
    useGroupStatsMock.mockReset();
  });

  it("returns the group, films and derived view", () => {
    respond();

    const { result } = renderHook(() => useGroupScreen("group-1"));

    expect(result.current.group).toEqual(group);
    expect(result.current.films).toEqual([upNext, watched]);
    expect(result.current.visibleFilms).toEqual([upNext, watched]);
    expect(result.current.stats).toEqual({
      total: 2,
      upNext: 1,
      watched: 1,
      average: 8,
      scoreCount: 1,
    });
    expect(result.current.loading).toBe(false);
    expect(result.current.error).toBeNull();
  });

  it("recomputes visible films when the filter changes", () => {
    respond();

    const { result } = renderHook(() => useGroupScreen("group-1"));
    act(() => result.current.setFilter("watched"));

    expect(result.current.visibleFilms).toEqual([watched]);
    expect(result.current.films).toEqual([upNext, watched]);
  });

  it("treats group or watchlist loading as loading and ignores stats loading", () => {
    respond();
    useGroupMock.mockReturnValue(query(group, { isPending: true }));

    const { result } = renderHook(() => useGroupScreen("group-1"));
    expect(result.current.loading).toBe(true);

    useGroupMock.mockReturnValue(query(group));
    useGroupWatchlistMock.mockReturnValue(query([], { isPending: true }));
    const watchlistLoading = renderHook(() => useGroupScreen("group-1"));
    expect(watchlistLoading.result.current.loading).toBe(true);

    useGroupMock.mockReturnValue(query(group));
    useGroupWatchlistMock.mockReturnValue(query([upNext, watched]));
    useGroupStatsMock.mockReturnValue(query(null, { isPending: true }));
    const statsLoading = renderHook(() => useGroupScreen("group-1"));
    expect(statsLoading.result.current.loading).toBe(false);
  });

  it("surfaces group or watchlist errors and ignores stats errors", () => {
    respond();
    const error = new Error("group failed");
    useGroupMock.mockReturnValue(query(null, { error }));

    const { result } = renderHook(() => useGroupScreen("group-1"));
    expect(result.current.error).toBe(error);

    useGroupMock.mockReturnValue(query(group));
    useGroupWatchlistMock.mockReturnValue(query([], { error: new Error("watchlist failed") }));
    useGroupStatsMock.mockReturnValue(query(null, { error: new Error("stats failed") }));
    const watchlistError = renderHook(() => useGroupScreen("group-1"));
    expect(watchlistError.result.current.error?.message).toBe("watchlist failed");
  });

  it("refetches group and watchlist together", async () => {
    respond();

    const { result } = renderHook(() => useGroupScreen("group-1"));
    await act(async () => {
      await result.current.retry();
    });

    expect(useGroupMock.mock.results[0]?.value.refetch).toHaveBeenCalledOnce();
    expect(useGroupWatchlistMock.mock.results[0]?.value.refetch).toHaveBeenCalledOnce();
    expect(useGroupStatsMock.mock.results[0]?.value.refetch).not.toHaveBeenCalled();
  });
});
