import { QueryClient, QueryClientProvider, QueryObserver } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { finalistRef, homeResponse, lobbyState, movieSummary, winnerRef } from "../test/fixtures";
import { prefetchLobbyState, useLobbyState } from "./api-lobby";
import { routeChunksFor } from "./app-routes";
import { homeToView, lobbyToView } from "./model";
import { accountKeys, groupKeys, homeKeys, lobbyKeys } from "./query-keys";
import { SESSION_QUERY_KEY, type SessionEnvelope, writeSession } from "./session-cache";
import { sessionQueryOptions } from "./session-query";
import spaRouteCases from "./spa-route-cases.json";
import { startRoutePrefetch } from "./startup";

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

import { SessionProvider, useSession } from "../state/Session";
import { api } from "./api";

const get = vi.mocked(api.GET);
const post = vi.mocked(api.POST);

type BootWindow = Window & {
  __watchlogBoot?: {
    lobbyId: string;
    lobby: ReturnType<typeof lobbyState> | null;
    session: SessionEnvelope | null;
    ready?: Promise<unknown> | null;
  };
  __watchlogBootDone?: boolean;
  __watchlogBootSuperseded?: boolean;
};

const anonymousSession: SessionEnvelope = {
  mode: "anonymous",
  viewer: null,
  stats: null,
  email: null,
};

const memberSession: SessionEnvelope = {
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

const guestSession: SessionEnvelope = {
  mode: "guest",
  viewer: {
    id: "guest-1",
    name: "Riley",
    initials: "RI",
    color: "#654321",
    mode: "guest",
    is_guest: true,
    email_verified: false,
  },
  stats: null,
  email: null,
};

function sessionResponse(envelope: SessionEnvelope) {
  return { data: envelope, response: new Response(null, { status: 200 }) } as never;
}

function lobbyResponse(lobby: ReturnType<typeof lobbyState>) {
  return { data: { lobby }, response: new Response(null, { status: 200 }) } as never;
}

async function flush() {
  await new Promise((resolve) => setTimeout(resolve, 0));
}

function lobbyForStage(stage: "playing" | "final_round" | "finished" | "ready") {
  if (stage === "playing") {
    return lobbyState({
      status: "playing",
      current_movie: movieSummary({
        poster_path: "https://image.tmdb.org/t/p/original/inception-poster.jpg",
      }),
    });
  }
  if (stage === "final_round") {
    return lobbyState({
      status: "final_round",
      current_movie: null,
      finalists: [
        finalistRef({
          movie: movieSummary({
            backdrop_path: "https://image.tmdb.org/t/p/original/inception-final-backdrop.jpg",
          }),
        }),
      ],
    });
  }
  if (stage === "finished") {
    return lobbyState({
      status: "finished",
      current_movie: null,
      finalists: [],
      winners: [
        winnerRef({
          movie: movieSummary({
            backdrop_path: "https://image.tmdb.org/t/p/original/inception-winner-backdrop.jpg",
          }),
        }),
      ],
    });
  }
  return lobbyState({
    status: "ready",
    current_movie: null,
    finalists: [],
  });
}

function freshClient() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

function prefetchAt(queryClient: QueryClient, pathname: string) {
  window.history.replaceState({}, "", pathname);
  startRoutePrefetch(queryClient, pathname);
}

function setBoot(boot: BootWindow["__watchlogBoot"]) {
  (window as BootWindow).__watchlogBoot = boot;
}

function sessionWrapper(queryClient: QueryClient, pathname: string) {
  return ({ children }: { children: ReactNode }) =>
    createElement(
      QueryClientProvider,
      { client: queryClient },
      createElement(
        MemoryRouter,
        { initialEntries: [pathname] },
        createElement(SessionProvider, null, children),
      ),
    );
}

describe("startRoutePrefetch boot data", () => {
  beforeEach(() => {
    document.head.innerHTML = "";
    delete (window as BootWindow).__watchlogBoot;
    delete (window as BootWindow).__watchlogBootDone;
    delete (window as BootWindow).__watchlogBootSuperseded;
    window.history.replaceState({}, "", "/");
    get.mockReset();
    post.mockReset();
  });

  it("seeds the session and lobby queries from boot data", async () => {
    const session = guestSession;
    const lobby = lobbyState({
      status: "playing",
      current_movie: movieSummary({
        poster_path: "https://image.tmdb.org/t/p/original/seed-poster.jpg",
      }),
    });
    setBoot({ lobbyId: lobby.uuid, lobby, session });
    const queryClient = freshClient();

    prefetchAt(queryClient, `/lobby/${lobby.uuid}`);
    await flush();

    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(session);
    expect(queryClient.getQueryData(lobbyKeys.state(lobby.uuid))).toEqual(lobbyToView(lobby));
    expect(get).not.toHaveBeenCalled();
  });

  it("waits for a pending boot promise before seeding or preloading", async () => {
    let resolveReady: () => void = () => {};
    const ready = new Promise<void>((resolve) => {
      resolveReady = resolve;
    });
    const lobby = lobbyForStage("final_round");
    const boot = {
      lobbyId: lobby.uuid,
      lobby: null as ReturnType<typeof lobbyState> | null,
      session: null as SessionEnvelope | null,
      ready,
    };
    setBoot(boot);
    const queryClient = freshClient();

    prefetchAt(queryClient, `/lobby/${lobby.uuid}`);
    await flush();

    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toBeUndefined();
    expect(queryClient.getQueryData(lobbyKeys.state(lobby.uuid))).toBeUndefined();
    expect(document.head.querySelectorAll('link[rel="preload"][as="image"]')).toHaveLength(0);

    boot.lobby = lobby;
    boot.session = memberSession;
    resolveReady();
    await ready;
    await flush();

    expect(get).not.toHaveBeenCalled();
    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(memberSession);
    expect(queryClient.getQueryData(lobbyKeys.state(lobby.uuid))).toEqual(lobbyToView(lobby));
    expect(document.head.querySelectorAll('link[rel="preload"][as="image"]')).toHaveLength(1);
  });

  it("consumes the boot session marker so invalidation fetches the API instead of replaying boot", async () => {
    const lobby = lobbyForStage("final_round");
    setBoot({ lobbyId: lobby.uuid, lobby, session: guestSession });
    const queryClient = freshClient();
    prefetchAt(queryClient, `/lobby/${lobby.uuid}`);

    const observer = new QueryObserver(queryClient, sessionQueryOptions());
    const unsubscribe = observer.subscribe(() => {});
    await waitFor(() => expect(observer.getCurrentResult().data).toEqual(guestSession));

    const updated = { ...guestSession, email: "updated@example.com" };
    get.mockResolvedValue(sessionResponse(updated));
    await queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY });

    await waitFor(() => expect(observer.getCurrentResult().data).toEqual(updated));
    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith("/api/auth/session");
    unsubscribe();
  });

  it("does not replay the anonymous boot session after sign-in invalidation", async () => {
    const lobby = lobbyForStage("playing");
    setBoot({ lobbyId: lobby.uuid, lobby: null, session: anonymousSession });
    const queryClient = freshClient();
    prefetchAt(queryClient, `/lobby/${lobby.uuid}`);

    const observer = new QueryObserver(queryClient, sessionQueryOptions());
    const unsubscribe = observer.subscribe(() => {});
    await waitFor(() => expect(observer.getCurrentResult().data).toEqual(anonymousSession));

    get.mockResolvedValue(sessionResponse(memberSession));
    writeSession(queryClient, memberSession);

    await waitFor(() => expect(get).toHaveBeenCalledWith("/api/auth/session"));
    await waitFor(() => expect(observer.getCurrentResult().data).toEqual(memberSession));
    expect(get).toHaveBeenCalledTimes(1);
    unsubscribe();
  });

  it("consumes the boot lobby marker so a lobby refetch fetches new API data", async () => {
    const lobby = lobbyState({ uuid: "lobby-refetch", version: 3 });
    setBoot({ lobbyId: lobby.uuid, lobby, session: memberSession });
    const queryClient = freshClient();
    prefetchAt(queryClient, `/lobby/${lobby.uuid}`);

    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(QueryClientProvider, { client: queryClient }, children);
    const { result } = renderHook(() => useLobbyState(lobby.uuid), { wrapper });
    await waitFor(() => expect(result.current.data).toEqual(lobbyToView(lobby)));

    const refreshed = lobbyState({ uuid: lobby.uuid, version: 4, status: "ready" });
    get.mockResolvedValue(lobbyResponse(refreshed));
    await queryClient.invalidateQueries({ queryKey: lobbyKeys.state(lobby.uuid) });

    await waitFor(() => expect(result.current.data).toEqual(lobbyToView(refreshed)));
    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith("/api/lobby/{lobby_uuid}/", {
      params: { path: { lobby_uuid: lobby.uuid } },
    });
  });

  it("falls back to the API when boot ready stalls and ignores its late data", async () => {
    vi.useFakeTimers();
    const id = "lobby-stalled-ready";
    const apiSession = { ...memberSession, email: "api@example.com" };
    const apiLobby = lobbyState({ uuid: id, version: 3, status: "playing" });
    window.history.replaceState({}, "", `/lobby/${id}`);
    get.mockImplementation(((url: string) => {
      if (url === "/api/auth/session") return Promise.resolve(sessionResponse(apiSession));
      if (url === "/api/lobby/{lobby_uuid}/") return Promise.resolve(lobbyResponse(apiLobby));
      return Promise.reject(new Error(`unexpected ${url}`));
    }) as never);
    let resolveReady: () => void = () => {};
    const ready = new Promise<void>((resolve) => {
      resolveReady = resolve;
    });
    const boot = {
      lobbyId: id,
      lobby: null as ReturnType<typeof lobbyState> | null,
      session: null as SessionEnvelope | null,
      ready,
    };
    setBoot(boot);
    const queryClient = freshClient();

    prefetchAt(queryClient, `/lobby/${id}`);
    await vi.advanceTimersByTimeAsync(5_000);
    vi.useRealTimers();

    await waitFor(() => expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(apiSession));
    await waitFor(() =>
      expect(queryClient.getQueryData(lobbyKeys.state(id))).toEqual(lobbyToView(apiLobby)),
    );

    const lateLobby = lobbyForStage("final_round");
    boot.lobby = lateLobby;
    boot.session = guestSession;
    resolveReady();
    await flush();

    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(apiSession);
    expect(queryClient.getQueryData(lobbyKeys.state(id))).toEqual(lobbyToView(apiLobby));
    expect(get).toHaveBeenCalledTimes(2);
    expect(document.head.querySelectorAll('link[rel="preload"][as="image"]')).toHaveLength(0);
  });

  it("never replays late boot session or lobby after a boot script timeout", async () => {
    vi.useFakeTimers();
    const id = "lobby-timeout";
    const apiSession = { ...memberSession, email: "api@example.com" };
    const apiLobby = lobbyState({ uuid: id, version: 3, status: "playing" });
    window.history.replaceState({}, "", `/lobby/${id}`);
    const script = document.createElement("script");
    script.setAttribute("src", "/boot-preload.js");
    document.head.appendChild(script);
    get.mockImplementation(((url: string) => {
      if (url === "/api/auth/session") return Promise.resolve(sessionResponse(apiSession));
      if (url === "/api/lobby/{lobby_uuid}/") return Promise.resolve(lobbyResponse(apiLobby));
      return Promise.reject(new Error(`unexpected ${url}`));
    }) as never);
    const queryClient = freshClient();

    prefetchAt(queryClient, `/lobby/${id}`);
    await vi.advanceTimersByTimeAsync(1_001);
    vi.useRealTimers();

    await waitFor(() => expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(apiSession));
    await waitFor(() =>
      expect(queryClient.getQueryData(lobbyKeys.state(id))).toEqual(lobbyToView(apiLobby)),
    );

    const lateLobby = lobbyState({ uuid: id, version: 9, status: "final_round" });
    setBoot({ lobbyId: id, lobby: lateLobby, session: guestSession });
    (window as BootWindow).__watchlogBootDone = true;
    script.dispatchEvent(new Event("load"));

    const sessionObserver = new QueryObserver(queryClient, sessionQueryOptions());
    const unsubscribeSession = sessionObserver.subscribe(() => {});
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(QueryClientProvider, { client: queryClient }, children);
    const { result: lobbyResult } = renderHook(() => useLobbyState(id), { wrapper });
    await waitFor(() => expect(lobbyResult.current.data).toEqual(lobbyToView(apiLobby)));

    const refreshedSession = { ...memberSession, email: "refetched@example.com" };
    const refreshedLobby = lobbyState({ uuid: id, version: 4, status: "ready" });
    get.mockImplementation(((url: string) => {
      if (url === "/api/auth/session") return Promise.resolve(sessionResponse(refreshedSession));
      if (url === "/api/lobby/{lobby_uuid}/") return Promise.resolve(lobbyResponse(refreshedLobby));
      return Promise.reject(new Error(`unexpected ${url}`));
    }) as never);

    await queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY });
    await waitFor(() => expect(sessionObserver.getCurrentResult().data).toEqual(refreshedSession));
    await queryClient.invalidateQueries({ queryKey: lobbyKeys.state(id) });
    await waitFor(() => expect(lobbyResult.current.data).toEqual(lobbyToView(refreshedLobby)));

    expect(get).toHaveBeenCalledWith("/api/auth/session");
    expect(get).toHaveBeenCalledWith("/api/lobby/{lobby_uuid}/", {
      params: { path: { lobby_uuid: id } },
    });
    expect(sessionObserver.getCurrentResult().data).not.toEqual(guestSession);
    expect(lobbyResult.current.data).not.toEqual(lobbyToView(lateLobby));
    unsubscribeSession();
  });

  it("keeps API fallback and sign-in after a late guest boot following timeout", async () => {
    vi.useFakeTimers();
    const id = "lobby-timeout-provider";
    window.history.replaceState({}, "", `/lobby/${id}`);
    const script = document.createElement("script");
    script.setAttribute("src", "/boot-preload.js");
    document.head.appendChild(script);
    get.mockResolvedValue(sessionResponse(memberSession));
    const queryClient = freshClient();

    prefetchAt(queryClient, `/lobby/${id}`);
    const { result } = renderHook(() => useSession(), {
      wrapper: sessionWrapper(queryClient, `/lobby/${id}`),
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_001);
    });
    vi.useRealTimers();
    await waitFor(() => expect(result.current.status).toBe("member"));

    const lateLobby = lobbyForStage("final_round");
    setBoot({ lobbyId: id, lobby: lateLobby, session: guestSession });
    (window as BootWindow).__watchlogBootDone = true;
    script.dispatchEvent(new Event("load"));

    const signedIn = { ...memberSession, email: "signed-in@example.com" };
    post.mockResolvedValue(sessionResponse(signedIn));
    get.mockResolvedValue(sessionResponse(signedIn));
    await act(async () => {
      await result.current.signIn("alice", "correct horse");
    });

    await waitFor(() => expect(result.current.email).toBe("signed-in@example.com"));
    expect(result.current.status).toBe("member");
    expect(get).toHaveBeenCalledWith("/api/auth/session");
    expect(post).toHaveBeenCalledWith("/api/auth/login", {
      body: { identifier: "alice", password: "correct horse" },
    });
  });

  it("falls back to the session API after a failed boot and skips lobby prefetch for anonymous", async () => {
    const lobby = lobbyForStage("final_round");
    setBoot({
      lobbyId: lobby.uuid,
      lobby: null,
      session: null,
      ready: Promise.resolve(),
    });
    get.mockResolvedValue(sessionResponse(anonymousSession));
    const queryClient = freshClient();

    prefetchAt(queryClient, `/lobby/${lobby.uuid}`);
    await flush();

    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith("/api/auth/session");
    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(anonymousSession);
    expect(document.head.querySelectorAll('link[rel="preload"][as="image"]')).toHaveLength(0);
  });

  it.each([
    ["member", memberSession],
    ["guest", guestSession],
  ])("prefetches the lobby for a %s after a failed boot lobby fetch", async (_mode, session) => {
    const lobby = lobbyForStage("final_round");
    setBoot({
      lobbyId: lobby.uuid,
      lobby: null,
      session: null,
      ready: Promise.resolve(),
    });
    get.mockImplementation(((url: string) => {
      if (url === "/api/auth/session") return Promise.resolve(sessionResponse(session));
      if (url === "/api/lobby/{lobby_uuid}/") return Promise.resolve(lobbyResponse(lobby));
      return Promise.reject(new Error(`unexpected ${url}`));
    }) as never);
    const queryClient = freshClient();

    prefetchAt(queryClient, `/lobby/${lobby.uuid}`);
    await flush();

    expect(get).toHaveBeenCalledWith("/api/auth/session");
    expect(get).toHaveBeenCalledWith("/api/lobby/{lobby_uuid}/", {
      params: { path: { lobby_uuid: lobby.uuid } },
    });
    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(session);
    expect(queryClient.getQueryData(lobbyKeys.state(lobby.uuid))).toEqual(lobbyToView(lobby));
    expect(document.head.querySelectorAll('link[rel="preload"][as="image"]')).toHaveLength(1);
  });

  it.each(["final_round", "finished"] as const)(
    "preloads the %s backdrop with the bounded responsive target",
    async (stage) => {
      const lobby = lobbyForStage(stage);
      const name =
        stage === "final_round" ? "inception-final-backdrop" : "inception-winner-backdrop";
      setBoot({ lobbyId: lobby.uuid, lobby, session: memberSession });
      const queryClient = freshClient();

      prefetchAt(queryClient, `/lobby/${lobby.uuid}`);
      await waitFor(() =>
        expect(document.head.querySelectorAll('link[rel="preload"][as="image"]')).toHaveLength(1),
      );

      const links = document.head.querySelectorAll('link[rel="preload"][as="image"]');
      expect(links).toHaveLength(1);
      expect(links[0]).toHaveAttribute("href", `https://image.tmdb.org/t/p/w1280/${name}.jpg`);
      expect(links[0]).toHaveAttribute(
        "imagesrcset",
        `https://image.tmdb.org/t/p/w780/${name}.jpg 780w, https://image.tmdb.org/t/p/w1280/${name}.jpg 1280w`,
      );
      expect(links[0]).toHaveAttribute("imagesizes", "100vw");
    },
  );

  it.each(["playing", "ready"] as const)(
    "does not preload an image for the %s room",
    async (stage) => {
      const lobby = lobbyForStage(stage);
      setBoot({ lobbyId: lobby.uuid, lobby, session: memberSession });
      const queryClient = freshClient();

      prefetchAt(queryClient, `/lobby/${lobby.uuid}`);
      await flush();

      expect(document.head.querySelectorAll('link[rel="preload"][as="image"]')).toHaveLength(0);
    },
  );

  it("discards an anonymous boot lobby without seeding, preloading or replaying it later", async () => {
    const lobby = lobbyForStage("final_round");
    setBoot({ lobbyId: lobby.uuid, lobby, session: anonymousSession });
    const queryClient = freshClient();

    prefetchAt(queryClient, `/lobby/${lobby.uuid}`);
    await flush();

    expect(queryClient.getQueryData(lobbyKeys.state(lobby.uuid))).toBeUndefined();
    expect(document.head.querySelectorAll('link[rel="preload"][as="image"]')).toHaveLength(0);
    expect(get).not.toHaveBeenCalled();

    const refreshed = lobbyState({ uuid: lobby.uuid, version: 4 });
    get.mockResolvedValue(lobbyResponse(refreshed));
    const fetched = await prefetchLobbyState(queryClient, lobby.uuid);

    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith("/api/lobby/{lobby_uuid}/", {
      params: { path: { lobby_uuid: lobby.uuid } },
    });
    expect(fetched).toEqual(lobbyToView(refreshed));
  });

  it.each([
    ["/lobby/%E0%A4%A", "lobby-1"],
    ["/groups/%E0%A4%A", "lobby-1"],
    ["/lobby/a%2Fb", "a%2Fb"],
    ["/groups/a%2Fb", "lobby-1"],
    ["/not-a-page", "lobby-1"],
  ])("does not prefetch invalid or encoded-slash path %s", async (path, lobbyId) => {
    setBoot({ lobbyId, lobby: null, session: memberSession });
    const queryClient = freshClient();

    expect(() => prefetchAt(queryClient, path)).not.toThrow();
    await flush();

    expect(get).not.toHaveBeenCalled();
    expect(queryClient.getQueryCache().getAll()).toHaveLength(0);
    expect(document.head.querySelectorAll('link[rel="preload"][as="image"]')).toHaveLength(0);
  });

  it.each(["//about", "//lobby/lobby-1"])(
    "does not prefetch double-leading-slash path %s",
    async (path) => {
      setBoot({ lobbyId: "lobby-1", lobby: null, session: memberSession });
      const queryClient = freshClient();

      expect(() => startRoutePrefetch(queryClient, path)).not.toThrow();
      await flush();

      expect(get).not.toHaveBeenCalled();
      expect(queryClient.getQueryCache().getAll()).toHaveLength(0);
      expect(document.head.querySelectorAll('link[rel="preload"][as="image"]')).toHaveLength(0);
    },
  );

  it("does not add a lobby preload after navigating away before the prefetch resolves", async () => {
    const lobby = lobbyForStage("final_round");
    let resolveReady: () => void = () => {};
    const ready = new Promise<void>((resolve) => {
      resolveReady = resolve;
    });
    setBoot({ lobbyId: lobby.uuid, lobby, session: memberSession, ready });
    const queryClient = freshClient();

    prefetchAt(queryClient, `/lobby/${lobby.uuid}`);
    window.history.replaceState({}, "", "/about");
    resolveReady();
    await ready;
    await waitFor(() =>
      expect(queryClient.getQueryData(lobbyKeys.state(lobby.uuid))).toEqual(lobbyToView(lobby)),
    );
    await flush();

    expect(document.head.querySelectorAll('link[rel="preload"][as="image"]')).toHaveLength(0);
  });

  it("waits for a delayed boot-preload script before loading boot session and lobby", async () => {
    const lobby = lobbyForStage("final_round");
    const id = lobby.uuid;
    window.history.replaceState({}, "", `/lobby/${id}`);
    const script = document.createElement("script");
    script.setAttribute("src", "/boot-preload.js");
    document.head.appendChild(script);
    const queryClient = freshClient();

    prefetchAt(queryClient, `/lobby/${id}`);
    await flush();

    expect(get).not.toHaveBeenCalled();
    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toBeUndefined();
    expect(queryClient.getQueryData(lobbyKeys.state(id))).toBeUndefined();

    (window as BootWindow).__watchlogBoot = {
      lobbyId: id,
      lobby,
      session: memberSession,
      ready: Promise.resolve(),
    };
    (window as BootWindow).__watchlogBootDone = true;
    script.dispatchEvent(new Event("load"));

    await waitFor(() => expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(memberSession));
    await waitFor(() =>
      expect(queryClient.getQueryData(lobbyKeys.state(id))).toEqual(lobbyToView(lobby)),
    );
    expect(get).not.toHaveBeenCalled();
    expect(document.head.querySelectorAll('link[rel="preload"][as="image"]')).toHaveLength(1);
  });

  it.each([
    ["member", memberSession, true],
    ["guest", guestSession, true],
    ["anonymous", anonymousSession, false],
  ] as const)(
    "coordinates startRoutePrefetch and SessionProvider for a pending %s boot",
    async (mode, session, participant) => {
      const lobby = lobbyForStage("final_round");
      let resolveReady: () => void = () => {};
      const ready = new Promise<void>((resolve) => {
        resolveReady = resolve;
      });
      const boot = {
        lobbyId: lobby.uuid,
        lobby: null as ReturnType<typeof lobbyState> | null,
        session: null as SessionEnvelope | null,
        ready,
      };
      setBoot(boot);
      get.mockRejectedValue(new Error("unexpected session API fetch"));
      const queryClient = freshClient();

      prefetchAt(queryClient, `/lobby/${lobby.uuid}`);
      const { result } = renderHook(() => useSession(), {
        wrapper: sessionWrapper(queryClient, `/lobby/${lobby.uuid}`),
      });
      expect(result.current.status).toBe("loading");
      await flush();
      expect(get).not.toHaveBeenCalled();

      boot.lobby = lobby;
      boot.session = session;
      resolveReady();

      await waitFor(() => expect(result.current.status).toBe(mode));
      expect(result.current.error).toBeNull();
      if (participant) {
        await waitFor(() =>
          expect(queryClient.getQueryData(lobbyKeys.state(lobby.uuid))).toEqual(lobbyToView(lobby)),
        );
        expect(document.head.querySelectorAll('link[rel="preload"][as="image"]')).toHaveLength(1);
      } else {
        expect(queryClient.getQueryData(lobbyKeys.state(lobby.uuid))).toBeUndefined();
        expect(document.head.querySelectorAll('link[rel="preload"][as="image"]')).toHaveLength(0);
      }
      expect(get).not.toHaveBeenCalled();
    },
  );

  it("falls back to one session API request when pending boot has no session", async () => {
    let resolveReady: () => void = () => {};
    const ready = new Promise<void>((resolve) => {
      resolveReady = resolve;
    });
    setBoot({ lobbyId: "lobby-1", lobby: null, session: null, ready });
    get.mockResolvedValue(sessionResponse(memberSession));
    const queryClient = freshClient();

    prefetchAt(queryClient, "/search");
    const { result } = renderHook(() => useSession(), {
      wrapper: sessionWrapper(queryClient, "/search"),
    });
    resolveReady();

    await waitFor(() => expect(result.current.status).toBe("member"));
    expect(result.current.error).toBeNull();
    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith("/api/auth/session");
  });

  it("surfaces one session error when the pending boot fallback fetch fails", async () => {
    let resolveReady: () => void = () => {};
    const ready = new Promise<void>((resolve) => {
      resolveReady = resolve;
    });
    setBoot({ lobbyId: "lobby-1", lobby: null, session: null, ready });
    get.mockRejectedValue(new Error("API is down"));
    const queryClient = freshClient();

    prefetchAt(queryClient, "/search");
    const { result } = renderHook(() => useSession(), {
      wrapper: sessionWrapper(queryClient, "/search"),
    });
    resolveReady();

    await waitFor(() => expect(result.current.status).toBe("error"));
    expect(result.current.error?.message).toBe("API is down");
    expect(get).toHaveBeenCalledTimes(1);
  });

  it("calls the session API once on invalidation after a pending boot resolves", async () => {
    let resolveReady: () => void = () => {};
    const ready = new Promise<void>((resolve) => {
      resolveReady = resolve;
    });
    const boot = {
      lobbyId: "lobby-1",
      lobby: null,
      session: null as SessionEnvelope | null,
      ready,
    };
    setBoot(boot);
    const queryClient = freshClient();

    prefetchAt(queryClient, "/search");
    const { result } = renderHook(() => useSession(), {
      wrapper: sessionWrapper(queryClient, "/search"),
    });
    boot.session = memberSession;
    resolveReady();
    await waitFor(() => expect(result.current.status).toBe("member"));
    expect(get).not.toHaveBeenCalled();

    const updated = { ...memberSession, email: "updated@example.com" };
    get.mockResolvedValue(sessionResponse(updated));
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY });
    });

    await waitFor(() => expect(result.current.email).toBe("updated@example.com"));
    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith("/api/auth/session");
  });

  it("calls the session API once after sign-in invalidates a pending boot session", async () => {
    let resolveReady: () => void = () => {};
    const ready = new Promise<void>((resolve) => {
      resolveReady = resolve;
    });
    const boot = {
      lobbyId: "lobby-1",
      lobby: null,
      session: null as SessionEnvelope | null,
      ready,
    };
    setBoot(boot);
    const queryClient = freshClient();

    prefetchAt(queryClient, "/search");
    const { result } = renderHook(() => useSession(), {
      wrapper: sessionWrapper(queryClient, "/search"),
    });
    boot.session = anonymousSession;
    resolveReady();
    await waitFor(() => expect(result.current.status).toBe("anonymous"));
    expect(get).not.toHaveBeenCalled();

    post.mockResolvedValue(sessionResponse(memberSession));
    get.mockResolvedValue(sessionResponse(memberSession));
    await act(async () => {
      await result.current.signIn("alice", "correct horse");
    });

    await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
    expect(get).toHaveBeenCalledWith("/api/auth/session");
    await waitFor(() => expect(result.current.status).toBe("member"));
  });
});

describe("startRoutePrefetch session routes", () => {
  beforeEach(() => {
    document.head.innerHTML = "";
    delete (window as BootWindow).__watchlogBoot;
    delete (window as BootWindow).__watchlogBootDone;
    delete (window as BootWindow).__watchlogBootSuperseded;
    window.history.replaceState({}, "", "/");
    get.mockReset();
    post.mockReset();
  });

  function okResponse(data: unknown) {
    return { data, response: new Response(null, { status: 200 }) } as never;
  }

  function mockSessionAndRoutes(session: SessionEnvelope, routes: Record<string, unknown>) {
    get.mockImplementation(((url: string) => {
      if (url === "/api/auth/session") return Promise.resolve(sessionResponse(session));
      if (url in routes) return Promise.resolve(okResponse(routes[url]));
      return Promise.reject(new Error(`unexpected ${url}`));
    }) as never);
  }

  it("prefetches home for members", async () => {
    const home = homeResponse();
    mockSessionAndRoutes(memberSession, { "/api/home": home });
    const queryClient = freshClient();

    prefetchAt(queryClient, "/");

    await waitFor(() => expect(queryClient.getQueryData(homeKeys.all)).toEqual(homeToView(home)));
    expect(get).toHaveBeenCalledWith("/api/home");
    expect(get).toHaveBeenCalledTimes(2);
  });

  it.each([
    ["anonymous", anonymousSession],
    ["guest", guestSession],
  ])("skips home prefetch for %s visitors", async (_mode, session) => {
    mockSessionAndRoutes(session, {});
    const queryClient = freshClient();

    prefetchAt(queryClient, "/");
    await waitFor(() => expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(session));
    await flush();

    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith("/api/auth/session");
    expect(queryClient.getQueryData(homeKeys.all)).toBeUndefined();
    expect(queryClient.getQueryState(homeKeys.all)).toBeUndefined();
  });

  it("prefetches the group and watchlist for members", async () => {
    const groupId = "crew-1";
    const group = {
      id: groupId,
      name: "Friday Film Club",
      description: "",
      member_count: 1,
      film_count: 1,
      members: [],
      active_lobby: null,
      created_at: "2024-01-01T00:00:00Z",
    };
    const watchlist = { films: [], average_score: null };
    mockSessionAndRoutes(memberSession, {
      "/api/groups/{group_id}": group,
      "/api/groups/{group_id}/watchlist": watchlist,
    });
    const queryClient = freshClient();

    prefetchAt(queryClient, `/groups/${groupId}`);

    await waitFor(() =>
      expect(queryClient.getQueryData(groupKeys.detail(groupId))).toEqual({
        id: groupId,
        name: "Friday Film Club",
        description: "",
        members: [],
        memberCount: 1,
        filmCount: 1,
        activeLobby: null,
      }),
    );
    await waitFor(() =>
      expect(queryClient.getQueryData(groupKeys.watchlist(groupId))).toEqual({
        films: [],
        averageScore: null,
      }),
    );
    expect(get).toHaveBeenCalledWith("/api/groups/{group_id}", {
      params: { path: { group_id: groupId } },
    });
    expect(get).toHaveBeenCalledWith("/api/groups/{group_id}/watchlist", {
      params: { path: { group_id: groupId } },
    });
  });

  it.each([
    ["anonymous", anonymousSession],
    ["guest", guestSession],
  ])("skips group and watchlist prefetch for %s non-members", async (_mode, session) => {
    const groupId = "crew-1";
    mockSessionAndRoutes(session, {});
    const queryClient = freshClient();

    prefetchAt(queryClient, `/groups/${groupId}`);
    await waitFor(() => expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(session));
    await flush();

    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith("/api/auth/session");
    expect(queryClient.getQueryData(groupKeys.detail(groupId))).toBeUndefined();
    expect(queryClient.getQueryData(groupKeys.watchlist(groupId))).toBeUndefined();
  });

  it.each(["/groups/a%2Fb", "/groups/%E0%A4%A"])(
    "does not prefetch encoded-slash or malformed group path %s",
    async (path) => {
      const queryClient = freshClient();

      expect(() => prefetchAt(queryClient, path)).not.toThrow();
      await flush();

      expect(get).not.toHaveBeenCalled();
      expect(queryClient.getQueryCache().getAll()).toHaveLength(0);
    },
  );

  it("prefetches account for members", async () => {
    const account = {
      username: "alice",
      email: "alice@example.com",
      email_verified: true,
      pending_email: null,
      region: "PL",
    };
    mockSessionAndRoutes(memberSession, { "/api/account": account });
    const queryClient = freshClient();

    prefetchAt(queryClient, "/account");

    await waitFor(() => expect(queryClient.getQueryData(accountKeys.all)).toEqual(account));
    expect(get).toHaveBeenCalledWith("/api/account");
    expect(get).toHaveBeenCalledTimes(2);
  });

  it.each([
    ["anonymous", anonymousSession],
    ["guest", guestSession],
  ])("skips account prefetch for %s non-members", async (_mode, session) => {
    mockSessionAndRoutes(session, {});
    const queryClient = freshClient();

    prefetchAt(queryClient, "/account");
    await waitFor(() => expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(session));
    await flush();

    expect(get).toHaveBeenCalledTimes(1);
    expect(get).toHaveBeenCalledWith("/api/auth/session");
    expect(queryClient.getQueryData(accountKeys.all)).toBeUndefined();
    expect(queryClient.getQueryState(accountKeys.all)).toBeUndefined();
  });
});

describe("routeChunksFor", () => {
  it("prefetches nothing for shared SPA missing routes", () => {
    for (const path of [
      ...spaRouteCases.missing_routes,
      ...spaRouteCases.double_leading_slash_routes,
    ]) {
      expect(routeChunksFor(path), path).toEqual([]);
    }
  });

  it.each([
    ["/lobby/abc", ["LobbyPage"]],
    ["/lobby/abc/", ["LobbyPage"]],
    ["/lobby/a%2Fb", []],
    ["/lobby/%E0%A4%A", ["LobbyPage"]],
    ["/join/group/token", ["GroupJoinPage"]],
    ["/join/token", ["JoinPage"]],
    ["/join/group", []],
    ["/join/group/token/extra", []],
    ["/join/token/extra", []],
  ])("classifies %s with the shared lobby and join policy", (path, expected) => {
    expect(routeChunksFor(path)).toEqual(expected);
  });
});
