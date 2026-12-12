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
import { createLobby, lobbySocketUrl, replaceLobbyIdeas } from "./api-lobby";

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
      body: {},
    });
  });

  it("posts an open room without a pool strategy", async () => {
    post.mockResolvedValue(createdLobby());

    await createLobby();

    expect(post).toHaveBeenCalledWith("/api/lobby/", { body: {} });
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
