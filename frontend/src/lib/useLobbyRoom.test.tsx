import { QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api-lobby", () => ({
  useLobbyState: vi.fn(),
  performLobbyAction: vi.fn(),
  replaceLobbyIdeas: vi.fn(),
  leaveLobby: vi.fn(),
  lobbySocketUrl: (lobbyId: string) => `ws://test/${lobbyId}`,
}));

import { lobbyState } from "../test/fixtures";
import { createTestQueryClient } from "../test/render";
import { lobbyToView } from "./adapters";
import { ApiError } from "./api";
import { leaveLobby, performLobbyAction, replaceLobbyIdeas, useLobbyState } from "./api-lobby";
import { lobbyKeys, sessionKeys } from "./query-keys";
import { useLobbyRoom } from "./useLobbyRoom";

type CloseEventLike = { code: number };

class FakeWebSocket {
  static readonly OPEN = 1;
  static readonly CLOSED = 3;
  static instances: FakeWebSocket[] = [];

  readyState = 0;
  sent: string[] = [];
  closed: { code?: number; reason?: string } | null = null;
  onopen: (() => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onclose: ((event: CloseEventLike) => void) | null = null;

  constructor(readonly url: string) {
    FakeWebSocket.instances.push(this);
  }

  open(): void {
    this.readyState = FakeWebSocket.OPEN;
    this.onopen?.();
  }

  send(data: string): void {
    this.sent.push(data);
  }

  close(code?: number, reason?: string): void {
    this.readyState = FakeWebSocket.CLOSED;
    this.closed = { code, reason };
  }

  message(payload: unknown): void {
    this.onmessage?.({ data: JSON.stringify(payload) } as MessageEvent);
  }

  serverClose(code: number): void {
    this.readyState = FakeWebSocket.CLOSED;
    this.onclose?.({ code });
  }
}

const useLobbyStateMock = vi.mocked(useLobbyState);
const performLobbyActionMock = vi.mocked(performLobbyAction);
const replaceLobbyIdeasMock = vi.mocked(replaceLobbyIdeas);
const leaveLobbyMock = vi.mocked(leaveLobby);

function renderRoom(
  lobbyId: string | undefined = "lobby-1",
  stateQuery?: {
    data: ReturnType<typeof lobbyToView> | null;
    error: Error | null;
  },
) {
  const queryClient = createTestQueryClient();
  const refetch = vi.fn().mockResolvedValue(undefined);
  useLobbyStateMock.mockReturnValue({
    data: stateQuery ? stateQuery.data : lobbyToView(lobbyState()),
    isPending: false,
    error: stateQuery?.error ?? null,
    refetch,
  } as never);

  const hook = renderHook(() => useLobbyRoom(lobbyId), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    ),
  });

  return { queryClient, refetch, ...hook };
}

function socket(): FakeWebSocket {
  const instance = FakeWebSocket.instances.at(-1);
  if (!instance) throw new Error("No websocket was created");
  return instance;
}

describe("useLobbyRoom", () => {
  beforeEach(() => {
    FakeWebSocket.instances = [];
    vi.stubGlobal("WebSocket", FakeWebSocket);
    vi.spyOn(Math, "random").mockReturnValue(0);
    performLobbyActionMock.mockReset();
    replaceLobbyIdeasMock.mockReset();
    leaveLobbyMock.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("connects and reports an open socket", () => {
    const { result } = renderRoom();

    expect(result.current.connection).toBe("connecting");
    act(() => socket().open());

    expect(result.current.connection).toBe("open");
  });

  it("applies lobby state and clears pending actions", () => {
    const { result, queryClient } = renderRoom();
    act(() => socket().open());
    act(() => socket().message({ type: "lobby.error", message: "Nope" }));
    expect(result.current.actionMessage).toBe("Nope");

    act(() =>
      socket().message({
        type: "lobby.state",
        lobby: lobbyState({ version: 4, status: "playing" }),
      }),
    );

    expect(queryClient.getQueryData(lobbyKeys.state("lobby-1"))).toMatchObject({
      version: 4,
    });
    expect(result.current.actionMessage).toBeNull();
  });

  it("ignores an older state version", () => {
    const { queryClient } = renderRoom();
    queryClient.setQueryData(lobbyKeys.state("lobby-1"), lobbyToView(lobbyState({ version: 5 })));

    act(() =>
      socket().message({
        type: "lobby.state",
        lobby: lobbyState({ version: 4 }),
      }),
    );

    expect(queryClient.getQueryData(lobbyKeys.state("lobby-1"))).toMatchObject({
      version: 5,
    });
  });

  it("handles removed and left messages", () => {
    const { result } = renderRoom();
    act(() => socket().message({ type: "lobby.removed" }));
    expect(result.current.closed).toBe("removed");

    act(() => socket().message({ type: "lobby.left" }));
    expect(result.current.closed).toBe("left");
  });

  it("handles a restart message", () => {
    const { result } = renderRoom();

    act(() =>
      socket().message({
        type: "lobby.restarted",
        new_lobby_uuid: "lobby-2",
      }),
    );

    expect(result.current.restartedTo).toBe("lobby-2");
  });

  it.each([
    [4401, "unauthorized"],
    [4403, "forbidden"],
    [4404, "not_found"],
    [4000, "left"],
  ] as const)("maps close code %s to %s", (code, closed) => {
    const { result } = renderRoom();

    act(() => socket().serverClose(code));

    expect(result.current.closed).toBe(closed);
  });

  it("invalidates the session on a 4401 close", () => {
    const { queryClient } = renderRoom();
    queryClient.setQueryData(sessionKeys.me(), { mode: "member" });
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");

    act(() => socket().serverClose(4401));

    expect(invalidate).toHaveBeenCalledWith({ queryKey: sessionKeys.me() });
  });

  it("keeps the removed reason when the server then closes 4403", () => {
    const { result } = renderRoom();

    act(() => socket().message({ type: "lobby.removed" }));
    act(() => socket().serverClose(4403));

    expect(result.current.closed).toBe("removed");
  });

  it("does not treat a 4001 close as missing after a restart", () => {
    const { result } = renderRoom();

    act(() =>
      socket().message({
        type: "lobby.restarted",
        new_lobby_uuid: "lobby-2",
      }),
    );
    act(() => socket().serverClose(4001));

    expect(result.current.closed).toBeNull();
    expect(result.current.restartedTo).toBe("lobby-2");
  });

  it("reconnects after an unknown close with backoff", () => {
    vi.useFakeTimers();
    const { result } = renderRoom();
    const first = socket();
    act(() => first.serverClose(1006));

    expect(result.current.connection).toBe("offline");
    expect(FakeWebSocket.instances).toHaveLength(1);

    act(() => vi.advanceTimersByTime(450));

    expect(FakeWebSocket.instances).toHaveLength(2);
  });

  it("polls REST while disconnected and stops once open", () => {
    vi.useFakeTimers();
    const { result, refetch } = renderRoom();

    act(() => vi.advanceTimersByTime(5_000));
    expect(refetch).toHaveBeenCalledOnce();

    act(() => socket().open());
    act(() => vi.advanceTimersByTime(5_000));
    expect(refetch).toHaveBeenCalledOnce();
    expect(result.current.connection).toBe("open");
  });

  it.each([
    [401, "unauthorized"],
    [403, "forbidden"],
    [404, "not_found"],
  ] as const)("maps a REST %s to %s", (status, closed) => {
    const { result } = renderRoom("lobby-1", {
      data: null,
      error: new ApiError("failed", "request_failed", status),
    });

    expect(result.current.closed).toBe(closed);
  });

  it("sends actions over an open socket", async () => {
    const { result } = renderRoom();
    act(() => socket().open());

    let sent = false;
    await act(async () => {
      sent = await result.current.send("ready");
    });

    expect(sent).toBe(true);
    expect(socket().sent).toEqual([JSON.stringify({ action: "ready" })]);
  });

  it("sends taste switches over the socket and waits for the broadcast state", async () => {
    const { result, queryClient } = renderRoom();
    queryClient.setQueryData(
      lobbyKeys.state("lobby-1"),
      lobbyToView(lobbyState({ use_group_taste: true, use_member_taste: true })),
    );
    act(() => socket().open());

    await act(async () => {
      expect(
        await result.current.send("taste", {
          use_group_taste: false,
          use_member_taste: true,
        }),
      ).toBe(true);
    });

    expect(socket().sent).toEqual([
      JSON.stringify({
        action: "taste",
        use_group_taste: false,
        use_member_taste: true,
      }),
    ]);
    expect(result.current.pendingAction).toBe("taste");
    expect(queryClient.getQueryData(lobbyKeys.state("lobby-1"))).toMatchObject({
      useGroupTaste: true,
      useMemberTaste: true,
    });

    act(() =>
      socket().message({
        type: "lobby.state",
        lobby: lobbyState({
          version: 4,
          use_group_taste: false,
          use_member_taste: true,
        }),
      }),
    );

    expect(queryClient.getQueryData(lobbyKeys.state("lobby-1"))).toMatchObject({
      version: 4,
      useGroupTaste: false,
      useMemberTaste: true,
    });
    expect(result.current.pendingAction).toBeNull();
  });

  it("falls back to REST while connecting", async () => {
    performLobbyActionMock.mockResolvedValue(lobbyToView(lobbyState({ version: 6 })));
    const { result, queryClient } = renderRoom();

    let sent = false;
    await act(async () => {
      sent = await result.current.send("ready", { movie_id: 4 });
    });

    expect(sent).toBe(true);
    expect(performLobbyActionMock).toHaveBeenCalledWith("lobby-1", "ready", {
      movie_id: 4,
    });
    expect(queryClient.getQueryData(lobbyKeys.state("lobby-1"))).toMatchObject({
      version: 6,
    });
  });

  it("surfaces action errors", async () => {
    performLobbyActionMock.mockRejectedValue(new ApiError("Room rejected that.", "nope", 400));
    const { result } = renderRoom();

    let sent = true;
    await act(async () => {
      sent = await result.current.send("ready");
    });

    expect(sent).toBe(false);
    expect(result.current.actionMessage).toBe("Room rejected that.");
    expect(result.current.pendingAction).toBeNull();
  });

  it("applies idea updates to the cache", async () => {
    replaceLobbyIdeasMock.mockResolvedValue(
      lobbyToView(
        lobbyState({
          version: 7,
          viewer_ideas: [{ kind: "genre", value: "Comedy", normalized: "genre:comedy" }],
          word_cloud: [{ kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 1 }],
          idea_count: 1,
        }),
      ),
    );
    const { result, queryClient } = renderRoom();

    let error: string | null = "unexpected";
    await act(async () => {
      error = await result.current.updateIdeas([{ kind: "genre", value: "Comedy" }]);
    });

    expect(error).toBeNull();
    expect(replaceLobbyIdeasMock).toHaveBeenCalledWith("lobby-1", [
      { kind: "genre", value: "Comedy" },
    ]);
    expect(queryClient.getQueryData(lobbyKeys.state("lobby-1"))).toMatchObject({
      version: 7,
      viewerIdeas: [{ kind: "genre", value: "Comedy", normalized: "genre:comedy" }],
    });
  });

  it("returns idea errors without replacing the cache", async () => {
    replaceLobbyIdeasMock.mockRejectedValue(
      new ApiError("That genre is not in the list.", "invalid_choice", 400),
    );
    const { result, queryClient } = renderRoom();
    const before = queryClient.getQueryData(lobbyKeys.state("lobby-1"));

    let error: string | null = null;
    await act(async () => {
      error = await result.current.updateIdeas([{ kind: "genre", value: "Nope" }]);
    });

    expect(error).toBe("That genre is not in the list.");
    expect(queryClient.getQueryData(lobbyKeys.state("lobby-1"))).toBe(before);
  });

  it("surfaces restart errors through the shared runner", async () => {
    performLobbyActionMock.mockRejectedValue(new ApiError("Restart failed.", "nope", 400));
    const { result } = renderRoom();

    let restarted: string | null = "unexpected";
    await act(async () => {
      restarted = await result.current.restart();
    });

    expect(restarted).toBeNull();
    expect(result.current.actionMessage).toBe("Restart failed.");
    expect(result.current.pendingAction).toBeNull();
  });

  it("leaves the room and invalidates active-lobby queries", async () => {
    leaveLobbyMock.mockResolvedValue();
    const { result, queryClient } = renderRoom();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");

    let left = false;
    await act(async () => {
      left = await result.current.leave();
    });

    expect(left).toBe(true);
    expect(result.current.closed).toBe("left");
    expect(invalidate).toHaveBeenCalled();
  });

  it("closes the socket on cleanup", () => {
    const { unmount } = renderRoom();
    const current = socket();

    unmount();

    expect(current.closed).toEqual({ code: 1000, reason: "leaving" });
  });
});
