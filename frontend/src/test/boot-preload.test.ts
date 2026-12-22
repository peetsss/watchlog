import { QueryClient } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import bootPreloadSource from "../../public/boot-preload.js?raw";
import { BOOT_CONFIG } from "../lib/boot-config";
import spaRouteCases from "../lib/spa-route-cases.json";
import { lobbyIdFromPath } from "../lib/spa-routes";
import { ROOM_BACKDROP_SIZES, tmdbImageSrcSet, tmdbImageUrl } from "../lib/tmdb-image";
import { finalistRef, lobbyState, movieSummary, winnerRef } from "./fixtures";

type BootWindow = Window & {
  __watchlogBoot?: {
    lobbyId: string;
    lobby: unknown;
    session: unknown;
    ready?: Promise<unknown> | null;
  };
  __watchlogBootDone?: boolean;
  __watchlogBootSuperseded?: boolean;
};

function withBootConfig(run: () => void, rawConfig: string | null = JSON.stringify(BOOT_CONFIG)) {
  const original = Object.getOwnPropertyDescriptor(document, "currentScript");
  Object.defineProperty(document, "currentScript", {
    configurable: true,
    value: rawConfig === null ? null : { dataset: { watchlogBootConfig: rawConfig } },
  });
  try {
    run();
  } finally {
    if (original) Object.defineProperty(document, "currentScript", original);
    else Reflect.deleteProperty(document, "currentScript");
  }
}

const anonymousSession = {
  mode: "anonymous",
  viewer: null,
  stats: null,
  email: null,
};

const memberSession = {
  mode: "member",
  viewer: null,
  stats: null,
  email: "member@example.com",
};

const guestSession = {
  mode: "guest",
  viewer: null,
  stats: null,
  email: null,
};

const unknownSession = {
  mode: "unknown",
  viewer: null,
  stats: null,
  email: null,
};

const session = memberSession;

const poster = "https://image.tmdb.org/t/p/original/inception-poster.jpg";
const backdrop = "https://image.tmdb.org/t/p/original/inception-backdrop.jpg";

const playingLobby = lobbyState({
  status: "playing",
  current_movie: movieSummary({ poster_path: poster }),
});

const stageCases = [
  {
    stage: "final",
    lobby: lobbyState({
      status: "final_round",
      current_movie: null,
      finalists: [finalistRef({ movie: movieSummary({ backdrop_path: backdrop }) })],
    }),
    expected: {
      href: tmdbImageUrl(backdrop, "w1280") ?? "",
      srcSet: tmdbImageSrcSet(backdrop, ROOM_BACKDROP_SIZES) ?? "",
      sizes: "100vw",
    },
  },
  {
    stage: "winner",
    lobby: lobbyState({
      status: "finished",
      current_movie: null,
      finalists: [],
      winners: [winnerRef({ movie: movieSummary({ backdrop_path: backdrop }) })],
    }),
    expected: {
      href: tmdbImageUrl(backdrop, "w1280") ?? "",
      srcSet: tmdbImageSrcSet(backdrop, ROOM_BACKDROP_SIZES) ?? "",
      sizes: "100vw",
    },
  },
] as const;

function runBootPreload(path: string, fetchMock: unknown = vi.fn()) {
  window.history.replaceState({}, "", path);
  const run = new Function("window", "document", "fetch", bootPreloadSource) as (
    targetWindow: Window,
    targetDocument: Document,
    targetFetch: typeof fetch,
  ) => void;
  withBootConfig(() => run(window, document, fetchMock as typeof fetch));
}

function jsonResponse(payload: unknown) {
  return {
    ok: true,
    json: async () => payload,
  };
}

function fetchFor(lobby: unknown, sessionPayload: unknown = memberSession) {
  return vi.fn(async (input: string) => {
    if (input === "/api/auth/session") return jsonResponse(sessionPayload);
    if (input.startsWith("/api/lobby/")) return jsonResponse({ lobby });
    return jsonResponse(null);
  });
}

function preloadLinks() {
  return Array.from(document.head.querySelectorAll('link[rel="preload"][as="image"]'));
}

function linkAttributes(link: Element) {
  return {
    href: link.getAttribute("href"),
    srcSet: link.getAttribute("imagesrcset"),
    sizes: link.getAttribute("imagesizes"),
  };
}

async function flush() {
  await new Promise((resolve) => setTimeout(resolve, 0));
}

describe("boot-preload", () => {
  beforeEach(() => {
    document.head.innerHTML = "";
    delete (window as BootWindow).__watchlogBoot;
    delete (window as BootWindow).__watchlogBootDone;
    delete (window as BootWindow).__watchlogBootSuperseded;
  });

  it("does nothing without a boot config attribute", () => {
    const fetchMock = vi.fn();
    window.history.replaceState({}, "", "/lobby/no-config");
    const run = new Function("window", "document", "fetch", bootPreloadSource) as (
      targetWindow: Window,
      targetDocument: Document,
      targetFetch: typeof fetch,
    ) => void;
    withBootConfig(() => run(window, document, fetchMock as unknown as typeof fetch), null);

    expect((window as BootWindow).__watchlogBoot).toBeUndefined();
    expect((window as BootWindow).__watchlogBootDone).toBe(true);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("does nothing when the boot config attribute is malformed", () => {
    const fetchMock = vi.fn();
    window.history.replaceState({}, "", "/lobby/bad-config");
    const run = new Function("window", "document", "fetch", bootPreloadSource) as (
      targetWindow: Window,
      targetDocument: Document,
      targetFetch: typeof fetch,
    ) => void;
    withBootConfig(() => run(window, document, fetchMock as unknown as typeof fetch), "{not-json");

    expect((window as BootWindow).__watchlogBoot).toBeUndefined();
    expect((window as BootWindow).__watchlogBootDone).toBe(true);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("does nothing when the configured route patterns reject the path", () => {
    const fetchMock = vi.fn();
    window.history.replaceState({}, "", "/lobby/not-allowed");
    const run = new Function("window", "document", "fetch", bootPreloadSource) as (
      targetWindow: Window,
      targetDocument: Document,
      targetFetch: typeof fetch,
    ) => void;
    withBootConfig(
      () => run(window, document, fetchMock as unknown as typeof fetch),
      JSON.stringify({ ...BOOT_CONFIG, spaPatterns: ["auth"] }),
    );

    expect((window as BootWindow).__watchlogBoot).toBeUndefined();
    expect((window as BootWindow).__watchlogBootDone).toBe(true);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("uses configured lobby prefix, route patterns, backdrop sizes and TMDB pattern", async () => {
    const customBackdrop = "https://cdn.example.test/t/p/original/custom.jpg";
    const lobby = lobbyState({
      status: "final_round",
      current_movie: null,
      finalists: [finalistRef({ movie: movieSummary({ backdrop_path: customBackdrop }) })],
    });
    const config = {
      ...BOOT_CONFIG,
      lobbyShellPrefix: "rooms/",
      spaPatterns: ["rooms/[^/]+"],
      tmdbImagePattern: "^(https?://cdn\\.example\\.test/t/p/)([^/]+)(/.+)$",
      tmdbImageFlags: "",
      backdropSizes: ["w500", "w780"],
    };
    const fetchMock = fetchFor(lobby);
    window.history.replaceState({}, "", "/rooms/room-1");
    const run = new Function("window", "document", "fetch", bootPreloadSource) as (
      targetWindow: Window,
      targetDocument: Document,
      targetFetch: typeof fetch,
    ) => void;
    withBootConfig(
      () => run(window, document, fetchMock as unknown as typeof fetch),
      JSON.stringify(config),
    );
    const boot = (window as BootWindow).__watchlogBoot;
    await boot?.ready;

    expect(boot?.lobbyId).toBe("room-1");
    expect(boot?.lobby).toEqual(lobby);
    expect(fetchMock).toHaveBeenCalledWith("/api/lobby/room-1/", expect.any(Object));
    const links = preloadLinks();
    expect(links).toHaveLength(1);
    expect(linkAttributes(links[0])).toEqual({
      href: "https://cdn.example.test/t/p/w780/custom.jpg",
      srcSet:
        "https://cdn.example.test/t/p/w500/custom.jpg 500w, https://cdn.example.test/t/p/w780/custom.jpg 780w",
      sizes: "100vw",
    });
  });

  it.each([
    ["missing fields", JSON.stringify({ lobbyShellPrefix: "lobby/" })],
    ["an invalid TMDB pattern", JSON.stringify({ ...BOOT_CONFIG, tmdbImagePattern: "([" })],
    ["an invalid size token", JSON.stringify({ ...BOOT_CONFIG, backdropSizes: ["large"] })],
  ])("ignores boot config with %s", (_label, rawConfig) => {
    const fetchMock = vi.fn();
    window.history.replaceState({}, "", "/lobby/invalid-config");
    const run = new Function("window", "document", "fetch", bootPreloadSource) as (
      targetWindow: Window,
      targetDocument: Document,
      targetFetch: typeof fetch,
    ) => void;
    withBootConfig(() => run(window, document, fetchMock as unknown as typeof fetch), rawConfig);

    expect((window as BootWindow).__watchlogBoot).toBeUndefined();
    expect((window as BootWindow).__watchlogBootDone).toBe(true);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("does nothing when boot data is already superseded", () => {
    const fetchMock = vi.fn();
    (window as BootWindow).__watchlogBootSuperseded = true;
    runBootPreload("/lobby/lobby-superseded", fetchMock);

    expect((window as BootWindow).__watchlogBoot).toBeUndefined();
    expect((window as BootWindow).__watchlogBootDone).toBe(true);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(preloadLinks()).toHaveLength(0);
  });

  it("drops in-flight session and lobby results once boot data is superseded", async () => {
    const resolvers: Record<string, (value: unknown) => void> = {};
    const fetchMock = vi.fn(
      (input: string) =>
        new Promise((resolve) => {
          resolvers[input] = resolve;
        }),
    );
    runBootPreload("/lobby/superseded-midflight", fetchMock);
    await flush();
    const boot = (window as BootWindow).__watchlogBoot;
    expect(boot).toBeDefined();
    expect(fetchMock).toHaveBeenCalledTimes(1);

    (window as BootWindow).__watchlogBootSuperseded = true;
    resolvers["/api/auth/session"](jsonResponse(session));
    await flush();
    await boot?.ready;

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(boot?.session).toBeNull();
    expect(boot?.lobby).toBeNull();
    expect(preloadLinks()).toHaveLength(0);
  });

  it.each(stageCases)(
    "seeds the lobby and preloads the $stage LCP image",
    async ({ stage, lobby, expected }) => {
      const fetchMock = fetchFor(lobby);
      const id = `lobby-${stage}`;
      runBootPreload(`/lobby/${id}`, fetchMock);
      await flush();

      const boot = (window as BootWindow).__watchlogBoot;
      expect(boot?.lobbyId).toBe(id);
      expect(boot?.lobby).toEqual(lobby);
      expect(boot?.session).toEqual(session);
      expect(fetchMock).toHaveBeenCalledWith("/api/auth/session", expect.any(Object));
      expect(fetchMock).toHaveBeenCalledWith(`/api/lobby/${id}/`, expect.any(Object));

      const links = preloadLinks();
      expect(links).toHaveLength(1);
      expect(linkAttributes(links[0])).toEqual(expected);
      expect(links[0]).toHaveAttribute("data-preload-owner", "lobby");
    },
  );

  it("does not preload a lobby image after navigating away before the lobby fetch resolves", async () => {
    const resolvers: Record<string, (value: unknown) => void> = {};
    const fetchMock = vi.fn(
      (input: string) =>
        new Promise((resolve) => {
          resolvers[input] = resolve;
        }),
    );
    const lobby = stageCases[0].lobby;
    runBootPreload("/lobby/navigated-away", fetchMock);
    const boot = (window as BootWindow).__watchlogBoot;
    await flush();

    resolvers["/api/auth/session"](jsonResponse(session));
    await flush();
    window.history.replaceState({}, "", "/about");
    resolvers["/api/lobby/navigated-away/"](jsonResponse({ lobby }));
    await boot?.ready;

    expect(boot?.lobby).toEqual(lobby);
    expect(preloadLinks()).toHaveLength(0);
  });

  it("loads the playing room without an image preload", async () => {
    const fetchMock = fetchFor(playingLobby);
    runBootPreload("/lobby/lobby-playing", fetchMock);
    await flush();

    const boot = (window as BootWindow).__watchlogBoot;
    expect(boot?.lobbyId).toBe("lobby-playing");
    expect(boot?.lobby).toEqual(playingLobby);
    expect(boot?.session).toEqual(session);
    expect(preloadLinks()).toHaveLength(0);
  });

  it("loads session and lobby data for a waiting room without an image preload", async () => {
    const lobby = lobbyState({ status: "ready", current_movie: null, finalists: [] });
    const fetchMock = fetchFor(lobby);
    runBootPreload("/lobby/waiting-1", fetchMock);
    await flush();

    const boot = (window as BootWindow).__watchlogBoot;
    expect(boot?.lobbyId).toBe("waiting-1");
    expect(boot?.lobby).toEqual(lobby);
    expect(boot?.session).toEqual(session);
    expect(preloadLinks()).toHaveLength(0);
  });

  it("leaves non-lobby paths untouched", () => {
    const fetchMock = vi.fn();
    runBootPreload("/about", fetchMock);

    expect((window as BootWindow).__watchlogBoot).toBeUndefined();
    expect((window as BootWindow).__watchlogBootDone).toBe(true);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(preloadLinks()).toHaveLength(0);
  });

  it("ignores malformed percent-encoded lobby paths without throwing", () => {
    const fetchMock = vi.fn();
    expect(() => runBootPreload("/lobby/%E0%A4%A", fetchMock)).not.toThrow();

    expect((window as BootWindow).__watchlogBoot).toBeUndefined();
    expect((window as BootWindow).__watchlogBootDone).toBe(true);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(preloadLinks()).toHaveLength(0);
  });

  it("ignores a double-leading-slash lobby path", () => {
    const fetchMock = vi.fn();
    const fakeWindow: {
      location: { pathname: string };
      __watchlogBoot?: unknown;
      __watchlogBootDone?: boolean;
    } = { location: { pathname: "//lobby/abc" } };
    const run = new Function("window", "document", "fetch", bootPreloadSource) as (
      targetWindow: typeof fakeWindow,
      targetDocument: Document,
      targetFetch: typeof fetch,
    ) => void;
    withBootConfig(() => run(fakeWindow, document, fetchMock as typeof fetch));

    expect(fakeWindow.__watchlogBoot).toBeUndefined();
    expect(fakeWindow.__watchlogBootDone).toBe(true);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    ["member", memberSession],
    ["guest", guestSession],
  ])("fetches the lobby only after the %s session resolves", async (_mode, sessionPayload) => {
    const lobby = lobbyState({
      status: "final_round",
      current_movie: null,
      finalists: [finalistRef({ movie: movieSummary({ backdrop_path: backdrop }) })],
    });
    const resolvers: Record<string, (value: unknown) => void> = {};
    const fetchMock = vi.fn(
      (input: string) =>
        new Promise((resolve) => {
          resolvers[input] = resolve;
        }),
    );
    runBootPreload("/lobby/ready-1", fetchMock);

    const boot = (window as BootWindow).__watchlogBoot;
    expect(boot?.ready).toBeInstanceOf(Promise);
    let settled = false;
    void boot?.ready?.then(() => {
      settled = true;
    });
    await flush();
    expect(settled).toBe(false);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith("/api/auth/session", expect.any(Object));
    expect(fetchMock).not.toHaveBeenCalledWith("/api/lobby/ready-1/", expect.any(Object));
    expect(boot?.session).toBeNull();
    expect(boot?.lobby).toBeNull();

    resolvers["/api/auth/session"](jsonResponse(sessionPayload));
    await flush();
    expect(settled).toBe(false);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock).toHaveBeenCalledWith("/api/lobby/ready-1/", expect.any(Object));

    resolvers["/api/lobby/ready-1/"](jsonResponse({ lobby }));
    await boot?.ready;
    expect(settled).toBe(true);
    expect(boot?.session).toEqual(sessionPayload);
    expect(boot?.lobby).toEqual(lobby);
    expect(preloadLinks()).toHaveLength(1);
  });

  it.each([
    ["anonymous", anonymousSession],
    ["unknown", unknownSession],
    ["missing", null],
  ])("never requests the lobby for a %s session", async (mode, sessionPayload) => {
    const fetchMock = fetchFor(playingLobby, sessionPayload);
    runBootPreload(`/lobby/skip-${mode}`, fetchMock);

    const boot = (window as BootWindow).__watchlogBoot;
    await boot?.ready;

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith("/api/auth/session", expect.any(Object));
    expect(fetchMock).not.toHaveBeenCalledWith(`/api/lobby/skip-${mode}/`, expect.any(Object));
    expect(boot?.session).toEqual(sessionPayload);
    expect(boot?.lobby).toBeNull();
    expect(preloadLinks()).toHaveLength(0);
  });

  it("aborts a stalled session fetch on timeout and resolves ready with null data", async () => {
    vi.useFakeTimers();
    let signal: AbortSignal | undefined;
    const fetchMock = vi.fn((_input: string, options?: RequestInit) => {
      signal = options?.signal ?? undefined;
      return new Promise(() => {});
    });
    runBootPreload("/lobby/stalled-session", fetchMock);
    const boot = (window as BootWindow).__watchlogBoot;

    await vi.advanceTimersByTimeAsync(5_000);

    await expect(boot?.ready).resolves.toBe(boot);
    expect(signal?.aborted).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(boot?.session).toBeNull();
    expect(boot?.lobby).toBeNull();
    expect(preloadLinks()).toHaveLength(0);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("aborts a stalled lobby fetch on timeout and keeps the session without a preload", async () => {
    vi.useFakeTimers();
    let lobbySignal: AbortSignal | undefined;
    const fetchMock = vi.fn((input: string, options?: RequestInit) => {
      if (input === "/api/auth/session") return Promise.resolve(jsonResponse(memberSession));
      lobbySignal = options?.signal ?? undefined;
      return new Promise(() => {});
    });
    runBootPreload("/lobby/stalled-lobby", fetchMock);
    const boot = (window as BootWindow).__watchlogBoot;

    await vi.advanceTimersByTimeAsync(5_000);

    await expect(boot?.ready).resolves.toBe(boot);
    expect(lobbySignal?.aborted).toBe(true);
    expect(boot?.session).toEqual(memberSession);
    expect(boot?.lobby).toBeNull();
    expect(preloadLinks()).toHaveLength(0);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("clears read timers after a timely boot response", async () => {
    vi.useFakeTimers();
    runBootPreload("/lobby/fast-lobby", fetchFor(playingLobby));
    const boot = (window as BootWindow).__watchlogBoot;

    await vi.advanceTimersByTimeAsync(0);
    await expect(boot?.ready).resolves.toBe(boot);

    expect(vi.getTimerCount()).toBe(0);
    expect(boot?.lobby).toEqual(playingLobby);
  });

  it("resolves ready with null data when the session fetch fails without requesting the lobby", async () => {
    const fetchMock = vi.fn(async (input: string) => {
      if (input === "/api/auth/session") throw new Error("network down");
      return { ok: false, json: async () => null };
    });
    runBootPreload("/lobby/fail-1", fetchMock);

    const boot = (window as BootWindow).__watchlogBoot;
    await boot?.ready;

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith("/api/auth/session", expect.any(Object));
    expect(boot?.session).toBeNull();
    expect(boot?.lobby).toBeNull();
    expect(preloadLinks()).toHaveLength(0);
  });

  it.each([
    ["member fetch failure", memberSession, "reject"],
    ["guest non-OK response", guestSession, "non-ok"],
  ] as const)(
    "resolves with no lobby, preload or error when the %s lobby request fails",
    async (_label, sessionPayload, failure) => {
      const fetchMock = vi.fn(async (input: string) => {
        if (input === "/api/auth/session") return jsonResponse(sessionPayload);
        if (input.startsWith("/api/lobby/")) {
          if (failure === "reject") throw new Error("lobby down");
          return { ok: false, status: 500, json: async () => ({ error: "lobby down" }) };
        }
        return jsonResponse(null);
      });
      const id = "lobby-failure";

      expect(() => runBootPreload(`/lobby/${id}`, fetchMock)).not.toThrow();
      const boot = (window as BootWindow).__watchlogBoot;
      await expect(boot?.ready).resolves.toBe(boot);

      expect(fetchMock).toHaveBeenCalledWith("/api/auth/session", expect.any(Object));
      expect(fetchMock).toHaveBeenCalledWith(`/api/lobby/${id}/`, expect.any(Object));
      expect(fetchMock).toHaveBeenCalledTimes(2);
      expect(boot?.session).toEqual(sessionPayload);
      expect(boot?.lobby).toBeNull();
      expect(preloadLinks()).toHaveLength(0);
    },
  );

  it.each(stageCases)(
    "matches the startup preload targets for the $stage stage",
    async ({ stage, lobby, expected }) => {
      const id = `lobby-${stage}`;
      runBootPreload(`/lobby/${id}`, fetchFor(lobby));
      await flush();

      vi.resetModules();
      const { startRoutePrefetch } = await import("../lib/startup");
      const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      startRoutePrefetch(client, `/lobby/${id}`);
      await flush();

      expect(preloadLinks()).toHaveLength(1);
      expect(linkAttributes(preloadLinks()[0])).toEqual(expected);
    },
  );

  it("does not append a duplicate preload link when boot-preload follows startup", async () => {
    const { stage, lobby, expected } = stageCases[0];
    const id = `lobby-${stage}`;
    window.history.replaceState({}, "", `/lobby/${id}`);
    vi.resetModules();
    const { startRoutePrefetch } = await import("../lib/startup");
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    (window as BootWindow).__watchlogBoot = { lobbyId: id, lobby, session };
    startRoutePrefetch(client, `/lobby/${id}`);
    await flush();
    expect(preloadLinks()).toHaveLength(1);

    runBootPreload(`/lobby/${id}`, fetchFor(lobby));
    await flush();

    const links = preloadLinks();
    expect(links).toHaveLength(1);
    expect(linkAttributes(links[0])).toEqual(expected);
  });
});

describe("boot-preload route alignment", () => {
  beforeEach(() => {
    document.head.innerHTML = "";
    delete (window as BootWindow).__watchlogBoot;
    delete (window as BootWindow).__watchlogBootDone;
    delete (window as BootWindow).__watchlogBootSuperseded;
  });

  const paths = [
    ...new Set([
      ...spaRouteCases.known_routes,
      ...spaRouteCases.missing_routes,
      "/lobby/abc/",
      "/lobby/a%2Fb/",
      "/lobby/%E0%A4%A",
    ]),
  ];

  it.each(paths)("matches the shared lobby route policy for %s", async (path) => {
    const fetchMock = vi.fn(async () => jsonResponse(null));
    runBootPreload(path, fetchMock);
    const boot = (window as BootWindow).__watchlogBoot;
    const expectedId = lobbyIdFromPath(path);

    if (expectedId) {
      expect(boot?.lobbyId).toBe(expectedId);
      await boot?.ready;
      expect(fetchMock).toHaveBeenCalledWith("/api/auth/session", expect.any(Object));
    } else {
      expect(boot).toBeUndefined();
      await flush();
      expect(fetchMock).not.toHaveBeenCalled();
    }
    expect((window as BootWindow).__watchlogBootDone).toBe(true);
  });
});
