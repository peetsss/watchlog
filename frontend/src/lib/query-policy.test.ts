import { QueryClient } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "./api";
import { accountKeys, groupKeys, homeKeys, lobbyKeys, sessionKeys } from "./query-keys";
import {
  clearUserQueries,
  invalidateGroupFilmAdded,
  invalidateNightChanged,
  retryUnlessDenied,
  retryUnlessUnavailable,
} from "./query-policy";

function queryClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
}

describe("query policy", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("does not retry denied requests", () => {
    for (const status of [401, 403, 404]) {
      expect(retryUnlessDenied(0, new ApiError("denied", "denied", status))).toBe(false);
    }
    expect(retryUnlessDenied(0, new ApiError("failed", "failed", 500))).toBe(true);
    expect(retryUnlessDenied(1, new ApiError("failed", "failed", 500))).toBe(false);
  });

  it("does not retry unavailable movie lookups", () => {
    expect(retryUnlessUnavailable(0, new ApiError("bad", "bad", 400))).toBe(false);
    expect(retryUnlessUnavailable(0, new ApiError("tmdb", "tmdb_unavailable", 502))).toBe(false);
    expect(retryUnlessUnavailable(0, new ApiError("failed", "failed", 500))).toBe(true);
  });

  it("clears user query roots but keeps session and public caches", () => {
    const client = queryClient();
    client.setQueryData(groupKeys.list(), []);
    client.setQueryData(accountKeys.all, {});
    client.setQueryData(["public", "config"], { enabled: true });
    client.setQueryData(sessionKeys.me(), { mode: "member" });

    clearUserQueries(client);

    expect(client.getQueryData(groupKeys.list())).toBeUndefined();
    expect(client.getQueryData(accountKeys.all)).toBeUndefined();
    expect(client.getQueryData(["public", "config"])).toEqual({ enabled: true });
    expect(client.getQueryData(sessionKeys.me())).toEqual({ mode: "member" });
  });

  it("invalidates the group detail after a film is added", () => {
    const client = queryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");

    invalidateGroupFilmAdded(client, "group-1");

    expect(invalidate).toHaveBeenCalledWith({ queryKey: groupKeys.detail("group-1") });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: groupKeys.watchlist("group-1") });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: homeKeys.all });
  });

  it("invalidates night caches on a status change and the group caches on finish", () => {
    const client = queryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");

    invalidateNightChanged(client, undefined, { status: "ready", groupId: "group-1" });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: homeKeys.all });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: lobbyKeys.active() });

    invalidate.mockClear();
    invalidateNightChanged(
      client,
      { status: "final_round", groupId: "group-1" },
      { status: "finished", groupId: "group-1" },
    );
    expect(invalidate).toHaveBeenCalledWith({ queryKey: groupKeys.detail("group-1") });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: groupKeys.watchlist("group-1") });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: groupKeys.stats("group-1") });
  });

  it("does not invalidate on an unchanged night", () => {
    const client = queryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");

    invalidateNightChanged(
      client,
      { status: "playing", groupId: "group-1" },
      { status: "playing", groupId: "group-1" },
    );

    expect(invalidate).not.toHaveBeenCalled();
  });
});
