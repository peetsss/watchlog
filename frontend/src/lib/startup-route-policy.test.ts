import { QueryClient } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SESSION_QUERY_KEY } from "./session-cache";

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

import { api } from "./api";
import { startRoutePrefetch } from "./startup";

const get = vi.mocked(api.GET);

const memberSession = {
  mode: "member",
  viewer: {
    id: "1",
    name: "alice",
    initials: "AL",
    color: "#123456",
    mode: "member",
    is_guest: false,
    email_verified: true,
  },
  stats: null,
  email: "alice@example.com",
};

function okResponse(data: unknown) {
  return { data, response: new Response(null, { status: 200 }) } as never;
}

function freshClient() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

function prefetchAt(queryClient: QueryClient, pathname: string) {
  window.history.replaceState({}, "", pathname);
  startRoutePrefetch(queryClient, pathname);
}

describe("startRoutePrefetch route table policy", () => {
  beforeEach(() => {
    document.head.innerHTML = "";
    window.history.replaceState({}, "", "/");
    get.mockReset();
  });

  it("fetches only the session on a route without a resource prefetch policy", async () => {
    get.mockResolvedValue(okResponse(memberSession));
    const queryClient = freshClient();

    prefetchAt(queryClient, "/about/");

    await vi.waitFor(() =>
      expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(memberSession),
    );
    await Promise.resolve();
    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith("/api/auth/session");
  });

  it("prefetches the lobby named by a normalized trailing-slash route param", async () => {
    const lobby = {
      uuid: "room-override",
      group_uuid: null,
      group_name: null,
      status: "ready",
      stage: "waiting",
      version: 1,
      host_participant_id: "p1",
      current_movie: null,
      finalists: [],
      winner: null,
      players: [],
      viewer_ready: false,
      viewer_is_host: true,
      viewer_is_participant: true,
      viewer_ideas: [],
      word_cloud: [],
      idea_count: 0,
      ready_count: 0,
      player_count: 1,
    };
    get.mockImplementation(((url: string) => {
      if (url === "/api/auth/session") return Promise.resolve(okResponse(memberSession));
      if (url === "/api/lobby/{lobby_uuid}/") return Promise.resolve(okResponse({ lobby }));
      return Promise.reject(new Error(`unexpected ${url}`));
    }) as never);
    const queryClient = freshClient();

    prefetchAt(queryClient, "/lobby/room-override/");

    await vi.waitFor(() =>
      expect(get).toHaveBeenCalledWith("/api/lobby/{lobby_uuid}/", {
        params: { path: { lobby_uuid: "room-override" } },
      }),
    );
    expect(get).not.toHaveBeenCalledWith("/api/account");
    expect(document.head.querySelectorAll('link[rel="preload"][as="image"]')).toHaveLength(0);
  });
});
