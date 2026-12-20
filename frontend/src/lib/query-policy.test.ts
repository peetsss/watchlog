import { QueryClient } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "./api";
import {
  accountKeys,
  groupKeys,
  homeKeys,
  lobbyKeys,
  movieKeys,
  personalKeys,
  sessionKeys,
} from "./query-keys";
import {
  clearUserQueries,
  invalidateGroupCreated,
  invalidateGroupFilmAdded,
  invalidateGroupFilmScored,
  invalidateGroupJoined,
  invalidateNightChanged,
  invalidateNightEntry,
  invalidateNightLeft,
  invalidateNightStarted,
  invalidatePersonalList,
  invalidatePersonalSurfaces,
  invalidateSession,
  retryUnlessDenied,
  retryUnlessUnavailable,
} from "./query-policy";

function queryClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
}

function invalidatedKeys(client: QueryClient): unknown[] {
  const invalidate = vi.mocked(client.invalidateQueries);
  return invalidate.mock.calls.map(([options]) => options?.queryKey);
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
    expect(retryUnlessUnavailable(1, new ApiError("failed", "failed", 500))).toBe(false);
  });

  it("clears every user query root but keeps session and public caches", () => {
    const client = queryClient();
    client.setQueryData(groupKeys.list(), []);
    client.setQueryData(homeKeys.all, {});
    client.setQueryData(lobbyKeys.active(), null);
    client.setQueryData(lobbyKeys.preview("lobby-1"), { canJoin: true });
    client.setQueryData(movieKeys.search("dune"), []);
    client.setQueryData(accountKeys.all, {});
    client.setQueryData(personalKeys.list(), []);
    client.setQueryData(["public", "config"], { enabled: true });
    client.setQueryData(sessionKeys.me(), { mode: "member" });

    clearUserQueries(client);

    for (const key of [
      groupKeys.list(),
      homeKeys.all,
      lobbyKeys.active(),
      movieKeys.search("dune"),
      accountKeys.all,
      personalKeys.list(),
    ]) {
      expect(client.getQueryData(key)).toBeUndefined();
    }
    expect(client.getQueryData(lobbyKeys.preview("lobby-1"))).toEqual({ canJoin: true });
    expect(client.getQueryData(["public", "config"])).toEqual({ enabled: true });
    expect(client.getQueryData(sessionKeys.me())).toEqual({ mode: "member" });
  });

  it("invalidates the session key", async () => {
    const client = queryClient();
    client.setQueryData(sessionKeys.me(), { mode: "member" });
    const invalidate = vi.spyOn(client, "invalidateQueries");

    await invalidateSession(client);

    expect(invalidate).toHaveBeenCalledWith({ queryKey: sessionKeys.me() });
  });

  it("invalidates the personal list and group score views", () => {
    const client = queryClient();
    vi.spyOn(client, "invalidateQueries");

    invalidatePersonalList(client);

    expect(invalidatedKeys(client)).toEqual([
      personalKeys.list(),
      groupKeys.list(),
      groupKeys.allWatchlists(),
      groupKeys.allScores(),
      homeKeys.all,
    ]);
  });

  it("invalidates the personal list and movie detail surfaces", () => {
    const client = queryClient();
    vi.spyOn(client, "invalidateQueries");

    invalidatePersonalSurfaces(client, 7);

    expect(invalidatedKeys(client)).toEqual([
      personalKeys.list(),
      groupKeys.list(),
      groupKeys.allWatchlists(),
      groupKeys.allScores(),
      homeKeys.all,
      movieKeys.detail(7),
    ]);
  });

  it("invalidates the full group film-added key set", () => {
    const client = queryClient();
    vi.spyOn(client, "invalidateQueries");

    invalidateGroupFilmAdded(client, "group-1");

    expect(invalidatedKeys(client)).toEqual([
      groupKeys.detail("group-1"),
      groupKeys.watchlist("group-1"),
      groupKeys.list(),
      homeKeys.all,
      personalKeys.list(),
    ]);
  });

  it("invalidates personal and group score views after scoring a group film", () => {
    const client = queryClient();
    vi.spyOn(client, "invalidateQueries");

    invalidateGroupFilmScored(client, "group-1", 7);

    expect(invalidatedKeys(client)).toEqual([
      personalKeys.list(),
      groupKeys.list(),
      groupKeys.allWatchlists(),
      groupKeys.allScores(),
      homeKeys.all,
    ]);
  });

  it("invalidates the group list after create or join", () => {
    const client = queryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");

    invalidateGroupCreated(client);
    expect(invalidatedKeys(client)).toEqual([groupKeys.list(), homeKeys.all]);

    invalidate.mockClear();
    invalidateGroupJoined(client);
    expect(invalidatedKeys(client)).toEqual([groupKeys.list(), homeKeys.all]);
  });

  it("invalidates night entry choices and a started night", () => {
    const client = queryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");

    invalidateNightEntry(client);
    expect(invalidatedKeys(client)).toEqual([groupKeys.list(), lobbyKeys.active()]);

    invalidate.mockClear();
    invalidateNightStarted(client);
    expect(invalidatedKeys(client)).toEqual([homeKeys.all, groupKeys.all, lobbyKeys.active()]);
  });

  it("invalidates night caches on a status change and the group caches on finish", () => {
    const client = queryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");

    invalidateNightChanged(client, undefined, { status: "ready", groupId: "group-1" });
    expect(invalidatedKeys(client)).toEqual([homeKeys.all, lobbyKeys.active()]);

    invalidate.mockClear();
    invalidateNightChanged(
      client,
      { status: "ready", groupId: "group-1" },
      { status: "playing", groupId: "group-1" },
    );
    expect(invalidatedKeys(client)).toEqual([homeKeys.all, lobbyKeys.active()]);

    invalidate.mockClear();
    invalidateNightChanged(
      client,
      { status: "final_round", groupId: "group-1" },
      { status: "finished", groupId: "group-1" },
    );
    expect(invalidatedKeys(client)).toEqual([
      homeKeys.all,
      lobbyKeys.active(),
      groupKeys.watchlist("group-1"),
      groupKeys.list(),
      groupKeys.detail("group-1"),
    ]);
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

  it("invalidates the night-left keys", () => {
    const client = queryClient();
    vi.spyOn(client, "invalidateQueries");

    invalidateNightLeft(client);

    expect(invalidatedKeys(client)).toEqual([homeKeys.all, lobbyKeys.active()]);
  });
});
