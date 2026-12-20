import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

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

import { lobbyState } from "../test/fixtures";
import { api } from "./api";
import {
  createLobby,
  lobbySocketUrl,
  prefetchLobbyState,
  replaceLobbyIdeas,
  useLobbyState,
} from "./api-lobby";
import { lobbyToView } from "./model";
import { lobbyKeys } from "./query-keys";

const get = vi.mocked(api.GET);
const post = vi.mocked(api.POST);
const put = vi.mocked(api.PUT);

function createdLobby() {
  return {
    data: { lobby: lobbyState() },
    response: new Response(null, { status: 201 }),
  } as never;
}

describe("createLobby", () => {
  beforeEach(() => {
    post.mockReset();
  });

  it("posts a group room without a pool strategy", async () => {
    post.mockResolvedValue(createdLobby());

    await createLobby("group-1");

    expect(post).toHaveBeenCalledWith("/api/groups/{group_id}/lobbies", {
      params: { path: { group_id: "group-1" } },
    });
  });

  it("posts an open room without a pool strategy", async () => {
    post.mockResolvedValue(createdLobby());

    await createLobby();

    expect(post).toHaveBeenCalledWith("/api/lobby/", { body: {} });
  });

  it("posts optional group taste switches for a group room", async () => {
    post.mockResolvedValue(createdLobby());

    await createLobby("group-1", { use_group_taste: false, use_member_taste: true });

    expect(post).toHaveBeenCalledWith("/api/groups/{group_id}/lobbies", {
      params: { path: { group_id: "group-1" } },
      body: { use_group_taste: false, use_member_taste: true },
    });
  });

  it("posts Players' taste flags for an open room", async () => {
    post.mockResolvedValue(createdLobby());

    await createLobby(undefined, { use_group_taste: false, use_member_taste: false });

    expect(post).toHaveBeenCalledWith("/api/lobby/", {
      body: { use_group_taste: false, use_member_taste: false },
    });
  });
});

describe("replaceLobbyIdeas", () => {
  beforeEach(() => {
    put.mockReset();
  });

  it("replaces the viewer idea set", async () => {
    put.mockResolvedValue(createdLobby());

    await replaceLobbyIdeas("lobby-1", [
      { kind: "genre", value: "Comedy" },
      { kind: "decade", value: "1990s" },
    ]);

    expect(put).toHaveBeenCalledWith("/api/lobby/{lobby_uuid}/ideas/", {
      params: { path: { lobby_uuid: "lobby-1" } },
      body: {
        ideas: [
          { kind: "genre", value: "Comedy" },
          { kind: "decade", value: "1990s" },
        ],
      },
    });
  });
});

type BootWindow = Window & {
  __watchlogBoot?: {
    lobbyId: string;
    lobby: ReturnType<typeof lobbyState> | null;
    session: unknown;
    ready?: Promise<unknown> | null;
  };
  __watchlogBootSuperseded?: boolean;
};

function freshClient() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

function lobbyResponse(lobby: ReturnType<typeof lobbyState>) {
  return { data: { lobby }, response: new Response(null, { status: 200 }) } as never;
}

function seedStaleLobby(
  client: QueryClient,
  key: readonly unknown[],
  lobby: ReturnType<typeof lobbyState>,
) {
  client.setQueryData(key, lobbyToView(lobby));
  client.getQueryCache().find({ queryKey: key })?.setState({ dataUpdatedAt: 0 });
}

describe("lobby state boot and version handling", () => {
  beforeEach(() => {
    get.mockReset();
    delete (window as BootWindow).__watchlogBoot;
    delete (window as BootWindow).__watchlogBootSuperseded;
  });

  afterEach(() => {
    delete (window as BootWindow).__watchlogBoot;
    delete (window as BootWindow).__watchlogBootSuperseded;
  });

  it("does not overwrite a newer cached lobby from a prefetch response", async () => {
    const client = freshClient();
    const key = lobbyKeys.state("lobby-1");
    const newer = lobbyState({ uuid: "lobby-1", version: 5 });
    const older = lobbyState({ uuid: "lobby-1", version: 4 });
    seedStaleLobby(client, key, newer);
    get.mockResolvedValue(lobbyResponse(older));

    const result = await prefetchLobbyState(client, "lobby-1");

    expect(get).toHaveBeenCalledWith("/api/lobby/{lobby_uuid}/", {
      params: { path: { lobby_uuid: "lobby-1" } },
    });
    expect(result).toEqual(lobbyToView(newer));
    expect(client.getQueryData(key)).toEqual(lobbyToView(newer));
  });

  it("uses a pending boot lobby in useLobbyState without an API request", async () => {
    let resolveReady: () => void = () => {};
    const ready = new Promise<void>((resolve) => {
      resolveReady = resolve;
    });
    const lobby = lobbyState({ uuid: "lobby-1", version: 3 });
    (window as BootWindow).__watchlogBoot = {
      lobbyId: "lobby-1",
      lobby,
      session: null,
      ready,
    };
    const client = freshClient();
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(QueryClientProvider, { client }, children);

    const { result } = renderHook(() => useLobbyState("lobby-1"), { wrapper });
    await waitFor(() =>
      expect(client.getQueryState(lobbyKeys.state("lobby-1"))?.fetchStatus).toBe("fetching"),
    );
    expect(get).not.toHaveBeenCalled();

    resolveReady();
    await waitFor(() => expect(result.current.data).toEqual(lobbyToView(lobby)));
    expect(get).not.toHaveBeenCalled();
  });
});

describe("lobbySocketUrl", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("builds a ws URL from the current host", () => {
    expect(lobbySocketUrl("lobby-1")).toBe("ws://localhost:5173/ws/lobby/lobby-1/");
  });

  it("uses an explicit websocket base and trims the trailing slash", () => {
    vi.stubEnv("VITE_WS_URL", "wss://ws.example/");

    expect(lobbySocketUrl("lobby-1")).toBe("wss://ws.example/ws/lobby/lobby-1/");
  });
});
