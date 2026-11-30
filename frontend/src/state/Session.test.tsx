import { QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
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
import { createTestQueryClient } from "../test/render";
import {
  clearSessionCache,
  SESSION_QUERY_KEY,
  SessionProvider,
  useSession,
} from "./Session";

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

function response(data: unknown) {
  return { data, response: new Response(null, { status: 200 }) };
}

function renderSession() {
  const queryClient = createTestQueryClient();
  const hook = renderHook(() => useSession(), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>
        <SessionProvider>{children}</SessionProvider>
      </QueryClientProvider>
    ),
  });

  return { queryClient, ...hook };
}

describe("SessionProvider", () => {
  beforeEach(() => {
    get.mockReset();
    post.mockReset();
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

  it("surfaces a session error and retries", async () => {
    get.mockRejectedValueOnce(new Error("API is down")).mockResolvedValue(response(anonymous) as never);

    const { result } = renderSession();

    await waitFor(() => expect(result.current.status).toBe("error"));
    expect(result.current.error).toBeInstanceOf(Error);

    act(() => result.current.retry());

    await waitFor(() => expect(result.current.status).toBe("anonymous"));
  });

  it("signs in and seeds a member session", async () => {
    get.mockResolvedValue(response(anonymous) as never);
    post.mockResolvedValue(
      response({
        viewer: {
          id: 1,
          username: "alice",
          initials: "AL",
          color: "#123456",
          email_verified: true,
          mode: "member",
        },
      }) as never,
    );

    const { result } = renderSession();
    await waitFor(() => expect(result.current.status).toBe("anonymous"));

    get.mockResolvedValue(response(member) as never);
    await act(async () => {
      await result.current.signIn("alice", "correct horse");
    });

    expect(post).toHaveBeenCalledWith("/api/auth/login", {
      body: { identifier: "alice", password: "correct horse" },
    });
    await waitFor(() => expect(result.current.status).toBe("member"));
    expect(result.current.person?.name).toBe("alice");
  });

  it("registers and preserves the email in the cached session", async () => {
    get.mockResolvedValue(response(anonymous) as never);
    post.mockResolvedValue(
      response({
        viewer: {
          id: 1,
          username: "alice",
          initials: "AL",
          color: "#123456",
          email_verified: false,
          mode: "member",
        },
      }) as never,
    );

    const { result } = renderSession();
    await waitFor(() => expect(result.current.status).toBe("anonymous"));

    get.mockResolvedValue(response(member) as never);
    await act(async () => {
      await result.current.register("alice", "alice@example.com", "correct horse");
    });

    expect(post).toHaveBeenCalledWith("/api/auth/register", {
      body: { username: "alice", email: "alice@example.com", password: "correct horse" },
    });
    await waitFor(() => expect(result.current.email).toBe("alice@example.com"));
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
  });

  it("clearSessionCache resets the session and invalidates", async () => {
    const queryClient = createTestQueryClient();
    queryClient.setQueryData(SESSION_QUERY_KEY, member);

    clearSessionCache(queryClient);

    expect(queryClient.getQueryData(SESSION_QUERY_KEY)).toEqual(anonymous);
  });

  it("throws outside the provider", () => {
    expect(() => renderHook(() => useSession())).toThrow(
      "useSession must be used within SessionProvider",
    );
  });
});
