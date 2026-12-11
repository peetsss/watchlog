import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./api")>();
  return {
    ...actual,
    api: {
      GET: vi.fn(),
      POST: vi.fn(),
    },
  };
});

import { lobbyState } from "../test/fixtures";
import { api } from "./api";
import { createLobby, lobbySocketUrl } from "./api-lobby";

const post = vi.mocked(api.POST);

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

  it("posts the group pool strategy", async () => {
    post.mockResolvedValue(createdLobby());

    await createLobby("group-1", "taste");

    expect(post).toHaveBeenCalledWith("/api/groups/{group_id}/lobbies", {
      params: { path: { group_id: "group-1" } },
      body: { pool_strategy: "taste" },
    });
  });

  it("keeps open lobbies random", async () => {
    post.mockResolvedValue(createdLobby());

    await createLobby(undefined, "taste");

    expect(post).toHaveBeenCalledWith("/api/lobby/", {
      body: { pool_strategy: "random" },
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
