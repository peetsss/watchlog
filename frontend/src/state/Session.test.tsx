import { type QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/api")>();
  return {
    ...actual,
    api: {
      GET: vi.fn(),
      POST: vi.fn(),
    },
  };
});

import { api } from "../lib/api";
import { groupKeys, homeKeys, lobbyKeys } from "../lib/query-keys";
import { createTestQueryClient } from "../test/render";
import { clearSessionCache, SESSION_QUERY_KEY, SessionProvider, useSession } from "./Session";

const get = vi.mocked(api.GET);
const post = vi.mocked(api.POST);

type SessionEnvelope = {
  mode: "anonymous" | "member" | "guest";
  viewer: null | {
    id: string;
    name: string;
    initials: string;
    color: string;
    is_guest: boolean;
    email_verified: boolean;
    mode: "member" | "guest";
  };
  stats: null | { titles_watched: number; average_score: number | null };
  email: null | string;
};

const anonymous: SessionEnvelope = {
  mode: "anonymous",
  viewer: null,
  stats: null,
  email: null,
};

const member: SessionEnvelope = {
  mode: "member",
  viewer: {
    id: "1",
    name: "alice",
    initials: "AL",
    color: "#123456",
    is_guest: false,
    email_verified: true,
    mode: "member",
  },
  stats: { titles_watched: 3, average_score: 8.2 },
  email: "alice@example.com",
};

const guest: SessionEnvelope = {
  mode: "guest",
  viewer: {
    id: "guest-1",
    name: "Riley",
    initials: "RI",
    color: "#654321",
    is_guest: true,
    email_verified: false,
    mode: "guest",
  },
  stats: null,
  email: null,
};

function response(data: unknown) {
  return { data, response: new Response(null, { status: 200 }) };
}

function seedUserQueries(queryClient: QueryClient) {
  queryClient.setQueryData(groupKeys.list(), []);
  queryClient.setQueryData(groupKeys.watchlist("group-1"), []);
  queryClient.setQueryData(homeKeys.all, {});
  queryClient.setQueryData(lobbyKeys.active(), null);
}

function expectUserQueriesCleared(queryClient: QueryClient) {
  expect(queryClient.getQueryData(groupKeys.list())).toBeUndefined();
  expect(queryClient.getQueryData(groupKeys.watchlist("group-1"))).toBeUndefined();
  expect(queryClient.getQueryData(homeKeys.all)).toBeUndefined();
  expect(queryClient.getQueryData(lobbyKeys.active())).toBeUndefined();
  expect(
    queryClient
      .getQueryCache()
      .getAll()
      .every((query) => query.queryKey[0] === "session"),
  ).toBe(true);
}

function LocationProbe() {
  const location = useLocation();
  return <output data-testid="location">{`${location.pathname}${location.search}`}</output>;
}

function renderSession(pathname = "/account") {
  const queryClient = createTestQueryClient();
  const hook = renderHook(() => useSession(), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={[pathname]}>
          <SessionProvider>{children}</SessionProvider>
          <LocationProbe />
        </MemoryRouter>
      </QueryClientProvider>
    ),
  });

  return { queryClient, ...hook };
}

describe("SessionProvider", () => {
  beforeEach(() => {
    get.mockReset();
    post.mockReset();
    delete (window as Window & { __watchlogBoot?: unknown }).__watchlogBoot;
    delete (window as Window & { __watchlogBootSuperseded?: boolean }).__watchlogBootSuperseded;
  });

  it("reuses a pending boot session without fetching", async () => {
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
    (window as Window & { __watchlogBoot?: unknown }).__watchlogBoot = boot;
    const { result } = renderSession();

    expect(result.current.status).toBe("loading");
    await act(async () => {
      await Promise.resolve();
    });
    expect(get).not.toHaveBeenCalled();

    boot.session = member;
    resolveReady();

    await waitFor(() => expect(result.current.status).toBe("member"));
    expect(get).not.toHaveBeenCalled();
  });

  it("starts in loading", () => {
    get.mockReturnValue(new Promise(() => {}));

    const { result } = renderSession();

    expect(result.current.status).toBe("loading");
  });

  it("maps an anonymous session", async () => {
    get.mockResolvedValue(response(anonymous) as never);

    const { result } = renderSession();

    await waitFor(() => expect(result.current.status).toBe("anonymous"));
    expect(result.current.person).toBeNull();
    expect(result.current.emailVerified).toBe(false);
  });

  it("maps a member session and person", async () => {
    get.mockResolvedValue(response(member) as never);

    const { result } = renderSession();

    await waitFor(() => expect(result.current.status).toBe("member"));
    expect(result.current.person).toEqual({
      id: "1",
      name: "alice",
      short: "AL",
      color: "#123456",
    });
    expect(result.current.email).toBe("alice@example.com");
    expect(result.current.emailVerified).toBe(true);
    expect(result.current.stats).toEqual({ titles_watched: 3, average_score: 8.2 });
  });

  it("maps a guest session", async () => {
    get.mockResolvedValue(
      response({
        ...member,
        mode: "guest",
        viewer: {
          ...(member.viewer as NonNullable<SessionEnvelope["viewer"]>),
          mode: "guest",
          is_guest: true,
          email_verified: false,
        },
        email: null,
      }) as never,
    );

    const { result } = renderSession();

    await waitFor(() => expect(result.current.status).toBe("guest"));
    expect(result.current.person?.name).toBe("alice");
    expect(result.current.emailVerified).toBe(false);
  });

  it("signs in as a guest and seeds the session", async () => {
    get.mockResolvedValue(response(anonymous) as never);
    post.mockResolvedValue(response(guest) as never);

    const { result, queryClient } = renderSession();
    await waitFor(() => expect(result.current.status).toBe("anonymous"));
    seedUserQueries(queryClient);

    let person: { id: string; name: string; short: string; color: string } | null = null;
    await act(async () => {
      person = await result.current.signInAsGuest("Riley");
    });

    expect(post).toHaveBeenCalledWith("/api/auth/guest", {
      body: { display_name: "Riley" },
    });
    expect(get).toHaveBeenCalledTimes(1);
    expectUserQueriesCleared(queryClient);
    expect(person).toEqual({ id: "guest-1", name: "Riley", short: "RI", color: "#654321" });
    await waitFor(() => expect(result.current.status).toBe("guest"));
    expect(result.current.person?.name).toBe("Riley");
    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(guest);
    expect(queryClient.getQueryState(SESSION_QUERY_KEY)?.isInvalidated).toBe(false);
  });

  it("does not let an in-flight session fetch overwrite a guest sign-in", async () => {
    let resolveGet: ((value: unknown) => void) | undefined;
    get.mockReturnValue(
      new Promise((resolve) => {
        resolveGet = resolve;
      }) as never,
    );
    post.mockResolvedValue(response(guest) as never);

    const { result, queryClient } = renderSession();
    await act(async () => {
      await result.current.signInAsGuest("Riley");
    });
    await waitFor(() => expect(result.current.status).toBe("guest"));

    await act(async () => {
      resolveGet?.(response(anonymous));
      await Promise.resolve();
    });

    expect(result.current.status).toBe("guest");
    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(guest);
  });

  it("rejects a malformed guest envelope without clearing the cache", async () => {
    get.mockResolvedValue(response(anonymous) as never);
    post.mockResolvedValue(response(anonymous) as never);

    const { result, queryClient } = renderSession();
    await waitFor(() => expect(result.current.status).toBe("anonymous"));
    seedUserQueries(queryClient);

    await expect(result.current.signInAsGuest("Riley")).rejects.toThrow(
      "The guest session did not return a viewer.",
    );
    expect(queryClient.getQueryData(groupKeys.list())).toEqual([]);
    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(anonymous);
  });

  it("keeps the cache untouched when guest creation fails", async () => {
    get.mockResolvedValue(response(anonymous) as never);
    post.mockRejectedValue(new Error("network down"));

    const { result, queryClient } = renderSession();
    await waitFor(() => expect(result.current.status).toBe("anonymous"));
    seedUserQueries(queryClient);

    await expect(result.current.signInAsGuest("Riley")).rejects.toThrow("network down");
    expect(queryClient.getQueryData(groupKeys.list())).toEqual([]);
    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(anonymous);
  });

  it("surfaces a session error and retries", async () => {
    get
      .mockRejectedValueOnce(new Error("API is down"))
      .mockResolvedValue(response(anonymous) as never);

    const { result } = renderSession();

    await waitFor(() => expect(result.current.status).toBe("error"));
    expect(result.current.error).toBeInstanceOf(Error);

    act(() => result.current.retry());

    await waitFor(() => expect(result.current.status).toBe("anonymous"));
  });

  it("signs in and seeds a member session", async () => {
    get.mockResolvedValueOnce(response(anonymous) as never);
    post.mockResolvedValue(response(member) as never);

    const { result, queryClient } = renderSession();
    await waitFor(() => expect(result.current.status).toBe("anonymous"));
    get.mockReturnValue(new Promise(() => {}) as never);
    seedUserQueries(queryClient);

    await act(async () => {
      await result.current.signIn("alice", "correct horse");
    });

    expect(post).toHaveBeenCalledWith("/api/auth/login", {
      body: { identifier: "alice", password: "correct horse" },
    });
    expectUserQueriesCleared(queryClient);
    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(member);
    await waitFor(() => expect(result.current.person?.name).toBe("alice"));
  });

  it("registers and preserves the email in the cached session", async () => {
    get.mockResolvedValueOnce(response(anonymous) as never);
    post.mockResolvedValue(response(member) as never);

    const { result, queryClient } = renderSession();
    await waitFor(() => expect(result.current.status).toBe("anonymous"));
    get.mockReturnValue(new Promise(() => {}) as never);
    seedUserQueries(queryClient);

    await act(async () => {
      await result.current.register("alice", "alice@example.com", "correct horse");
    });

    expect(post).toHaveBeenCalledWith("/api/auth/register", {
      body: { username: "alice", email: "alice@example.com", password: "correct horse" },
    });
    expectUserQueriesCleared(queryClient);
    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(member);
    await waitFor(() => expect(result.current.email).toBe("alice@example.com"));
  });

  it("leaves a member page for auth after signing out", async () => {
    get.mockResolvedValue(response(member) as never);
    post.mockResolvedValue(response(anonymous) as never);

    const { result } = renderSession();
    await waitFor(() => expect(result.current.status).toBe("member"));

    await act(async () => {
      await result.current.signOut();
    });

    expect(screen.getByTestId("location")).toHaveTextContent("/auth");
  });

  it("keeps signing out gated until a clean /auth redirect after non-home sign-out", async () => {
    get.mockResolvedValue(response(member) as never);
    let resolveLogout: (value: unknown) => void = () => {};
    post.mockReturnValue(
      new Promise((resolve) => {
        resolveLogout = resolve;
      }) as never,
    );

    const { result } = renderSession("/account?tab=security");
    await waitFor(() => expect(result.current.status).toBe("member"));

    let pending: Promise<void> = Promise.resolve();
    act(() => {
      pending = result.current.signOut();
    });
    await waitFor(() => expect(result.current.signingOut).toBe(true));
    expect(screen.getByTestId("location")).toHaveTextContent("/account?tab=security");

    await act(async () => {
      resolveLogout(response(null));
      await pending;
    });

    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/auth"));
    await waitFor(() => expect(result.current.signingOut).toBe(false));
    expect(screen.getByTestId("location").textContent).toBe("/auth");
  });

  it("stays on the landing page when signing out from the root", async () => {
    get.mockResolvedValue(response(member) as never);
    post.mockResolvedValue(response(anonymous) as never);

    const { result } = renderSession("/");
    await waitFor(() => expect(result.current.status).toBe("member"));

    await act(async () => {
      await result.current.signOut();
    });

    expect(screen.getByTestId("location")).toHaveTextContent("/");
  });

  it("clears non-session queries even when logout rejects", async () => {
    get.mockResolvedValue(response(member) as never);
    post.mockRejectedValue(new Error("offline"));

    const { result, queryClient } = renderSession();
    await waitFor(() => expect(result.current.status).toBe("member"));
    queryClient.setQueryData(["groups", "list"], { groups: [] });

    await act(async () => {
      await expect(result.current.signOut()).rejects.toThrow("offline");
    });

    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(anonymous);
    expect(queryClient.getQueryData(["groups", "list"])).toBeUndefined();
    expect(result.current.signingOut).toBe(false);
  });

  it("clears the session before the logout request settles", async () => {
    get.mockResolvedValue(response(member) as never);
    let resolveLogout: (value: unknown) => void = () => {};
    post.mockReturnValue(
      new Promise((resolve) => {
        resolveLogout = resolve;
      }) as never,
    );

    const { result, queryClient } = renderSession();
    await waitFor(() => expect(result.current.status).toBe("member"));
    queryClient.setQueryData(["groups", "list"], { groups: [] });

    let pending: Promise<void> = Promise.resolve();
    act(() => {
      pending = result.current.signOut();
    });

    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(anonymous);
    expect(queryClient.getQueryData(["groups", "list"])).toBeUndefined();
    expect(result.current.signingOut).toBe(true);

    await act(async () => {
      resolveLogout(response(null));
      await pending;
    });

    expect(result.current.signingOut).toBe(false);
  });

  it("ignores a session refetch that resolves while sign out is pending", async () => {
    get.mockResolvedValueOnce(response(member) as never);
    const { result, queryClient } = renderSession();
    await waitFor(() => expect(result.current.status).toBe("member"));

    let resolveRefetch: (value: unknown) => void = () => {};
    get.mockReturnValue(
      new Promise((resolve) => {
        resolveRefetch = resolve;
      }) as never,
    );
    act(() => {
      void queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY });
    });
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));

    let resolveLogout: (value: unknown) => void = () => {};
    post.mockReturnValue(
      new Promise((resolve) => {
        resolveLogout = resolve;
      }) as never,
    );
    let pending: Promise<void> = Promise.resolve();
    act(() => {
      pending = result.current.signOut();
    });
    await waitFor(() => expect(result.current.status).toBe("anonymous"));

    await act(async () => {
      resolveRefetch(response(member));
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(anonymous);
    expect(result.current.status).toBe("anonymous");
    expect(result.current.viewer).toBeNull();
    expect(result.current.signingOut).toBe(true);

    await act(async () => {
      resolveLogout(response(null));
      await pending;
    });

    expect(result.current.status).toBe("anonymous");
    expect(result.current.signingOut).toBe(false);
  });

  it("does not start a second logout while one is pending", async () => {
    get.mockResolvedValue(response(member) as never);
    let resolveLogout: (value: unknown) => void = () => {};
    post.mockReturnValue(
      new Promise((resolve) => {
        resolveLogout = resolve;
      }) as never,
    );

    const { result } = renderSession();
    await waitFor(() => expect(result.current.status).toBe("member"));

    let first: Promise<void> = Promise.resolve();
    let second: Promise<void> = Promise.resolve();
    act(() => {
      first = result.current.signOut();
      second = result.current.signOut();
    });

    expect(post).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveLogout(response(null));
      await Promise.all([first, second]);
    });

    expect(result.current.signingOut).toBe(false);
  });

  it("ends the signing-out state when the logout request aborts", async () => {
    get.mockResolvedValue(response(member) as never);
    const controller = new AbortController();
    const timeoutSpy = vi.spyOn(AbortSignal, "timeout").mockReturnValue(controller.signal);
    post.mockImplementation(
      ((_path: string, options: { signal: AbortSignal }) =>
        new Promise((_resolve, reject) => {
          options.signal.addEventListener("abort", () =>
            reject(new DOMException("Aborted", "AbortError")),
          );
        })) as never,
    );

    try {
      const { result, queryClient } = renderSession();
      await waitFor(() => expect(result.current.status).toBe("member"));

      let pending: Promise<void> = Promise.resolve();
      act(() => {
        pending = result.current.signOut();
      });
      await waitFor(() => expect(result.current.signingOut).toBe(true));
      expect(post).toHaveBeenCalledWith(
        "/api/auth/logout",
        expect.objectContaining({ signal: controller.signal, keepalive: true }),
      );

      controller.abort();
      await act(async () => {
        await expect(pending).rejects.toThrow();
      });

      expect(result.current.signingOut).toBe(false);
      expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(anonymous);
    } finally {
      timeoutSpy.mockRestore();
    }
  });

  it("releases the sign-out lock after success and failure", async () => {
    get.mockResolvedValue(response(member) as never);
    post.mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce(response(null) as never);

    const { result } = renderSession();
    await waitFor(() => expect(result.current.status).toBe("member"));

    await act(async () => {
      await expect(result.current.signOut()).rejects.toThrow("offline");
    });
    await act(async () => {
      await result.current.signOut();
    });

    expect(post).toHaveBeenCalledTimes(2);
    expect(result.current.signingOut).toBe(false);
  });

  it("ignores a session refetch that starts while sign out is pending", async () => {
    get.mockResolvedValueOnce(response(member) as never);
    const { result, queryClient } = renderSession();
    await waitFor(() => expect(result.current.status).toBe("member"));

    let resolveLogout: (value: unknown) => void = () => {};
    post.mockReturnValue(
      new Promise((resolve) => {
        resolveLogout = resolve;
      }) as never,
    );
    let pending: Promise<void> = Promise.resolve();
    act(() => {
      pending = result.current.signOut();
    });
    await waitFor(() => expect(result.current.signingOut).toBe(true));

    let resolveRefetch: (value: unknown) => void = () => {};
    get.mockReturnValue(
      new Promise((resolve) => {
        resolveRefetch = resolve;
      }) as never,
    );
    act(() => {
      void queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY });
    });
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));

    await act(async () => {
      resolveLogout(response(null));
      await pending;
    });
    await act(async () => {
      resolveRefetch(response(member));
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(anonymous);
    expect(result.current.status).toBe("anonymous");
  });

  it("clearSessionCache resets the session and removes user queries", async () => {
    const queryClient = createTestQueryClient();
    queryClient.setQueryData(SESSION_QUERY_KEY, member);
    seedUserQueries(queryClient);

    clearSessionCache(queryClient);

    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(anonymous);
    expectUserQueriesCleared(queryClient);
    await waitFor(() =>
      expect(queryClient.getQueryState(SESSION_QUERY_KEY)?.isInvalidated).toBe(true),
    );
  });

  it("throws outside the provider", () => {
    expect(() => renderHook(() => useSession())).toThrow(
      "useSession must be used within SessionProvider",
    );
  });
});
